import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from tests.conftest import PASSWORD, client_for, make_member

pytestmark = pytest.mark.django_db


def register(client, email="boss@example.com"):
    return client.post(
        "/api/auth/register/",
        {"email": email, "password": PASSWORD, "company_name": "Boss Electric"},
        format="json",
    )


def test_register_creates_owner_who_can_use_the_api():
    client = APIClient()
    body = register(client).json()
    assert body["membership"]["role"] == "owner"

    client.credentials(
        HTTP_AUTHORIZATION=f"Bearer {body['access']}",
        HTTP_X_COMPANY_ID=body["membership"]["company"]["id"],
    )
    assert client.get("/api/company/").json()["name"] == "Boss Electric"


def test_duplicate_email_is_rejected_regardless_of_case():
    client = APIClient()
    assert register(client).status_code == 201
    assert register(client, "BOSS@example.com").status_code == 400


def test_api_is_closed_without_login_or_company(acme):
    anonymous = APIClient()
    assert anonymous.get("/api/jobs/").status_code == 401

    no_header = APIClient()
    no_header.force_authenticate(acme.owner.user)
    assert no_header.get("/api/jobs/").status_code == 403


def test_one_user_can_hold_different_roles_in_two_companies(acme, rival):
    second = make_member(rival.company, Role.TECHNICIAN, acme.owner.user.email)

    assert len(client_for(acme.owner).get("/api/auth/me/").json()) == 2
    # Owner at acme, only a technician at rival.
    assert client_for(acme.owner).patch("/api/company/", {"name": "New"}).status_code == 200
    assert client_for(second).patch("/api/company/", {"name": "Nope"}).status_code == 403


def test_owner_adds_member_without_touching_an_existing_password(acme, rival):
    response = client_for(acme.owner).post(
        "/api/company/members/",
        {"email": rival.tech.user.email, "role": "technician", "password": "another-pass-123"},
    )
    assert response.status_code == 201
    assert User.objects.get(pk=rival.tech.user.pk).check_password(PASSWORD)


def test_dispatcher_cannot_add_members(acme):
    response = client_for(acme.dispatcher).post(
        "/api/company/members/",
        {"email": "new@acme.test", "role": "owner", "password": "another-pass-123"},
    )
    assert response.status_code == 403


def test_last_owner_cannot_be_removed(acme):
    response = client_for(acme.owner).patch(
        f"/api/company/members/{acme.owner.id}/", {"is_active": False}
    )
    assert response.status_code == 400


def test_deactivated_member_loses_access(acme):
    client_for(acme.owner).patch(f"/api/company/members/{acme.tech.id}/", {"is_active": False})
    assert client_for(acme.tech).get("/api/jobs/").status_code == 403


def test_weak_password_for_a_new_member_is_a_validation_error(acme):
    response = client_for(acme.owner).post(
        "/api/company/members/",
        {"email": "new@acme.test", "role": "technician", "password": "123"},
    )
    assert response.status_code == 400
    assert "password" in response.json()
