from rest_framework import serializers

from apps.accounts.models import Membership, Role
from apps.common.api import CompanyRelatedField, CompanyViewSet
from apps.customers.models import Customer
from apps.jobs.models import InvalidTransition, Job
from apps.realtime.events import publish

# Technicians work in the field: they can progress a job and add notes, nothing else.
TECHNICIAN_EDITABLE = {"status", "notes"}


def visible_jobs(queryset, membership):
    """Technicians only see the jobs assigned to them."""
    if membership.role == Role.TECHNICIAN:
        return queryset.filter(assigned_to=membership)
    return queryset


class JobSerializer(serializers.ModelSerializer):
    customer = CompanyRelatedField(queryset=Customer.objects.all())
    assigned_to = CompanyRelatedField(
        queryset=Membership.objects.filter(is_active=True), required=False, allow_null=True
    )
    customer_name = serializers.CharField(source="customer.name", read_only=True)

    class Meta:
        model = Job
        fields = [
            "id",
            "title",
            "customer",
            "customer_name",
            "assigned_to",
            "status",
            "notes",
            "scheduled_for",
            "version",
            "updated_at",
        ]

    def validate_status(self, value):
        if self.instance is None:
            if value != Job.Status.SCHEDULED:
                raise serializers.ValidationError("A new job starts as scheduled.")
            return value
        try:
            self.instance.check_transition(value)
        except InvalidTransition as exc:
            raise serializers.ValidationError(str(exc)) from exc
        return value

    def validate(self, attrs):
        membership = self.context["request"].membership
        if membership.role == Role.TECHNICIAN:
            blocked = set(attrs) - TECHNICIAN_EDITABLE
            if blocked:
                raise serializers.ValidationError(
                    {field: "Technicians cannot change this." for field in blocked}
                )
        return attrs


class JobViewSet(CompanyViewSet):
    queryset = Job.objects.select_related("customer").all()
    serializer_class = JobSerializer

    @property
    def write_roles(self):
        office = {Role.OWNER, Role.DISPATCHER}
        # Technicians may PATCH (field-level rules above), never create or delete.
        return office | {Role.TECHNICIAN} if self.request.method == "PATCH" else office

    def perform_destroy(self, job):
        if job.status == Job.Status.INVOICED:
            raise serializers.ValidationError("An invoiced job cannot be deleted.")
        super().perform_destroy(job)

    def perform_create(self, serializer):
        super().perform_create(serializer)
        self._announce(serializer.instance)

    def perform_update(self, serializer):
        serializer.save()
        self._announce(serializer.instance)

    def _announce(self, job):
        publish(job.company_id, "job.updated", {"id": job.pk}, technician_id=job.assigned_to_id)

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return queryset
        return visible_jobs(queryset, self.request.membership)
