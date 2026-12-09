from apis.auth.utils import get_current_user
from audit import audit_event
from db.models import User
from fastapi import Depends, HTTPException


class RolesBasedAuthChecker:
    def __init__(
        self,
        required_roles,
    ):
        self.required_roles = required_roles

    def __call__(self, user: User = Depends(get_current_user)):
        if user.role not in self.required_roles:
            # The route guard is the first check a denied request meets, so
            # a denial that is not recorded here is not recorded at all -
            # authz.require_roles only sees calls that got past this point.
            audit_event(
                "authorization_denied",
                reason="role_not_permitted",
                user_id=user.id,
                role=str(user.role),
            )
            raise HTTPException(status_code=403, detail="Unauthorized")

        return True
