from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema")),
    path("api/", include("apps.accounts.urls")),
    path("api/", include("apps.customers.urls")),
    path("api/", include("apps.catalog.urls")),
    path("api/", include("apps.jobs.urls")),
    path("api/", include("apps.voice.urls")),
    path("api/", include("apps.billing.urls")),
    path("api/", include("apps.sync.urls")),
]

if settings.DEBUG:  # a small browser page to try the whole flow by hand
    urlpatterns.append(path("", TemplateView.as_view(template_name="demo.html")))
