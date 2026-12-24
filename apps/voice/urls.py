from rest_framework.routers import SimpleRouter

from apps.voice.api import JobReportViewSet, VoiceNoteViewSet

router = SimpleRouter()
router.register("voice-notes", VoiceNoteViewSet, basename="voice-note")
router.register("reports", JobReportViewSet, basename="report")
urlpatterns = router.urls
