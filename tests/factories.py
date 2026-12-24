"""Shortcuts for states that take several steps to reach through the API."""

from decimal import Decimal

from apps.voice.models import JobReport, ReportLine, VoiceNote


def approved_report(workspace, lines=None) -> JobReport:
    lines = lines or [(workspace.valve, "2"), (workspace.labor, "1.5")]
    note = VoiceNote.objects.create(company=workspace.company, job=workspace.job, transcript="x")
    report = JobReport.objects.create(
        company=workspace.company,
        voice_note=note,
        job=workspace.job,
        status=JobReport.Status.APPROVED,
        extractor="rules-v1",
    )
    ReportLine.objects.bulk_create(
        ReportLine(
            report=report,
            price_item=item,
            description=item.name,
            quantity=Decimal(quantity),
            unit_price=item.unit_price,
            position=position,
        )
        for position, (item, quantity) in enumerate(lines)
    )
    return report
