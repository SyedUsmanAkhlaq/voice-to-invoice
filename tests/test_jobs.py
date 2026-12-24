import pytest

from apps.jobs.models import Job
from tests.conftest import client_for

pytestmark = pytest.mark.django_db


def test_technician_only_sees_assigned_jobs(acme):
    Job.objects.create(company=acme.company, customer=acme.customer, title="Unassigned")
    assert client_for(acme.owner).get("/api/jobs/").json()["count"] == 2
    assert client_for(acme.tech).get("/api/jobs/").json()["count"] == 1


def test_technician_can_progress_a_job_but_not_reassign_it(acme):
    tech = client_for(acme.tech)
    url = f"/api/jobs/{acme.job.id}/"
    assert tech.patch(url, {"status": "in_progress"}).status_code == 200
    assert tech.patch(url, {"title": "Renamed"}).status_code == 400
    assert tech.delete(url).status_code == 403


def test_status_cannot_skip_steps(acme):
    response = client_for(acme.owner).patch(f"/api/jobs/{acme.job.id}/", {"status": "invoiced"})
    assert response.status_code == 400


def test_every_save_gets_a_higher_version(acme):
    first = acme.job.version
    acme.job.notes = "called customer"
    acme.job.save(update_fields=["notes"])
    acme.job.refresh_from_db()
    assert acme.job.version > first


def test_delete_is_soft_and_hides_the_record(acme):
    owner = client_for(acme.owner)
    assert owner.delete(f"/api/price-items/{acme.valve.id}/").status_code == 204
    assert owner.get(f"/api/price-items/{acme.valve.id}/").status_code == 404
    acme.valve.refresh_from_db()
    assert acme.valve.deleted_at is not None
    # The SKU is free again.
    response = owner.post(
        "/api/price-items/", {"sku": "VALVE-HALF", "name": "Valve", "unit_price": "9.00"}
    )
    assert response.status_code == 201


def test_duplicate_sku_is_rejected(acme):
    response = client_for(acme.owner).post(
        "/api/price-items/", {"sku": "VALVE-HALF", "name": "Again", "unit_price": "1"}
    )
    assert response.status_code == 400


def test_invoiced_job_cannot_be_deleted(acme):
    acme.job.status = Job.Status.INVOICED
    acme.job.save()
    assert client_for(acme.owner).delete(f"/api/jobs/{acme.job.id}/").status_code == 400
