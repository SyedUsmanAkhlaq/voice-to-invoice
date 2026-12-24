from django.urls import path
from rest_framework.routers import SimpleRouter

from apps.billing.api import InvoiceViewSet, PaymentWebhookView

router = SimpleRouter()
router.register("invoices", InvoiceViewSet, basename="invoice")
urlpatterns = [path("webhooks/payments/", PaymentWebhookView.as_view()), *router.urls]
