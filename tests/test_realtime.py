import pytest
from asgiref.sync import async_to_sync, sync_to_async
from channels.testing import WebsocketCommunicator

from apps.realtime import tickets
from config.asgi import application
from tests.conftest import client_for

pytestmark = pytest.mark.django_db(transaction=True)


async def connect(ticket):
    socket = WebsocketCommunicator(application, f"/ws/events/?ticket={ticket}")
    connected, _ = await socket.connect()
    return socket, connected


@pytest.mark.asyncio
async def test_a_bad_ticket_is_refused():
    _, connected = await connect("forged")
    assert not connected


def test_events_reach_the_right_people(acme, rival):
    response = client_for(acme.owner).post("/api/realtime/ticket/")
    owner_ticket = response.json()["ticket"]

    async def scenario():
        owner, _ = await connect(owner_ticket)
        tech, _ = await connect(tickets.issue(acme.tech.id))
        outsider, _ = await connect(tickets.issue(rival.owner.id))

        @sync_to_async
        def send_note():
            client_for(acme.tech).post(
                "/api/voice-notes/", {"job": acme.job.id, "transcript": "Fitted a mixer tap."}
            )

        await send_note()
        assert (await owner.receive_json_from())["event"] == "report.ready"
        assert (await tech.receive_json_from())["event"] == "report.ready"
        assert await outsider.receive_nothing()
        for socket in (owner, tech, outsider):
            await socket.disconnect()

    async_to_sync(scenario)()
