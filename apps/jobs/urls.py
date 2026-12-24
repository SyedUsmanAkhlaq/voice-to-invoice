from rest_framework.routers import SimpleRouter

from apps.jobs.api import JobViewSet

router = SimpleRouter()
router.register("jobs", JobViewSet)
urlpatterns = router.urls
