import json
import uuid

from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Role
from apps.billing import payments, services
from apps.billing.models import Invoice, InvoiceLine, Payment
from apps.billing.money import minor_units
from apps.common.api import CompanyRelatedField
from apps.common.permissions import RolePermission
from apps.voice.models import JobReport

OFFICE = {Role.OWNER, Role.DISPATCHER}


class InvoiceLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvoiceLine
        fields = ["description", "quantity", "unit_price", "amount"]


class InvoiceSerializer(serializers.ModelSerializer):
    number = serializers.CharField(source="label", read_only=True)
    report = CompanyRelatedField(queryset=JobReport.objects.all())
    lines = InvoiceLineSerializer(many=True, read_only=True)

    class Meta:
        model = Invoice
        fields = [
            "id", "number", "status", "report", "job", "currency", "subtotal",
            "tax_rate_percent", "tax", "total", "lines", "issued_at", "paid_at",
        ]  # fmt: skip
        read_only_fields = [f for f in fields if f != "report"]
        # The database constraint and the service handle uniqueness.
        validators: list = []


class PaymentStartSerializer(serializers.Serializer):
    payment_id = serializers.UUIDField()
    provider = serializers.CharField()
    client_secret = serializers.CharField()


class InvoiceViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = InvoiceSerializer
    permission_classes = [RolePermission]
    read_roles = write_roles = OFFICE

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Invoice.objects.none()
        return Invoice.objects.filter(company=self.request.membership.company).prefetch_related(
            "lines"
        )

    def create(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        invoice, created = services.create_invoice(serializer.validated_data["report"].pk)
        code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return Response(self.get_serializer(invoice).data, status=code)

    @extend_schema(request=None)
    @action(detail=True, methods=["post"])
    def void(self, request, pk=None):
        invoice = services.void_invoice(self.get_object().pk)
        return Response(self.get_serializer(invoice).data)

    @extend_schema(request=None, responses=PaymentStartSerializer)
    @action(detail=True, methods=["post"])
    def pay(self, request, pk=None):
        invoice = self.get_object()
        if invoice.status != Invoice.Status.OPEN:
            raise ValidationError("This invoice is not open.")
        provider = payments.get_provider()
        try:
            ref, client_secret = provider.create_payment(invoice)
        except payments.PaymentError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        payment, _ = Payment.objects.get_or_create(
            provider_ref=ref,
            defaults={
                "company": invoice.company,
                "invoice": invoice,
                "provider": provider.name,
                "amount": invoice.total,
            },
        )
        return Response(
            {"payment_id": payment.id, "provider": provider.name, "client_secret": client_secret}
        )

    @extend_schema(request=None)
    @action(detail=True, methods=["post"], url_path="simulate-payment")
    def simulate_payment(self, request, pk=None):
        """Demo only: sends ourselves the webhook a real provider would send."""
        if not (settings.DEBUG and settings.PAYMENT_PROVIDER == "fake"):
            raise NotFound()
        invoice = self.get_object()
        payment = invoice.payments.filter(provider="fake").first()
        if payment is None:
            raise ValidationError("Call pay first.")
        payments.handle_event(
            {
                "id": f"evt_{uuid.uuid4().hex}",
                "type": "payment_intent.succeeded",
                "data": {
                    "object": {
                        "id": payment.provider_ref,
                        "amount_received": minor_units(invoice.total, invoice.currency),
                        "currency": invoice.currency.lower(),
                    }
                },
            }
        )
        invoice.refresh_from_db()
        return Response(self.get_serializer(invoice).data)


class PaymentWebhookView(APIView):
    """Public by design: the signature is the authentication."""

    authentication_classes: list = []
    permission_classes = [permissions.AllowAny]

    @extend_schema(request=None, responses={200: None})
    def post(self, request):
        payload = request.body  # the signature covers the exact bytes, so read them first
        try:
            payments.verify_signature(
                payload,
                request.headers.get("Stripe-Signature", ""),
                settings.PAYMENT_WEBHOOK_SECRET,
            )
            result = payments.handle_event(json.loads(payload))
        except (payments.BadSignature, payments.PaymentError, json.JSONDecodeError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"result": result})
