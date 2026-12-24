from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from apps.common.models import SyncedModel


class PriceItem(SyncedModel):
    """
    The company's price book. Prices on a report or invoice always come from here,
    never from the AI, so a model mistake cannot invent a price.
    """

    class Kind(models.TextChoices):
        PART = "part", "Part"
        LABOR = "labor", "Labor"

    sku = models.CharField(max_length=40)
    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.PART)
    unit_price = models.DecimalField(
        max_digits=10, decimal_places=2, validators=[MinValueValidator(0)]
    )
    # Other things technicians call this item, used to match spoken words.
    aliases = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["company", "version"])]
        constraints = [
            # Partial unique index: a deleted item's SKU can be used again.
            models.UniqueConstraint(
                fields=["company", "sku"],
                condition=Q(deleted_at__isnull=True),
                name="unique_live_sku_per_company",
            )
        ]

    def __str__(self):
        return f"{self.sku} {self.name}"
