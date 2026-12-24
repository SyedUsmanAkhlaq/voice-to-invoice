from rest_framework import serializers

from apps.accounts.models import Role
from apps.common.api import CompanyViewSet
from apps.customers.models import Customer


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = ["id", "name", "phone", "email", "address", "version", "updated_at"]


class CustomerViewSet(CompanyViewSet):
    queryset = Customer.objects.all()
    serializer_class = CustomerSerializer
    write_roles = {Role.OWNER, Role.DISPATCHER}
