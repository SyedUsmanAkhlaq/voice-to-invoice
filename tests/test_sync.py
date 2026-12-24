import uuid

import pytest

from apps.catalog.models import PriceItem
from apps.customers.models import Customer
from apps.jobs.models import Job
from tests.conftest import client_for

pytestmark = pytest.mark.django_db


def pull(member, since=0, **params):
    return client_for(member).get("/api/sync/changes/", {"since": since, **params}).json()


def push(member, *operations):
    response = client_for(member).post(
        "/api/sync/push/", {"operations": list(operations)}, format="json"
    )
    assert response.status_code == 200, response.json()
    return response.json()["results"]


def op(entity, action, record_id, data, base_version=None, op_id=None):
    operation = {
        "op_id": str(op_id or uuid.uuid4()),
        "entity": entity,
        "action": action,
        "id": str(record_id),
        "data": data,
    }
    if base_version is not None:
        operation["base_version"] = base_version
    return operation


def test_first_sync_pages_through_everything_without_gaps(acme, rival):
    since, seen = 0, []
    while True:
        page = pull(acme.owner, since, limit=2)
        for name in ("customers", "price_items", "jobs"):
            seen += [row["id"] for row in page[name]]
        since = page["next_since"]
        if not page["has_more"]:
            break
    # 1 customer, 3 price items, 1 job, and nothing from the other company
    assert len(seen) == len(set(seen)) == 5
    assert pull(acme.owner, since)["jobs"] == []


def test_later_syncs_report_changes_and_deletions(acme):
    since = pull(acme.owner)["next_since"]
    client_for(acme.owner).delete(f"/api/price-items/{acme.tap.id}/")
    acme.job.notes = "gate code 4411"
    acme.job.save()
    page = pull(acme.owner, since)
    assert page["removed"]["price_items"] == [str(acme.tap.id)]
    assert [job["notes"] for job in page["jobs"]] == ["gate code 4411"]


def test_reassigned_job_is_removed_from_the_technicians_phone(acme):
    since = pull(acme.tech)["next_since"]
    client_for(acme.owner).patch(f"/api/jobs/{acme.job.id}/", {"assigned_to": None}, format="json")
    page = pull(acme.tech, since)
    assert page["jobs"] == []
    assert page["removed"]["jobs"] == [str(acme.job.id)]


def test_offline_update_applies_once_even_if_sent_twice(acme):
    version = Job.objects.get(pk=acme.job.pk).version
    operation = op("job", "update", acme.job.id, {"status": "in_progress"}, version)
    first = push(acme.tech, operation)[0]
    second = push(acme.tech, operation)[0]
    assert first == second
    assert first["status"] == "applied"


def test_stale_edit_is_reported_as_a_conflict_and_not_written(acme):
    stale = Job.objects.get(pk=acme.job.pk).version
    client_for(acme.owner).patch(f"/api/jobs/{acme.job.id}/", {"notes": "from the office"})
    result = push(acme.tech, op("job", "update", acme.job.id, {"notes": "from the van"}, stale))[0]
    assert result["status"] == "conflict"
    assert result["record"]["notes"] == "from the office"
    assert Job.objects.get(pk=acme.job.pk).notes == "from the office"


def test_record_created_offline_keeps_the_phones_id(acme):
    new_id = uuid.uuid4()
    result = push(acme.dispatcher, op("customer", "create", new_id, {"name": "Walk-in"}))[0]
    assert result["status"] == "applied"
    assert Customer.objects.get(pk=new_id).company == acme.company


def test_push_obeys_roles_and_company_boundaries(acme, rival):
    results = push(
        acme.tech,
        op("customer", "create", uuid.uuid4(), {"name": "x"}),
        op("job", "update", rival.job.id, {"notes": "x"}, rival.job.version),
        op("job", "update", acme.job.id, {"title": "x"}, Job.objects.get(pk=acme.job.pk).version),
    )
    assert [r["status"] for r in results] == ["rejected"] * 3
    hijack = op("customer", "create", rival.customer.id, {"name": "mine now"})
    assert push(acme.owner, hijack)[0]["status"] == "rejected"
    assert Customer.objects.get(pk=rival.customer.pk).name == "Sarah Khan"


def test_a_write_in_the_middle_of_a_pull_is_not_skipped(acme, monkeypatch):
    since = pull(acme.owner)["next_since"]
    acme.job.notes = "before"
    acme.job.save()
    real_filter = PriceItem.objects.filter

    def filter_after_others_commit(*args, **kwargs):
        # Customers have been read, jobs have not. Both change right now.
        monkeypatch.setattr(PriceItem.objects, "filter", real_filter)
        acme.customer.phone = "0300"
        acme.customer.save()
        acme.job.notes = "after"
        acme.job.save()
        return real_filter(*args, **kwargs)

    monkeypatch.setattr(PriceItem.objects, "filter", filter_after_others_commit)
    first = pull(acme.owner, since)
    second = pull(acme.owner, first["next_since"])
    assert [c["phone"] for c in first["customers"] + second["customers"]] == ["0300"]
    assert second["jobs"][0]["notes"] == "after"
