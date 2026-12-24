from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.accounts.models import Membership, Role
from apps.realtime import tickets
from apps.realtime.events import group_name


@database_sync_to_async
def membership_from_ticket(ticket: str):
    membership_id = tickets.read(ticket)
    if membership_id is None:
        return None
    return Membership.objects.filter(pk=membership_id, is_active=True).first()


class CompanyConsumer(AsyncJsonWebsocketConsumer):
    group = None

    async def connect(self):
        query = parse_qs(self.scope["query_string"].decode())
        self.membership = await membership_from_ticket(query.get("ticket", [""])[0])
        if self.membership is None:
            await self.close(code=4401)
            return
        self.group = group_name(self.membership.company_id)
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        if self.group:
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def company_event(self, message):
        if self.membership.role == Role.TECHNICIAN:
            own = message["technician_id"] == str(self.membership.id)
            if message["office_only"] or not own:
                return
        await self.send_json({"event": message["event"], "data": message["data"]})
