import secrets
import string

from apis.admin.schemas import ChefPasswordReset
from apis.auth.utils import update_user_password
from audit import audit
from config import settings
from db.session import get_db
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()


def require_reset_token(
    request: Request,
    x_admin_reset_token: Annotated[str | None, Header()] = None,
) -> None:
    """Authenticate the break-glass reset with a pre-shared token.

    The source address alone is not a credential -- it is attacker-influenced
    whenever a proxy sits in front of the app -- so the loopback restriction is
    kept only as an additional constraint on top of the token.
    """
    client_host = request.client.host if request.client else None
    if client_host != "127.0.0.1":
        audit("chef_reset_denied", reason="not_loopback")
        raise HTTPException(
            status_code=403,
            detail="Chef password can be reseted only from the local machine!",
        )

    expected = settings.ADMIN_RESET_TOKEN
    if not expected:
        audit("chef_reset_denied", reason="route_disabled")
        raise HTTPException(status_code=404, detail="Not Found")

    if not x_admin_reset_token or not secrets.compare_digest(
        x_admin_reset_token, expected
    ):
        audit("chef_reset_denied", reason="bad_token")
        raise HTTPException(status_code=401, detail="Could not validate credentials")


@router.get(
    "/admin/reset-chef-password",
    include_in_schema=False,
    response_model=ChefPasswordReset,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_reset_token)],
)
def get_reset_chef_password(
    db: Session = Depends(get_db),
):
    characters = string.ascii_letters + string.digits + "!@#$%^&*()_-+=;:[]"

    new_password = "".join(secrets.choice(characters) for i in range(32))
    update_user_password(db, settings.CHEF_USERNAME, new_password)

    audit("chef_password_reset", username=settings.CHEF_USERNAME)
    return ChefPasswordReset(password=new_password)
