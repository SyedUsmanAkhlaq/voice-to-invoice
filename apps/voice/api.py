from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.accounts.models import Role
from apps.catalog.models import PriceItem
from apps.common.api import CompanyRelatedField
from apps.common.permissions import RolePermission
from apps.jobs.models import Job
from apps.realtime.events import publish
from apps.voice.models import JobReport, ReportLine, VoiceNote
from apps.voice.tasks import process_voice_note

AUDIO_EXTENSIONS = {"aac", "m4a", "mp3", "ogg", "wav", "webm"}
OFFICE = {Role.OWNER, Role.DISPATCHER}
EVERYONE = set(Role.values)


def enqueue(note: VoiceNote) -> None:
    # Queue only after commit, or the worker may look for a row that isn't there yet.
    transaction.on_commit(lambda: process_voice_note.delay(str(note.id)))


class VoiceNoteSerializer(serializers.ModelSerializer):
    # The app may choose the id, so re-sending after a dropped connection is safe.
    id = serializers.UUIDField(required=False)
    job = CompanyRelatedField(queryset=Job.objects.all())
    audio = serializers.FileField(required=False, write_only=True)
    report = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = VoiceNote
        fields = ["id", "job", "audio", "transcript", "status", "error", "report", "created_at"]
        read_only_fields = ["status", "error", "created_at"]
        extra_kwargs = {"transcript": {"max_length": 10_000}}

    def validate_audio(self, file):
        if file.name.rsplit(".", 1)[-1].lower() not in AUDIO_EXTENSIONS:
            raise serializers.ValidationError("Unsupported audio format.")
        if file.size > settings.MAX_AUDIO_BYTES:
            raise serializers.ValidationError("Audio file is too large.")
        return file

    def validate_job(self, job):
        membership = self.context["request"].membership
        if membership.role == Role.TECHNICIAN and job.assigned_to_id != membership.id:
            raise serializers.ValidationError("This job is not assigned to you.")
        return job

    def validate(self, attrs):
        if not attrs.get("audio") and not attrs.get("transcript", "").strip():
            raise serializers.ValidationError("Send an audio file or a transcript.")
        return attrs


class VoiceNoteViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = VoiceNoteSerializer
    permission_classes = [RolePermission]
    read_roles = write_roles = EVERYONE

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return VoiceNote.objects.none()
        membership = self.request.membership
        queryset = VoiceNote.objects.filter(company=membership.company).select_related("report")
        if membership.role == Role.TECHNICIAN:
            queryset = queryset.filter(job__assigned_to=membership)
        return queryset

    def create(self, request, *args, **kwargs):
        # A repeat of an upload we already have returns it instead of failing.
        if note := self._existing(request.data.get("id")):
            return Response(self.get_serializer(note).data)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                note = serializer.save(
                    company=request.membership.company, recorded_by=request.membership
                )
                enqueue(note)
        except IntegrityError as exc:
            raise ValidationError({"id": "This id is already in use."}) from exc
        note.refresh_from_db()
        return Response(self.get_serializer(note).data, status=status.HTTP_202_ACCEPTED)

    def _existing(self, note_id):
        if not note_id:
            return None
        try:
            return (
                self.get_queryset()
                .filter(pk=serializers.UUIDField().to_internal_value(note_id))
                .first()
            )
        except ValidationError:
            return None

    @extend_schema(request=None)
    @action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        note = self.get_object()
        with transaction.atomic():
            # The filter makes this safe if two people press retry together.
            changed = VoiceNote.objects.filter(pk=note.pk, status=VoiceNote.Status.FAILED).update(
                status=VoiceNote.Status.QUEUED, error=""
            )
            if not changed:
                raise ValidationError("Only failed notes can be retried.")
            enqueue(note)
        note.refresh_from_db()
        return Response(self.get_serializer(note).data, status=status.HTTP_202_ACCEPTED)


class ReportLineSerializer(serializers.ModelSerializer):
    price_item = CompanyRelatedField(
        queryset=PriceItem.objects.all(), required=False, allow_null=True
    )
    description = serializers.CharField(max_length=200, required=False)
    unit_price = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=0, required=False, allow_null=True
    )

    class Meta:
        model = ReportLine
        fields = ["id", "price_item", "description", "kind", "quantity", "unit_price"]
        read_only_fields = ["kind"]

    def validate(self, attrs):
        # PATCH makes nested fields optional too, but every replaced line needs one.
        if "quantity" not in attrs:
            raise serializers.ValidationError({"quantity": "This field is required."})
        if item := attrs.get("price_item"):
            # A price list item always carries the price list's price.
            attrs.update(description=item.name, kind=item.kind, unit_price=item.unit_price)
        elif not attrs.get("description"):
            raise serializers.ValidationError("A one-off line needs a description.")
        return attrs


class JobReportSerializer(serializers.ModelSerializer):
    lines = ReportLineSerializer(many=True)
    transcript = serializers.CharField(source="voice_note.transcript", read_only=True)

    class Meta:
        model = JobReport
        fields = [
            "id",
            "job",
            "status",
            "transcript",
            "summary",
            "follow_up_needed",
            "follow_up_note",
            "flags",
            "extractor",
            "lines",
            "created_at",
        ]
        read_only_fields = ["job", "status", "flags", "extractor", "created_at"]

    @transaction.atomic
    def update(self, report, data):
        report = JobReport.objects.select_for_update().get(pk=report.pk)
        if report.status != JobReport.Status.NEEDS_REVIEW:
            raise ValidationError("This report has already been reviewed.")
        lines = data.pop("lines", None)
        for field, value in data.items():
            setattr(report, field, value)
        if lines is not None:  # the reviewer sends the full corrected list
            report.lines.all().delete()
            ReportLine.objects.bulk_create(
                ReportLine(report=report, position=i, **line) for i, line in enumerate(lines)
            )
            # Line-level warnings referred to the old lines.
            report.flags = [f for f in report.flags if f.get("line") is None]
        report.save()
        return report


class JobReportViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = JobReportSerializer
    permission_classes = [RolePermission]
    read_roles = EVERYONE
    write_roles = OFFICE
    http_method_names = ["get", "patch", "post", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return JobReport.objects.none()
        membership = self.request.membership
        queryset = (
            JobReport.objects.filter(company=membership.company)
            .select_related("voice_note")
            .prefetch_related("lines")  # avoids one query per report
        )
        if membership.role == Role.TECHNICIAN:
            queryset = queryset.filter(job__assigned_to=membership)
        if wanted := self.request.query_params.get("status"):
            queryset = queryset.filter(status=wanted)
        return queryset

    def _review(self, new_status):
        report = self.get_object()
        with transaction.atomic():
            report = JobReport.objects.select_for_update().get(pk=report.pk)
            if report.status != JobReport.Status.NEEDS_REVIEW:
                raise ValidationError("This report has already been reviewed.")
            if new_status == JobReport.Status.APPROVED:
                lines = list(report.lines.all())
                if not lines:
                    raise ValidationError("A report with no lines cannot be approved.")
                if unpriced := [line.description for line in lines if line.unit_price is None]:
                    raise ValidationError({"unpriced_lines": unpriced})
            report.status = new_status
            report.reviewed_by = self.request.membership
            report.reviewed_at = timezone.now()
            report.save()
            publish(
                report.company_id,
                f"report.{new_status}",
                {"id": report.pk, "job": report.job_id},
                technician_id=report.job.assigned_to_id,
            )
        return Response(self.get_serializer(report).data)

    @extend_schema(request=None)
    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self._review(JobReport.Status.APPROVED)

    @extend_schema(request=None)
    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self._review(JobReport.Status.REJECTED)
