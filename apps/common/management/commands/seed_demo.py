"""Fill an empty database with a made-up company to try the app with."""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import Company, Membership, Role, User
from apps.catalog.models import PriceItem
from apps.customers.models import Customer
from apps.jobs.models import Job

PASSWORD = "demo-pass-123"
PRICES = {
    "VALVE-HALF": "12.50", "TAP-MIX": "89.00", "TRAP-P": "9.75", "HOSE-FLEX": "8.00",
    "VALVE-FILL": "18.00", "RING-WAX": "4.50", "BRK-20": "14.00", "OUT-DUP": "6.00",
    "OUT-GFCI": "22.00", "SW-LIGHT": "5.50", "LED-DOWN": "16.00", "ALARM-SMK": "27.00",
    "FIL-AIR": "15.00", "CAP-RUN": "24.00", "STAT-DIG": "65.00", "PUMP-CON": "72.00",
    "CONT-24": "31.00", "LAB-STD": "60.00", "LAB-EMG": "110.00",
}  # fmt: skip


class Command(BaseCommand):
    help = "Create demo users, a price list and a job (development only)."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("The demo data has a public password; DEBUG must be on.")
        if User.objects.filter(email="owner@demo.test").exists():
            self.stdout.write("Demo data is already there.")
            return
        company = Company.objects.create(name="Demo Home Services", tax_rate_percent=10)
        members = {}
        for role in Role.values:
            user = User.objects.create_user(f"{role}@demo.test", PASSWORD)
            members[role] = Membership.objects.create(user=user, company=company, role=role)
        catalog = json.loads((settings.BASE_DIR / "evals" / "catalog.json").read_text())
        for item in catalog:
            PriceItem.objects.create(
                company=company,
                unit_price=PRICES[item["sku"]],
                sku=item["sku"],
                name=item["name"],
                kind=item.get("kind", "part"),
                aliases=item["aliases"],
            )
        customer = Customer.objects.create(
            company=company, name="Sarah Khan", address="12 Example Street"
        )
        Job.objects.create(
            company=company,
            customer=customer,
            assigned_to=members[Role.TECHNICIAN],
            title="Leaking kitchen tap",
        )
        self.stdout.write(
            self.style.SUCCESS(f"Sign in as owner@demo.test or technician@demo.test / {PASSWORD}")
        )
