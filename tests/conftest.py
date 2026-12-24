import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Company, Membership, Role, User
from apps.catalog.models import PriceItem
from apps.customers.models import Customer
from apps.jobs.models import Job

PASSWORD = "correct-horse-battery"


def make_member(company, role, email):
    user = User.objects.filter(email=email).first() or User.objects.create_user(email, PASSWORD)
    return Membership.objects.create(user=user, company=company, role=role)


def client_for(membership) -> APIClient:
    client = APIClient()
    client.force_authenticate(membership.user)
    client.credentials(HTTP_X_COMPANY_ID=str(membership.company_id))
    return client


class Workspace:
    """A company with one person in each role, a customer, a price list and a job."""

    def __init__(self, slug):
        self.company = Company.objects.create(name=f"{slug} Plumbing", tax_rate_percent=10)
        self.owner = make_member(self.company, Role.OWNER, f"owner@{slug}.test")
        self.dispatcher = make_member(self.company, Role.DISPATCHER, f"desk@{slug}.test")
        self.tech = make_member(self.company, Role.TECHNICIAN, f"tech@{slug}.test")
        self.customer = Customer.objects.create(company=self.company, name="Sarah Khan")
        self.valve = self.item("VALVE-HALF", "Half inch shutoff valve", "12.50", ["shutoff valve"])
        self.tap = self.item("TAP-MIX", "Kitchen mixer tap", "89.00", ["mixer tap", "mixer"])
        self.labor = self.item("LAB-STD", "Standard labor", "60.00", ["labour"], "labor")
        self.job = Job.objects.create(
            company=self.company,
            customer=self.customer,
            assigned_to=self.tech,
            title="Leaking kitchen tap",
        )

    def item(self, sku, name, price, aliases, kind="part"):
        return PriceItem.objects.create(
            company=self.company, sku=sku, name=name, unit_price=price, aliases=aliases, kind=kind
        )


@pytest.fixture
def acme(db):
    return Workspace("acme")


@pytest.fixture
def rival(db):
    return Workspace("rival")
