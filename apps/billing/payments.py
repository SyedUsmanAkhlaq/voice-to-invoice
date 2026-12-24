"""Payment providers and webhook handling."""

import hashlib
import hmac
import logging
import time
import uuid

import httpx
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.billing.models import Invoice, Payment, WebhookEvent
from apps.billing.money import minor_units
from apps.realtime.events import publish

logger = logging.getLogger(__name__)


class PaymentError(Exception):
    pass


class BadSignature(Exception):
    pass


class FakeProvider:
    """Stands in for a real provider so the whole flow runs with no account."""

    name = "fake"

    def create_payment(self, invoice: Invoice) -> tuple[str, str]:
        ref = f"fake_{uuid.uuid5(uuid.NAMESPACE_OID, str(invoice.id)).hex}"
        return ref, f"{ref}_secret"


class StripeProvider:
    name = "stripe"

    def __init__(self, secret_key: str, transport=None):
        self._http = httpx.Client(
            base_url="https://api.stripe.com/v1/",
            auth=(secret_key, ""),
            timeout=20,
            transport=transport,
        )

    def create_payment(self, invoice: Invoice) -> tuple[str, str]:
        try:
            response = self._http.post(
                "payment_intents",
                data={
                    "amount": minor_units(invoice.total, invoice.currency),
                    "currency": invoice.currency.lower(),
                    "metadata[invoice_id]": str(invoice.id),
                },
                # Same key, same PaymentIntent: a retried request cannot charge twice.
                headers={"Idempotency-Key": f"invoice-{invoice.id}"},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise PaymentError("The payment provider could not be reached.") from exc
        data = response.json()
        return data["id"], data["client_secret"]


def get_provider():
    if settings.PAYMENT_PROVIDER == "stripe":
        return StripeProvider(settings.STRIPE_SECRET_KEY)
    return FakeProvider()


def sign(payload: bytes, secret: str, timestamp: int) -> str:
    """Stripe's signature scheme: HMAC-SHA256 over "<timestamp>.<body>"."""
    digest = hmac.new(secret.encode(), f"{timestamp}.".encode() + payload, hashlib.sha256)
    return f"t={timestamp},v1={digest.hexdigest()}"


def verify_signature(payload: bytes, header: str, secret: str, tolerance: int = 300) -> None:
    pairs = [part.split("=", 1) for part in header.split(",") if "=" in part]
    timestamps = [value for key, value in pairs if key == "t"]
    if not secret or not timestamps or not timestamps[0].isdigit():
        raise BadSignature("Missing signature")
    timestamp = int(timestamps[0])
    expected = sign(payload, secret, timestamp).split("v1=")[1]
    # compare_digest takes the same time for any wrong value, so it leaks nothing.
    if not any(hmac.compare_digest(expected, value) for key, value in pairs if key == "v1"):
        raise BadSignature("Signature does not match")
    # An old but valid request replayed by an attacker is refused.
    if abs(time.time() - timestamp) > tolerance:
        raise BadSignature("Signature is too old")


def handle_event(event: dict) -> str:
    """Apply a verified event once. Returns a short description of what happened."""
    event_id, event_type = event.get("id"), event.get("type")
    if not event_id or not event_type:
        raise PaymentError("Event without id or type")

    # Recording the id and applying the change share one transaction. If applying
    # fails, the id is rolled back too and the provider's retry is processed.
    with transaction.atomic():
        try:
            with transaction.atomic():
                WebhookEvent.objects.create(event_id=event_id, type=event_type)
        except IntegrityError:
            return "duplicate"

        if event_type not in ("payment_intent.succeeded", "payment_intent.payment_failed"):
            return "ignored"
        intent = event.get("data", {}).get("object", {})
        payment = (
            Payment.objects.select_for_update().filter(provider_ref=intent.get("id", "")).first()
        )
        if payment is None:
            return "unknown payment"
        if event_type == "payment_intent.payment_failed":
            if payment.status == Payment.Status.PENDING:
                payment.status = Payment.Status.FAILED
                payment.save(update_fields=["status", "updated_at"])
            return "failed"

        invoice = Invoice.objects.select_for_update().get(pk=payment.invoice_id)
        paid = (intent.get("amount_received"), str(intent.get("currency", "")).upper())
        due = (minor_units(invoice.total, invoice.currency), invoice.currency)
        if paid != due or invoice.status != Invoice.Status.OPEN:
            # Money arrived that doesn't fit. A person has to look; never guess.
            logger.error("Payment %s needs review: got %s, due %s", payment.id, paid, due)
            payment.status = Payment.Status.NEEDS_REVIEW
            payment.save(update_fields=["status", "updated_at"])
            return "needs review"

        payment.status = Payment.Status.SUCCEEDED
        payment.save(update_fields=["status", "updated_at"])
        invoice.status = Invoice.Status.PAID
        invoice.paid_at = timezone.now()
        invoice.save(update_fields=["status", "paid_at", "updated_at"])
        publish(invoice.company_id, "invoice.paid", {"id": invoice.pk}, office_only=True)
        return "paid"
