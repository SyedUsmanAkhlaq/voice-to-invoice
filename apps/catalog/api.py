from rest_framework import serializers

from apps.accounts.models import Role
from apps.catalog.models import PriceItem
from apps.common.api import CompanyViewSet


class PriceItemSerializer(serializers.ModelSerializer):
    aliases = serializers.ListField(
        child=serializers.CharField(max_length=100), required=False, max_length=20
    )

    class Meta:
        model = PriceItem
        fields = ["id", "sku", "name", "kind", "unit_price", "aliases", "version", "updated_at"]

    def validate_sku(self, value):
        # DRF can't build this check itself because `company` is not a client field.
        company = self.context["request"].membership.company
        clash = PriceItem.objects.filter(company=company, sku=value, deleted_at__isnull=True)
        if self.instance:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError("This SKU is already in your price list.")
        return value


class PriceItemViewSet(CompanyViewSet):
    queryset = PriceItem.objects.all()
    serializer_class = PriceItemSerializer
    write_roles = {Role.OWNER}
