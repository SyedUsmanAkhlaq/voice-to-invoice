"""Shared DRF building blocks that keep every query inside the current company."""

from rest_framework import serializers, viewsets

from apps.common.permissions import RolePermission


class CompanyRelatedField(serializers.PrimaryKeyRelatedField):
    """
    A foreign key field that only accepts ids from the caller's company.

    Without this, a user could attach *another company's* customer to their own job
    just by guessing or leaking an id. This is the most common multi-tenant bug.
    """

    def get_queryset(self):
        queryset = super().get_queryset()
        request = self.context.get("request")
        if request is None or not hasattr(request, "membership"):
            return queryset.none()
        queryset = queryset.filter(company=request.membership.company)
        if any(f.name == "deleted_at" for f in queryset.model._meta.fields):
            queryset = queryset.filter(deleted_at__isnull=True)
        return queryset


class CompanyViewSet(viewsets.ModelViewSet):
    """CRUD for a company-owned model, scoped to the current company."""

    permission_classes = [RolePermission]
    # PUT is left out on purpose: PATCH covers updates with less surface area.
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    @property
    def company(self):
        return self.request.membership.company

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):  # schema generation
            return queryset.none()
        queryset = queryset.filter(company=self.company)
        if any(f.name == "deleted_at" for f in queryset.model._meta.fields):
            queryset = queryset.filter(deleted_at__isnull=True)
        return queryset

    def perform_create(self, serializer):
        serializer.save(company=self.company)

    def perform_destroy(self, instance):
        if hasattr(instance, "soft_delete"):
            instance.soft_delete()
        else:
            instance.delete()
