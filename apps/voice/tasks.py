import logging

from celery import shared_task

from apps.voice import services
from apps.voice.ai.providers import ExtractionError, ProviderUnavailable

logger = logging.getLogger(__name__)


# acks_late: if a worker dies halfway, the broker hands the job to another one.
@shared_task(bind=True, max_retries=3, acks_late=True)
def process_voice_note(self, voice_note_id: str) -> None:
    final_attempt = self.request.retries >= self.max_retries
    try:
        services.process_voice_note(voice_note_id, final_attempt=final_attempt)
    except ProviderUnavailable as exc:
        if final_attempt:
            services.mark_failed(voice_note_id, "The speech service was unavailable.")
            return
        # Wait 5s, 10s, 20s: give the provider time to recover.
        raise self.retry(exc=exc, countdown=5 * 2**self.request.retries) from exc
    except ExtractionError as exc:
        services.mark_failed(voice_note_id, str(exc))
    except Exception:
        logger.exception("Voice note %s failed", voice_note_id)
        services.mark_failed(voice_note_id, "Unexpected error while processing.")
        raise
