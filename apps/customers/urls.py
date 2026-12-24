from rest_framework.routers import SimpleRouter

from apps.customers.api import CustomerViewSet

router = SimpleRouter()
router.register("customers", CustomerViewSet)
urlpatterns = router.urls
