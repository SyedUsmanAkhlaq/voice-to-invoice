from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import generics, permissions, response, status, views
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from apps.accounts.models import Company, Membership, Role
from apps.accounts.serializers import (
    AddMemberSerializer,
    CompanySerializer,
    MembershipSerializer,
    RegisterSerializer,
    UpdateMemberSerializer,
)
from apps.common.permissions import RolePermission


class RegisterView(views.APIView):
    authentication_classes: list = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(request=RegisterSerializer, responses={201: MembershipSerializer})
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = serializer.save()
        refresh = RefreshToken.for_user(membership.user)
        return response.Response(
            {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "membership": MembershipSerializer(membership).data,
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(TokenObtainPairView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


class MeView(generics.ListAPIView):
    """The companies the signed-in user belongs to. No company header needed."""

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = MembershipSerializer
    pagination_class = None

    def get_queryset(self):
        return (
            Membership.objects.filter(user=self.request.user, is_active=True)
            .select_related("user", "company")
            .order_by("created_at")
        )


class CompanyView(generics.RetrieveUpdateAPIView):
    serializer_class = CompanySerializer
    permission_classes = [RolePermission]
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self):
        return self.request.membership.company


class MemberListView(generics.ListCreateAPIView):
    permission_classes = [RolePermission]
    read_roles = {Role.OWNER, Role.DISPATCHER}
    write_roles = {Role.OWNER}

    def get_queryset(self):
        return (
            Membership.objects.filter(company=self.request.membership.company)
            .select_related("user", "company")
            .order_by("created_at")
        )

    def get_serializer_class(self):
        return AddMemberSerializer if self.request.method == "POST" else MembershipSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = serializer.save()
        return response.Response(
            MembershipSerializer(membership).data, status=status.HTTP_201_CREATED
        )


class MemberDetailView(generics.UpdateAPIView):
    permission_classes = [RolePermission]
    write_roles = {Role.OWNER}
    serializer_class = UpdateMemberSerializer
    http_method_names = ["patch", "options"]

    def get_queryset(self):
        return Membership.objects.filter(company=self.request.membership.company)

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        # Without the lock, two owners could demote each other at the same moment
        # and both pass the "is there another owner?" check.
        Company.lock(request.membership.company_id)
        return super().update(request, *args, **kwargs)
