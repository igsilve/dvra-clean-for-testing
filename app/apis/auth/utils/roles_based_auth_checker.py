from apis.auth.utils import get_current_user
from audit import audit
from db.models import User, UserRole
from fastapi import Depends, HTTPException


class RolesBasedAuthChecker:
    def __init__(
        self,
        required_roles,
        detail: str = "Unauthorized",
    ):
        self.required_roles = required_roles
        self.detail = detail

    def __call__(self, user: User = Depends(get_current_user)):
        if user.role not in self.required_roles:
            audit(
                "authorization_denied",
                user_id=user.id,
                role=user.role,
                required=[r.value for r in self.required_roles],
            )
            raise HTTPException(status_code=403, detail=self.detail)

        return True


# Administrative and management routes get a named guard rather than an
# open-coded role comparison, so "who may call this" is declared at the route.
require_chef = RolesBasedAuthChecker([UserRole.CHEF])
require_staff = RolesBasedAuthChecker([UserRole.EMPLOYEE, UserRole.CHEF])


def enforce_role(user: User, *allowed: UserRole) -> None:
    """Re-check authorization inside a sensitive service function.

    The route guard is the first line, but a service function can also be
    reached from a new route, a CLI command or a background job, and those
    call paths would not inherit the route's dependency. Enforcing here means
    the check travels with the operation rather than with the URL.
    """
    if user is None or user.role not in allowed:
        audit(
            "authorization_denied_at_service",
            user_id=getattr(user, "id", None),
            role=getattr(user, "role", None),
            required=[r.value for r in allowed],
        )
        raise HTTPException(status_code=403, detail="Unauthorized")
