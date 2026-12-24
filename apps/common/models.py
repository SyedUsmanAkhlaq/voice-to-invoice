import uuid

from django.db import models, transaction
from django.utils import timezone


class BaseModel(models.Model):
    # UUIDs instead of 1, 2, 3: a phone can create a record while offline without
    # colliding with anyone, and ids in URLs don't reveal how many rows exist.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class CompanyOwnedModel(BaseModel):
    """A row that belongs to exactly one company (the tenant)."""

    company = models.ForeignKey(
        "accounts.Company", on_delete=models.CASCADE, related_name="%(class)ss"
    )

    class Meta:
        abstract = True


class SyncedModel(CompanyOwnedModel):
    """
    A record that mobile clients keep an offline copy of.

    Every save takes the next number from a per-company counter. A client asks for
    "everything after version N". A counter is safer than `updated_at`, because two
    transactions can commit in a different order from their timestamps and the
    client would skip one of them forever.

    Note: QuerySet.update() skips save(), so never use it on these models.
    """

    version = models.BigIntegerField(default=0, editable=False)
    # Soft delete: offline clients need to be told that a record was removed.
    deleted_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        from apps.accounts.models import Company

        with transaction.atomic():
            # The counter row stays locked until this transaction commits, so
            # versions become visible to readers in increasing order.
            self.version = Company.next_sync_version(self.company_id)
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = {*kwargs["update_fields"], "version", "updated_at"}
            super().save(*args, **kwargs)

    def soft_delete(self):
        self.deleted_at = timezone.now()
        self.save(update_fields=["deleted_at"])
