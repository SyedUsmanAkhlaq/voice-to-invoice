from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from apps.common.models import BaseModel, CompanyOwnedModel


def audio_path(note: "VoiceNote", filename: str) -> str:
    # Never reuse the client's file name: it can contain anything.
    extension = filename.rsplit(".", 1)[-1].lower()
    return f"voice/{note.company_id}/{note.id}.{extension}"


class VoiceNote(CompanyOwnedModel):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        PROCESSING = "processing", "Processing"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    job = models.ForeignKey("jobs.Job", on_delete=models.CASCADE, related_name="voice_notes")
    recorded_by = models.ForeignKey("accounts.Membership", null=True, on_delete=models.SET_NULL)
    audio = models.FileField(upload_to=audio_path, blank=True)
    transcript = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]


class JobReport(CompanyOwnedModel):
    """What the system understood from a note. Nothing is billed until a person approves."""

    class Status(models.TextChoices):
        NEEDS_REVIEW = "needs_review", "Needs review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    voice_note = models.OneToOneField(VoiceNote, on_delete=models.CASCADE, related_name="report")
    job = models.ForeignKey("jobs.Job", on_delete=models.CASCADE, related_name="reports")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEEDS_REVIEW)
    summary = models.TextField(blank=True)
    follow_up_needed = models.BooleanField(default=False)
    follow_up_note = models.TextField(blank=True)
    flags = models.JSONField(default=list, blank=True)
    extractor = models.CharField(max_length=100)
    # Kept untouched so we can compare what the AI said with what the reviewer changed.
    raw_extraction = models.JSONField(default=dict)
    reviewed_by = models.ForeignKey(
        "accounts.Membership", null=True, blank=True, on_delete=models.SET_NULL
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class ReportLine(BaseModel):
    report = models.ForeignKey(JobReport, on_delete=models.CASCADE, related_name="lines")
    price_item = models.ForeignKey(
        "catalog.PriceItem", null=True, blank=True, on_delete=models.PROTECT
    )
    description = models.CharField(max_length=200)
    kind = models.CharField(max_length=10, default="part")
    quantity = models.DecimalField(
        max_digits=8, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    # Copied from the price list, so later price changes don't rewrite history.
    # Empty means nobody has priced it yet, and the report cannot be approved.
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "created_at"]
