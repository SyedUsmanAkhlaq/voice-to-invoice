from django.urls import path

from apps.realtime.api import TicketView
from apps.sync.api import ChangesView, PushView

urlpatterns = [
    path("sync/changes/", ChangesView.as_view()),
    path("sync/push/", PushView.as_view()),
    path("realtime/ticket/", TicketView.as_view()),
]
