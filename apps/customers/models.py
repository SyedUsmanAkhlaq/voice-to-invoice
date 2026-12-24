from django.db import models

from apps.common.models import SyncedModel


class Customer(SyncedModel):
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)

    class Meta:
        ordering = ["name", "created_at"]
        indexes = [models.Index(fields=["company", "version"])]

    def __str__(self):
        return self.name
