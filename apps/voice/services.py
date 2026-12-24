"""Turn a voice note into a report. Used by the background task."""

import logging
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError, transaction

from apps.catalog.models import PriceItem
from apps.realtime.events import publish
from apps.voice.ai.checks import resolve_lines, run_checks
from apps.voice.ai.providers import (
    ExtractionError,
    LLMExtractor,
    OpenAICompatibleClient,
    ProviderUnavailable,
)
from apps.voice.ai.rules import RuleBasedExtractor
from apps.voice.ai.schemas import CatalogEntry, Extraction, Flag
from apps.voice.models import JobReport, ReportLine, VoiceNote

logger = logging.getLogger(__name__)


def get_extractor():
    if settings.EXTRACTOR == "rules":
        return RuleBasedExtractor()
    if settings.EXTRACTOR == "llm":
        client = OpenAICompatibleClient(settings.LLM_BASE_URL, settings.LLM_API_KEY)
        return LLMExtractor(client, settings.LLM_MODEL)
    raise ImproperlyConfigured(f"Unknown EXTRACTOR: {settings.EXTRACTOR}")


def transcribe(note: VoiceNote) -> str:
    if not (settings.STT_BASE_URL and settings.STT_MODEL):
        raise ExtractionError("Speech-to-text is not configured. Send a transcript instead.")
    client = OpenAICompatibleClient(settings.STT_BASE_URL, settings.STT_API_KEY)
    return client.transcribe(settings.STT_MODEL, note.audio.path)


def extract(
    transcript: str, catalog: list[CatalogEntry], final_attempt: bool
) -> tuple[Extraction, str, list[Flag]]:
    """Run the configured extractor, falling back to rules when the AI can't deliver."""
    extractor = get_extractor()
    try:
        return extractor.extract(transcript, catalog), extractor.name, []
    except ProviderUnavailable:
        if not final_attempt:
            raise  # the task will try again shortly
        reason = "The AI service was unavailable"
    except ExtractionError as exc:
        logger.warning("Extraction failed: %s", exc)
        reason = "The AI answer could not be read"
    fallback = RuleBasedExtractor()
    flag = Flag(code="fallback_used", message=f"{reason}. A simpler extractor was used.")
    return fallback.extract(transcript, catalog), fallback.name, [flag]


def process_voice_note(voice_note_id, *, final_attempt: bool = True) -> JobReport:
    note = VoiceNote.objects.select_related("job__customer", "company").get(pk=voice_note_id)

    # Tasks can be delivered twice, so doing the same note again must be harmless.
    if existing := JobReport.objects.filter(voice_note=note).first():
        return existing

    note.status = VoiceNote.Status.PROCESSING
    note.save(update_fields=["status", "updated_at"])

    if not note.transcript:
        note.transcript = transcribe(note)
        # Saved at once: a retry must not pay for transcription a second time.
        note.save(update_fields=["transcript", "updated_at"])

    items = {
        item.sku: item
        for item in PriceItem.objects.filter(company=note.company, deleted_at__isnull=True)
    }
    catalog = [
        CatalogEntry(sku=i.sku, name=i.name, kind=i.kind, aliases=i.aliases) for i in items.values()
    ]

    # The network call happens outside any transaction, so no database locks are held.
    extraction, extractor_name, flags = extract(note.transcript, catalog, final_attempt)
    flags += run_checks(extraction, catalog, note.transcript, note.job.customer.name)

    try:
        with transaction.atomic():
            report = JobReport.objects.create(
                company=note.company,
                voice_note=note,
                job=note.job,
                summary=extraction.summary,
                follow_up_needed=extraction.follow_up_needed,
                follow_up_note=extraction.follow_up_note or "",
                flags=[f.model_dump() for f in flags],
                extractor=extractor_name,
                raw_extraction=extraction.model_dump(),
            )
            lines = []
            for position, (line, entry) in enumerate(resolve_lines(extraction.lines, catalog)):
                item = items[entry.sku] if entry else None
                lines.append(
                    ReportLine(
                        report=report,
                        price_item=item,
                        description=item.name if item else line.description,
                        kind=line.kind,
                        quantity=Decimal(str(line.quantity)).quantize(
                            Decimal("0.01"), ROUND_HALF_UP
                        ),
                        unit_price=item.unit_price if item else None,
                        position=position,
                    )
                )
            ReportLine.objects.bulk_create(lines)
            note.status = VoiceNote.Status.DONE
            note.error = ""
            note.save(update_fields=["status", "error", "updated_at"])
            publish(
                note.company_id,
                "report.ready",
                {"id": report.pk, "voice_note": note.pk, "job": note.job_id},
                technician_id=note.job.assigned_to_id,
            )
    except IntegrityError:
        # Another worker finished the same note first.
        return JobReport.objects.get(voice_note=note)
    return report


def mark_failed(voice_note_id, message: str) -> None:
    note = VoiceNote.objects.select_related("job").filter(pk=voice_note_id).first()
    if note is None or note.status == VoiceNote.Status.DONE:
        return
    note.status = VoiceNote.Status.FAILED
    note.error = message[:300]
    note.save(update_fields=["status", "error", "updated_at"])
    publish(
        note.company_id,
        "voice_note.failed",
        {"id": note.pk, "job": note.job_id},
        technician_id=note.job.assigned_to_id,
    )
