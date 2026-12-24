from decimal import Decimal

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F
from django.db.models.functions import Lower

from apps.common.models import BaseModel


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=email.strip().lower(), **extra)
        user.set_password(password)  # never assign the raw password to the field
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        return self.create_user(email, password, **extra)

    def get_by_natural_key(self, email):
        return self.get(email__iexact=email)


class User(AbstractUser):
    # Set up a custom user before the first migration. Switching later is painful.
    username = None
    email = models.EmailField(unique=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    objects = UserManager()

    class Meta:
        constraints = [models.UniqueConstraint(Lower("email"), name="user_email_ci_unique")]

    def __str__(self):
        return self.email


class Company(BaseModel):
    name = models.CharField(max_length=200)
    currency = models.CharField(max_length=3, default="USD")
    tax_rate_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    # Counters. Only change them through the class methods below.
    sync_seq = models.BigIntegerField(default=0, editable=False)
    invoice_seq = models.PositiveIntegerField(default=0, editable=False)

    def __str__(self):
        return self.name

    @classmethod
    def lock(cls, company_id) -> None:
        """
        Hold the company row until commit. Take this before locking any synced
        record, so every transaction locks in the same order and none deadlock.
        no_key=True still lets other transactions insert rows pointing here.
        """
        list(cls.objects.select_for_update(no_key=True).filter(pk=company_id))

    @classmethod
    def _increment(cls, company_id, field: str) -> int:
        # UPDATE ... SET x = x + 1 is atomic and locks the row until commit.
        # Reading the value and then saving x + 1 would race between two requests.
        cls.objects.filter(pk=company_id).update(**{field: F(field) + 1})
        return cls.objects.values_list(field, flat=True).get(pk=company_id)

    @classmethod
    def next_sync_version(cls, company_id) -> int:
        """Call inside a transaction."""
        return cls._increment(company_id, "sync_seq")

    @classmethod
    def next_invoice_number(cls, company_id) -> int:
        """Call inside a transaction."""
        return cls._increment(company_id, "invoice_seq")


class Role(models.TextChoices):
    OWNER = "owner", "Owner"
    DISPATCHER = "dispatcher", "Dispatcher"
    TECHNICIAN = "technician", "Technician"


class Membership(BaseModel):
    """One user can work for several companies, with a different role in each."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="memberships")
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=20, choices=Role.choices)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "company"], name="one_membership_per_company")
        ]

    def __str__(self):
        return f"{self.user} @ {self.company} ({self.role})"
