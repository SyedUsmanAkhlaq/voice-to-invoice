from django.db import models

from apps.common.models import SyncedModel


class InvalidTransition(Exception):
    pass


class Job(SyncedModel):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        INVOICED = "invoiced", "Invoiced"
        CANCELLED = "cancelled", "Cancelled"

    # The only status changes a person can make. INVOICED is set by billing code.
    TRANSITIONS = {
        Status.SCHEDULED: {Status.IN_PROGRESS, Status.CANCELLED},
        Status.IN_PROGRESS: {Status.COMPLETED, Status.CANCELLED},
        Status.COMPLETED: {Status.IN_PROGRESS},
        Status.INVOICED: set(),
        Status.CANCELLED: {Status.SCHEDULED},
    }

    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT)
    assigned_to = models.ForeignKey(
        "accounts.Membership", null=True, blank=True, on_delete=models.SET_NULL
    )
    title = models.CharField(max_length=200)
    notes = models.TextField(blank=True)
    scheduled_for = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SCHEDULED)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["company", "version"])]

    def __str__(self):
        return self.title

    def check_transition(self, new_status: str) -> None:
        if new_status != self.status and new_status not in self.TRANSITIONS[self.status]:
            raise InvalidTransition(f"A {self.status} job cannot become {new_status}.")
