import json

from django.db import IntegrityError, transaction
from rest_framework.utils.encoders import JSONEncoder

from apps.accounts.models import Company, Role
from apps.catalog.api import PriceItemSerializer
from apps.catalog.models import PriceItem
from apps.customers.api import CustomerSerializer
from apps.customers.models import Customer
from apps.jobs.api import JobSerializer, visible_jobs
from apps.jobs.models import Job
from apps.realtime.events import publish
from apps.sync.models import AppliedOperation

PULL = {
    "customers": (Customer, CustomerSerializer),
    "price_items": (PriceItem, PriceItemSerializer),
    "jobs": (Job, JobSerializer),
}
# What a device may change while offline, and who may do it.
PUSH = {
    "customer": (Customer, CustomerSerializer, {Role.OWNER, Role.DISPATCHER}),
    "job": (Job, JobSerializer, set(Role.values)),
}


def changes_since(membership, since: int, limit: int, context: dict) -> dict:
    """
    One page of everything that changed after version `since`, oldest first. All
    tables share one counter, so a single number is enough to resume from.
    """
    # The tables are read one after another, and writes can commit in between. Fix
    # an upper bound first: everything up to it is already committed and visible.
    # Without it, a later jobs query could move the cursor past a customer change
    # that the earlier customers query ran too soon to see.
    upper = Company.objects.values_list("sync_seq", flat=True).get(pk=membership.company_id)

    rows = []
    for name, (model, _) in PULL.items():
        queryset = model.objects.filter(
            company=membership.company, version__gt=since, version__lte=upper
        )
        if model is Job:
            queryset = queryset.select_related("customer")
        rows += [(row.version, name, row) for row in queryset.order_by("version")[: limit + 1]]
    rows.sort(key=lambda item: item[0])
    page, has_more = rows[:limit], len(rows) > limit

    visible_job_ids = set()
    if membership.role == Role.TECHNICIAN:
        ids = [row.pk for _, name, row in page if name == "jobs"]
        visible_job_ids = set(
            visible_jobs(Job.objects.filter(pk__in=ids), membership).values_list("pk", flat=True)
        )

    records = {name: [] for name in PULL}
    removed = {name: [] for name in PULL}
    for _, name, row in page:
        hidden = (
            name == "jobs" and membership.role == Role.TECHNICIAN and row.pk not in visible_job_ids
        )
        if row.deleted_at or hidden:
            # A first sync has nothing to delete. Later, a job reassigned to someone
            # else has to disappear from this technician's phone.
            if since:
                removed[name].append(str(row.pk))
        else:
            records[name].append(PULL[name][1](row, context=context).data)

    return {
        **records,
        "removed": removed,
        "next_since": page[-1][0] if page else since,
        "has_more": has_more,
    }


def _plain(data) -> dict:
    """UUIDs, decimals and error objects turned into ordinary JSON values."""
    return json.loads(json.dumps(data, cls=JSONEncoder))


def _rejected(errors) -> dict:
    return {"status": "rejected", "errors": errors}


def _apply(operation: dict, context: dict) -> dict:
    membership = context["request"].membership
    model, serializer_class, roles = PUSH[operation["entity"]]
    if membership.role not in roles:
        return _rejected({"detail": "Your role does not allow this."})

    queryset = model.objects.filter(company=membership.company, deleted_at__isnull=True)
    if model is Job:
        queryset = visible_jobs(queryset, membership)

    if operation["action"] == "create":
        if model is Job and membership.role == Role.TECHNICIAN:
            return _rejected({"detail": "Technicians cannot create jobs."})
        if model.objects.filter(pk=operation["id"]).exists():
            return _rejected({"id": ["This id is already in use."]})
        serializer = serializer_class(data=operation["data"], context=context)
        extra = {"id": operation["id"], "company": membership.company}
    else:
        record = queryset.select_for_update().filter(pk=operation["id"]).first()
        if record is None:
            return _rejected({"id": ["Not found."]})
        if record.version != operation["base_version"]:
            # Somebody else changed it first. The server copy wins; the app shows
            # both and the person decides.
            return {"status": "conflict", "record": serializer_class(record, context=context).data}
        serializer = serializer_class(record, data=operation["data"], partial=True, context=context)
        extra = {}

    if not serializer.is_valid():
        return _rejected(serializer.errors)
    record = serializer.save(**extra)
    if model is Job:
        publish(
            membership.company_id,
            "job.updated",
            {"id": record.pk},
            technician_id=record.assigned_to_id,
        )
    return {"status": "applied", "record": serializer_class(record, context=context).data}


def apply_operation(operation: dict, context: dict) -> dict:
    membership = context["request"].membership
    mine = AppliedOperation.objects.filter(member=membership, op_id=operation["op_id"])
    if done := mine.first():
        return done.result
    try:
        with transaction.atomic():
            # Same lock order as every other write (company, then record), so two
            # requests can't deadlock each other.
            Company.lock(membership.company_id)
            result = _plain({"op_id": operation["op_id"], **_apply(operation, context)})
            AppliedOperation.objects.create(
                company=membership.company,
                member=membership,
                op_id=operation["op_id"],
                result=result,
            )
    except IntegrityError:
        if done := mine.first():  # the same operation arrived twice at once
            return done.result
        return _plain({"op_id": operation["op_id"], **_rejected({"detail": "Conflicting data."})})
    return result
