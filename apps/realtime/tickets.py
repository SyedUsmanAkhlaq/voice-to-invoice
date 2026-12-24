"""
Browsers cannot set an Authorization header on a WebSocket, and a JWT in the URL
would end up in server logs. So the client trades its JWT for a ticket that lives
one minute and only opens a socket.
"""

from django.core import signing

SALT = "realtime-ticket"
MAX_AGE_SECONDS = 60


def issue(membership_id) -> str:
    return signing.dumps(str(membership_id), salt=SALT)


def read(ticket: str) -> str | None:
    try:
        return signing.loads(ticket, salt=SALT, max_age=MAX_AGE_SECONDS)
    except signing.BadSignature:
        return None
