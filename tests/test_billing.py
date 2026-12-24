import json
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from urllib.parse import parse_qs

import httpx
import pytest
from django.db import connection, connections
from rest_framework.test import APIClient

from apps.billing import payments, services
from apps.billing.models import Invoice, Payment
from tests.conftest import Workspace, client_for
from tests.factories import approved_report

pytestmark = pytest.mark.django_db


def create(workspace, report=None):
    report = report or approved_report(workspace)
    return client_for(workspace.owner).post("/api/invoices/", {"report": report.id})


def test_totals_use_decimal_rounding(acme):
    body = create(acme).json()
    # 2 x 12.50 + 1.5 x 60.00 = 115.00, plus 10% tax
    assert (body["number"], body["subtotal"], body["tax"], body["total"]) == (
        "INV-00001",
        "115.00",
        "11.50",
        "126.50",
    )
    acme.job.refresh_from_db()
    assert acme.job.status == "invoiced"


def test_invoicing_twice_returns_the_first_invoice(acme):
    report = approved_report(acme)
    first, second = create(acme, report), create(acme, report)
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"]


def test_numbers_are_sequential_per_company(acme, rival):
    assert create(acme).json()["number"] == "INV-00001"
    assert create(acme).json()["number"] == "INV-00002"
    assert create(rival).json()["number"] == "INV-00001"


def test_later_price_changes_do_not_alter_an_invoice(acme):
    report = approved_report(acme)
    acme.valve.unit_price = Decimal("99.00")
    acme.valve.save()
    assert create(acme, report).json()["total"] == "126.50"


def test_guards(acme, rival):
    pending = approved_report(acme)
    pending.status = "needs_review"
    pending.save()
    assert create(acme, pending).status_code == 400
    assert create(acme, approved_report(rival)).status_code == 400
    assert client_for(acme.tech).get("/api/invoices/").status_code == 403


def test_voided_invoice_can_be_issued_again(acme):
    report = approved_report(acme)
    first = create(acme, report).json()
    assert client_for(acme.owner).post(f"/api/invoices/{first['id']}/void/").status_code == 200
    assert create(acme, report).json()["number"] == "INV-00002"


def start_payment(acme):
    invoice_id = create(acme).json()["id"]
    client_for(acme.owner).post(f"/api/invoices/{invoice_id}/pay/")
    return Invoice.objects.get(pk=invoice_id), Payment.objects.get()


def send_webhook(payment, amount=12650, event_id="evt_1", secret="whsec_test", age=0):
    payload = json.dumps(
        {
            "id": event_id,
            "type": "payment_intent.succeeded",
            "data": {
                "object": {"id": payment.provider_ref, "amount_received": amount, "currency": "usd"}
            },
        }
    ).encode()
    return APIClient().post(
        "/api/webhooks/payments/",
        payload,
        content_type="application/json",
        HTTP_STRIPE_SIGNATURE=payments.sign(payload, secret, int(time.time()) - age),
    )


def test_signed_webhook_marks_the_invoice_paid_exactly_once(acme):
    invoice, payment = start_payment(acme)
    assert send_webhook(payment).json() == {"result": "paid"}
    assert send_webhook(payment).json() == {"result": "duplicate"}
    invoice.refresh_from_db()
    assert invoice.status == "paid" and invoice.paid_at


@pytest.mark.parametrize("bad", [{"secret": "wrong"}, {"age": 3600}])
def test_forged_or_replayed_webhooks_are_refused(acme, bad):
    invoice, payment = start_payment(acme)
    assert send_webhook(payment, **bad).status_code == 400
    invoice.refresh_from_db()
    assert invoice.status == "open"


def test_wrong_amount_is_held_for_review(acme):
    invoice, payment = start_payment(acme)
    assert send_webhook(payment, amount=100).json() == {"result": "needs review"}
    invoice.refresh_from_db()
    payment.refresh_from_db()
    assert (invoice.status, payment.status) == ("open", "needs_review")


def test_stripe_request_has_minor_units_and_an_idempotency_key(acme):
    invoice = Invoice.objects.get(pk=create(acme).json()["id"])
    seen = {}

    def handler(request):
        seen["body"] = parse_qs(request.content.decode())
        seen["key"] = request.headers["Idempotency-Key"]
        return httpx.Response(200, json={"id": "pi_1", "client_secret": "pi_1_secret"})

    provider = payments.StripeProvider("sk_test", transport=httpx.MockTransport(handler))
    assert provider.create_payment(invoice) == ("pi_1", "pi_1_secret")
    assert seen["body"]["amount"] == ["12650"]
    assert seen["key"] == f"invoice-{invoice.id}"


def in_parallel(function, arguments):
    def run(argument):
        try:
            return function(argument)
        finally:
            connections.close_all()  # each thread opened its own connection

    with ThreadPoolExecutor(max_workers=len(arguments)) as pool:
        return list(pool.map(run, arguments))


@pytest.mark.django_db(transaction=True)
def test_concurrent_requests_get_unique_numbers_and_one_invoice_per_report():
    if connection.vendor != "postgresql":
        pytest.skip("Row locks need PostgreSQL")
    acme = Workspace("acme")

    reports = [approved_report(acme) for _ in range(8)]
    made = in_parallel(lambda r: services.create_invoice(r.pk), reports)
    assert sorted(invoice.number for invoice, _ in made) == list(range(1, 9))

    report = approved_report(acme)
    made = in_parallel(services.create_invoice, [report.pk] * 6)
    assert len({invoice.pk for invoice, _ in made}) == 1
    assert sum(created for _, created in made) == 1
