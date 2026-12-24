from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.permissions import IsCompanyMember
from apps.realtime import tickets


class TicketView(APIView):
    permission_classes = [IsCompanyMember]

    @extend_schema(request=None, responses={200: None})
    def post(self, request):
        return Response({"ticket": tickets.issue(request.membership.id)})
