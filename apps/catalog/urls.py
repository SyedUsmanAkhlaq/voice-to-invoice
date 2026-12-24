from rest_framework.routers import SimpleRouter

from apps.catalog.api import PriceItemViewSet

router = SimpleRouter()
router.register("price-items", PriceItemViewSet)
urlpatterns = router.urls
