"""
Live updates. An event only says "this changed"; clients then read the REST API,
which stays the single source of truth and applies the usual permissions.
"""

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction


def group_name(company_id) -> str:
    return f"company_{company_id}"


def publish(company_id, event: str, data: dict, *, technician_id=None, office_only=False):
    message = {
        "type": "company.event",  # calls CompanyConsumer.company_event
        "event": event,
        "data": {key: str(value) for key, value in data.items()},
        "technician_id": str(technician_id) if technician_id else None,
        "office_only": office_only,
    }

    def send():
        async_to_sync(get_channel_layer().group_send)(group_name(company_id), message)

    # After commit, so a client never hears about a change it can't read yet.
    # robust=True: a broken message broker is logged, it doesn't fail the request.
    transaction.on_commit(send, robust=True)
