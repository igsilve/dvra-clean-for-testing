from apis.auth.utils import (
    RolesBasedAuthChecker,
    get_current_user,
    update_user,
)
from apis.users.schemas import UserRoleUpdate
from audit import audit_event
from db import models
from db.session import get_db
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()


# Assignable roles are an allowlist: an unrecognised or crafted value is
# rejected rather than falling through as permitted, which a blocklist of a
# single role did not achieve.
ASSIGNABLE_ROLES = frozenset(
    {models.UserRole.CUSTOMER.value, models.UserRole.EMPLOYEE.value}
)


@router.put("/users/update_role", response_model=UserRoleUpdate)
def update_user_role(
    user: UserRoleUpdate,
    current_user: Annotated[models.User, Depends(get_current_user)],
    db: Session = Depends(get_db),
    # Who may change a role is decided from the caller's server-derived role,
    # never from the username or role in the request body.
    auth=Depends(RolesBasedAuthChecker([models.UserRole.CHEF])),
):
    if user.role not in ASSIGNABLE_ROLES:
        audit_event(
            "privilege_change_rejected",
            actor_id=current_user.id,
            requested_role=str(user.role),
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Role cannot be assigned through this endpoint",
        )

    db_user = update_user(db, user.username, user)
    if db_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    # A privilege change must not leave tokens minted under the old role
    # usable; bumping the version invalidates them so the user re-authenticates.
    db_user.token_version = (db_user.token_version or 0) + 1
    db.add(db_user)
    db.commit()

    # Both parties, because "who was changed" and "who changed them" are
    # different questions and an incident needs each answered.
    audit_event(
        "privilege_changed",
        actor_id=current_user.id,
        subject_id=db_user.id,
        new_role=str(user.role),
    )

    return current_user
