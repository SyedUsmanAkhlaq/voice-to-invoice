"""The most important tests in the project: one company must never see another's data."""

import pytest

from tests.conftest import client_for

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "url", ["/api/jobs/{job}/", "/api/customers/{customer}/", "/api/price-items/{item}/"]
)
def test_other_companys_records_are_not_found(acme, rival, url):
    url = url.format(job=rival.job.id, customer=rival.customer.id, item=rival.valve.id)
    owner = client_for(acme.owner)
    assert owner.get(url).status_code == 404
    assert owner.patch(url, {}).status_code == 404
    assert owner.delete(url).status_code == 404


def test_cannot_link_another_companys_customer_or_technician(acme, rival):
    response = client_for(acme.owner).post(
        "/api/jobs/",
        {"title": "x", "customer": rival.customer.id, "assigned_to": rival.tech.id},
    )
    assert response.status_code == 400
    assert set(response.json()) == {"customer", "assigned_to"}


def test_cannot_use_a_company_header_you_do_not_belong_to(acme, rival):
    client = client_for(acme.owner)
    client.credentials(HTTP_X_COMPANY_ID=str(rival.company.id))
    assert client.get("/api/jobs/").status_code == 403
