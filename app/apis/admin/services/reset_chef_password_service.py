from apis.auth.utils import update_user_password
from apis.errors import ErrorResponse
from authz import require_break_glass_secret, require_trusted_network
from config import settings
from db.session import get_db
from fastapi import APIRouter, Depends, HTTPException, Request, status
from password_policy import PasswordPolicyError, validate_password_policy
from apis.strict import StrictModel
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

router = APIRouter()


class ResetChefPasswordRequest(StrictModel):
    new_password: str = Field(min_length=16, max_length=128)


class ResetChefPasswordResponse(BaseModel):
    detail: str


# POST, not GET: this resets a password, and a side-effecting GET can be
# triggered by a cross-site navigation or image tag.
@router.post(
    "/admin/reset-chef-password",
    response_model=ResetChefPasswordResponse,
    responses={403: {"model": ErrorResponse}},
    include_in_schema=False,
    status_code=status.HTTP_200_OK,
)
def get_reset_chef_password(
    request: Request,
    data: ResetChefPasswordRequest,
    db: Session = Depends(get_db),
):
    # Two independent controls, both server-side: the request must come from
    # a trusted operator network, and it must carry the separate recovery
    # secret. The peer-address check alone was no control at all behind a
    # reverse proxy, where every request appears to originate locally.
    require_trusted_network(request)
    require_break_glass_secret(request)

    # The chef account is a privileged system account, so it holds to the
    # shared policy at a raised minimum rather than a weaker one of its own.
    try:
        validate_password_policy(data.new_password, min_length=16)
    except PasswordPolicyError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    # The caller supplies the password rather than the server generating and
    # echoing one, so no secret is ever carried in a response body.
    update_user_password(db, settings.CHEF_USERNAME, data.new_password)

    return ResetChefPasswordResponse(detail="Chef password updated.")
