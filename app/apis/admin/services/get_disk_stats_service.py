from apis.admin.schemas import DiskUsage
from apis.admin.utils import get_disk_usage
from apis.auth.utils import get_current_user
from apis.auth.utils.roles_based_auth_checker import (
    RolesBasedAuthChecker,
    enforce_role,
)
from db.models import User, UserRole
from db.session import get_db
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()


@router.get(
    "/admin/stats/disk",
    response_model=DiskUsage,
    status_code=status.HTTP_200_OK,
    # An administrative route carries a named admin guard, so the permission
    # is visible at the route and cannot be lost by editing the body. The
    # wording is the one this endpoint already returned.
    dependencies=[
        Depends(
            RolesBasedAuthChecker(
                [UserRole.CHEF],
                detail="Only Chef is authorized to get current disk stats!",
            )
        )
    ],
)
def get_disk_usage_stats(
    current_user: Annotated[User, Depends(get_current_user)],
    parameters: str = "",
    db: Session = Depends(get_db),
):
    # Kept as a second check. The previous form compared the role against
    # UserRole.CHEF.value, which only worked because UserRole subclasses str;
    # comparing against the enum member does not depend on that.
    enforce_role(current_user, UserRole.CHEF)

    usage = get_disk_usage(parameters)
    return DiskUsage(output=usage)
