import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

# Django must be set up before anything that imports models.
django_application = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from django.urls import path  # noqa: E402

from apps.realtime.consumers import CompanyConsumer  # noqa: E402

# No Origin check on the socket: it is authenticated by a ticket, not by cookies,
# and native mobile apps send no Origin header.
application = ProtocolTypeRouter(
    {
        "http": django_application,
        "websocket": URLRouter([path("ws/events/", CompanyConsumer.as_asgi())]),
    }
)
