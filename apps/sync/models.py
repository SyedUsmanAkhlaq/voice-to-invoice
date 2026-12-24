from django.db import models

from apps.common.models import CompanyOwnedModel


class AppliedOperation(CompanyOwnedModel):
    """
    Remembers each offline operation and its outcome. A phone that loses signal
    after sending will send again, and must get the same answer, not a second write.
    """

    op_id = models.UUIDField()
    member = models.ForeignKey("accounts.Membership", on_delete=models.CASCADE)
    result = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["member", "op_id"], name="unique_operation_per_member")
        ]
