"""
Multi-tenant access control.

The client says which company it is acting for in the X-Company-ID header. We never
trust that on its own: the user must hold an active membership in that company.
"""

import uuid

from rest_framework.permissions import BasePermission

from apps.accounts.models import Membership, Role

COMPANY_HEADER = "X-Company-ID"


def membership_for(user, company_id) -> Membership | None:
    try:
        company_id = uuid.UUID(str(company_id))
    except ValueError:
        return None
    return (
        Membership.objects.select_related("company")
        .filter(user=user, company_id=company_id, is_active=True)
        .first()
    )


class IsCompanyMember(BasePermission):
    message = f"Send a valid {COMPANY_HEADER} header for a company you belong to."

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        membership = membership_for(request.user, request.headers.get(COMPANY_HEADER, ""))
        if membership is None:
            return False
        request.membership = membership
        return True


class RolePermission(IsCompanyMember):
    """
    Views declare which roles may perform writes:

        write_roles = {Role.OWNER, Role.DISPATCHER}

    Any member may read, unless the view also sets `read_roles`.
    """

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        is_read = request.method in ("GET", "HEAD", "OPTIONS")
        allowed = getattr(view, "read_roles" if is_read else "write_roles", None)
        if allowed is None:
            # Reads default to "any member". Writes default to owner only.
            allowed = set(Role.values) if is_read else {Role.OWNER}
        if request.membership.role not in allowed:
            self.message = "Your role does not allow this action."
            return False
        return True
