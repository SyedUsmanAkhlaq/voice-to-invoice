import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.voice import services
from apps.voice.ai.providers import ExtractionError, ProviderUnavailable
from apps.voice.models import JobReport, VoiceNote
from tests.conftest import client_for

pytestmark = pytest.mark.django_db

NOTE = "Done at Mrs Khan's. Replaced two shutoff valves and took an hour and a half."


@pytest.fixture
def send(django_capture_on_commit_callbacks):
    """Post a voice note and run the background task, as a worker would."""

    def _send(client, **data):
        with django_capture_on_commit_callbacks(execute=True):
            return client.post("/api/voice-notes/", data)

    return _send


def test_note_becomes_a_priced_report_waiting_for_review(acme, send):
    tech = client_for(acme.tech)
    response = send(tech, job=acme.job.id, transcript=NOTE)
    assert response.status_code == 202

    note = VoiceNote.objects.get()
    assert note.status == "done"
    report = tech.get(f"/api/reports/{note.report.id}/").json()
    assert report["status"] == "needs_review"
    assert [
        (line["description"], line["quantity"], line["unit_price"]) for line in report["lines"]
    ] == [
        ("Half inch shutoff valve", "2.00", "12.50"),
        ("Standard labor", "1.50", "60.00"),
    ]


def test_resending_the_same_upload_creates_nothing_new(acme, send):
    tech = client_for(acme.tech)
    note_id = uuid.uuid4()
    assert send(tech, id=note_id, job=acme.job.id, transcript=NOTE).status_code == 202
    assert send(tech, id=note_id, job=acme.job.id, transcript=NOTE).status_code == 200
    assert JobReport.objects.count() == 1


def test_processing_twice_returns_the_same_report(acme, send):
    send(client_for(acme.tech), job=acme.job.id, transcript=NOTE)
    note = VoiceNote.objects.get()
    assert services.process_voice_note(note.id).id == note.report.id


def test_ids_from_another_company_cannot_be_read_or_reused(acme, rival, send):
    note_id = uuid.uuid4()
    send(client_for(rival.tech), id=note_id, job=rival.job.id, transcript=NOTE)
    response = send(client_for(acme.tech), id=note_id, job=acme.job.id, transcript=NOTE)
    assert response.status_code == 400
    assert client_for(acme.owner).get(f"/api/voice-notes/{note_id}/").status_code == 404


def test_technician_cannot_add_a_note_to_someone_elses_job(acme, send):
    acme.job.assigned_to = None
    acme.job.save()
    assert send(client_for(acme.tech), job=acme.job.id, transcript=NOTE).status_code == 400


def test_upload_rejects_other_file_types_and_empty_requests(acme, send):
    tech = client_for(acme.tech)
    script = SimpleUploadedFile("note.exe", b"x")
    assert send(tech, job=acme.job.id, audio=script).status_code == 400
    assert send(tech, job=acme.job.id).status_code == 400


def test_audio_without_speech_to_text_fails_clearly_and_can_be_retried(
    acme, send, settings, tmp_path
):
    settings.MEDIA_ROOT = tmp_path
    tech = client_for(acme.tech)
    send(tech, job=acme.job.id, audio=SimpleUploadedFile("note.m4a", b"audio"))
    note = VoiceNote.objects.get()
    assert note.status == "failed"
    assert "not configured" in note.error
    assert tech.post(f"/api/voice-notes/{note.id}/retry/").status_code == 202


def test_audio_is_transcribed_then_extracted(acme, send, settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = tmp_path
    monkeypatch.setattr(services, "transcribe", lambda note: NOTE)
    send(client_for(acme.tech), job=acme.job.id, audio=SimpleUploadedFile("n.m4a", b"a"))
    assert VoiceNote.objects.get().transcript == NOTE
    assert JobReport.objects.count() == 1


@pytest.mark.parametrize("error", [ExtractionError("bad"), ProviderUnavailable("down")])
def test_rules_take_over_when_the_ai_fails(acme, monkeypatch, error):
    class Broken:
        name = "llm:broken"

        def extract(self, transcript, catalog):
            raise error

    monkeypatch.setattr(services, "get_extractor", Broken)
    note = VoiceNote.objects.create(company=acme.company, job=acme.job, transcript=NOTE)
    report = services.process_voice_note(note.id, final_attempt=True)
    assert report.extractor == "rules-v1"
    assert report.flags[0]["code"] == "fallback_used"


def test_temporary_ai_failure_is_retried_before_falling_back(acme, monkeypatch):
    class Down:
        def extract(self, transcript, catalog):
            raise ProviderUnavailable("down")

    monkeypatch.setattr(services, "get_extractor", Down)
    note = VoiceNote.objects.create(company=acme.company, job=acme.job, transcript=NOTE)
    with pytest.raises(ProviderUnavailable):
        services.process_voice_note(note.id, final_attempt=False)


def test_unlisted_part_blocks_approval_until_a_person_prices_it(acme, send):
    send(client_for(acme.tech), job=acme.job.id, transcript="Replaced the ceiling fan. 1 hour.")
    report = JobReport.objects.get()
    url = f"/api/reports/{report.id}/"
    desk = client_for(acme.dispatcher)

    response = desk.post(url + "approve/")
    assert response.status_code == 400
    assert response.json() == {"unpriced_lines": ["ceiling fan"]}

    fixed = [
        {"description": "Ceiling fan", "quantity": "1", "unit_price": "40.00"},
        {"price_item": str(acme.labor.id), "quantity": "1", "unit_price": "0.01"},
    ]
    body = desk.patch(url, {"lines": fixed}, format="json").json()
    assert body["lines"][1]["unit_price"] == "60.00"  # the price list wins
    assert desk.post(url + "approve/").json()["status"] == "approved"
    assert desk.patch(url, {"summary": "late edit"}, format="json").status_code == 400


def test_technician_cannot_approve(acme, send):
    send(client_for(acme.tech), job=acme.job.id, transcript=NOTE)
    report = JobReport.objects.get()
    assert client_for(acme.tech).post(f"/api/reports/{report.id}/approve/").status_code == 403


def test_edited_lines_must_have_a_quantity(acme, send):
    send(client_for(acme.tech), job=acme.job.id, transcript=NOTE)
    report = JobReport.objects.get()
    response = client_for(acme.owner).patch(
        f"/api/reports/{report.id}/",
        {"lines": [{"price_item": str(acme.valve.id)}]},
        format="json",
    )
    assert response.status_code == 400
    assert report.lines.count() == 2  # nothing was thrown away
