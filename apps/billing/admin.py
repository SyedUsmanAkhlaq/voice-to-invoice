from django.contrib import admin

from apps.billing.models import Invoice, Payment


class ReadOnlyAdmin(admin.ModelAdmin):
    """Financial records are inspected here, never edited by hand."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Invoice)
class InvoiceAdmin(ReadOnlyAdmin):
    list_display = ["number", "company", "status", "total", "issued_at"]
    list_filter = ["status"]


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    list_display = ["provider_ref", "company", "status", "amount", "created_at"]
    list_filter = ["status"]
