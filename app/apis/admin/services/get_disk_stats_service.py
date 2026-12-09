from apis.admin.schemas import DiskUsage
from apis.admin.utils import DEFAULT_MOUNT, get_disk_usage
from apis.auth.utils import get_current_user
from authz import require_roles, require_trusted_network
from db.models import User, UserRole
from db.session import get_db
from fastapi import APIRouter, Depends, Request, status
from rate_limiting import limiter
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()


@router.get(
    "/admin/stats/disk", response_model=DiskUsage, status_code=status.HTTP_200_OK
)
@limiter.limit("10/minute")
def get_disk_usage_stats(
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    # A mount key chosen from a server-side allowlist, not arguments appended
    # to a command line.
    mount: str = DEFAULT_MOUNT,
    db: Session = Depends(get_db),
):
    # Centralised guards rather than an inline comparison, and the same
    # network restriction the rest of the admin surface carries.
    require_trusted_network(request)
    require_roles(current_user, (UserRole.CHEF,))

    return DiskUsage(**get_disk_usage(mount))
