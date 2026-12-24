from decimal import Decimal

from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.accounts.models import Company
from apps.billing.models import Invoice, InvoiceLine
from apps.billing.money import to_cents
from apps.jobs.models import Job
from apps.realtime.events import publish
from apps.voice.models import JobReport


@transaction.atomic
def create_invoice(report_id) -> tuple[Invoice, bool]:
    """Returns (invoice, created). Calling it again returns the same invoice."""
    # The lock makes a double click wait here until the first request has finished.
    report = JobReport.objects.select_for_update().get(pk=report_id)
    if existing := report.invoices.exclude(status=Invoice.Status.VOID).first():
        return existing, False
    if report.status != JobReport.Status.APPROVED:
        raise ValidationError("Only an approved report can be invoiced.")

    Company.lock(report.company_id)
    job = Job.objects.select_for_update().get(pk=report.job_id)
    if job.status == Job.Status.CANCELLED:
        raise ValidationError("The job was cancelled.")

    company = Company.objects.get(pk=report.company_id)
    lines = list(report.lines.all())
    amounts = [to_cents(line.quantity * line.unit_price) for line in lines]
    subtotal = sum(amounts, Decimal("0.00"))
    tax = to_cents(subtotal * company.tax_rate_percent / 100)

    invoice = Invoice.objects.create(
        company=company,
        report=report,
        job=job,
        # Taken inside this transaction: if anything below fails, the number is
        # returned too, so there are no gaps. A database sequence can't promise that.
        number=Company.next_invoice_number(company.pk),
        currency=company.currency,
        tax_rate_percent=company.tax_rate_percent,
        subtotal=subtotal,
        tax=tax,
        total=subtotal + tax,
    )
    InvoiceLine.objects.bulk_create(
        InvoiceLine(
            invoice=invoice,
            description=line.description,
            quantity=line.quantity,
            unit_price=line.unit_price,
            amount=amount,
            position=position,
        )
        for position, (line, amount) in enumerate(zip(lines, amounts, strict=True))
    )
    job.status = Job.Status.INVOICED
    job.save(update_fields=["status"])
    publish(company.pk, "invoice.created", {"id": invoice.pk}, office_only=True)
    return invoice, True


@transaction.atomic
def void_invoice(invoice_id) -> Invoice:
    invoice = Invoice.objects.select_for_update().get(pk=invoice_id)
    if invoice.status != Invoice.Status.OPEN:
        raise ValidationError("Only an open invoice can be voided.")
    Company.lock(invoice.company_id)
    invoice.status = Invoice.Status.VOID
    invoice.save(update_fields=["status", "updated_at"])
    job = Job.objects.select_for_update().get(pk=invoice.job_id)
    job.status = Job.Status.COMPLETED
    job.save(update_fields=["status"])
    return invoice
