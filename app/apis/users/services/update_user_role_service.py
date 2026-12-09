from apis.auth.utils import get_current_user, revoke_user_tokens, update_user
from apis.auth.utils.roles_based_auth_checker import enforce_role, require_chef
from apis.users.schemas import UserRoleUpdate
from audit import audit
from db import models
from db.session import get_db
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()


@router.put(
    "/users/update_role",
    response_model=UserRoleUpdate,
    # Changing anyone's role is a management operation. This route previously
    # required only a valid token, so any authenticated customer could alter
    # another account's role; only granting Chef was refused.
    dependencies=[Depends(require_chef)],
)
async def update_user_role(
    user: UserRoleUpdate,
    current_user: Annotated[models.User, Depends(get_current_user)],
    db: Session = Depends(get_db),
):
    enforce_role(current_user, models.UserRole.CHEF)

    if user.role == models.UserRole.CHEF:
        audit(
            "role_change_denied",
            actor=current_user.username,
            target=user.username,
            requested_role=user.role,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The Chef role cannot be granted through this endpoint",
        )

    target = db.query(models.User).filter(models.User.username == user.username).first()
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    if target.role == models.UserRole.CHEF:
        # Otherwise this endpoint is a way to demote the only privileged
        # account and lock administration out.
        audit(
            "role_change_denied",
            actor=current_user.username,
            target=user.username,
            reason="target_is_chef",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The Chef role cannot be changed through this endpoint",
        )

    db_user = update_user(db, user.username, user)
    # A role change is a privilege change, so the sessions that predate it are
    # retired rather than carried across the boundary.
    revoke_user_tokens(db, db_user)
    audit(
        "role_changed",
        actor=current_user.username,
        target=user.username,
        new_role=user.role,
    )
    return user
