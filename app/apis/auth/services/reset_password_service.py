from apis.auth.utils.text_code_utils import generate_and_send_code_to_user
from apis.strict import StrictModel
from audit import audit_event
from db.models import User, UserRole
from db.session import get_db
from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, constr
from rate_limiting import limiter
from sqlalchemy.orm import Session

router = APIRouter()

# Returned regardless of whether the username exists or is eligible, so the
# endpoint cannot be used to enumerate accounts.
GENERIC_RESET_RESPONSE = {"detail": "If the account exists, a PIN code has been sent."}


class ResetPasswordData(StrictModel):
    username: constr(min_length=1, max_length=64)


class ResetPasswordResponse(BaseModel):
    detail: str


@router.post(
    "/reset-password",
    response_model=ResetPasswordResponse,
    status_code=status.HTTP_200_OK,
)
@limiter.limit("3/hour")
def reset_password(
    request: Request,
    data: ResetPasswordData,
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.username == data.username).first()

    if user is not None and user.role == UserRole.CUSTOMER:
        generate_and_send_code_to_user(user, db)

    # Whether a code was actually sent is recorded, because the response is
    # deliberately identical either way and the log is the only place that
    # distinction survives.
    audit_event(
        "password_reset_requested",
        username=data.username,
        code_sent=user is not None and user.role == UserRole.CUSTOMER,
    )
    return GENERIC_RESET_RESPONSE
