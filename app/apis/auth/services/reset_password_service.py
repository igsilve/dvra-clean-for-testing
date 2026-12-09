from apis.auth.utils.text_code_utils import generate_and_send_code_to_user
from apis.schemas import MessageResponse
from db.models import User, UserRole
from db.session import get_db
from audit import audit
from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel
from rate_limiting import RESET_REQUEST_LIMIT, limiter
from sqlalchemy.orm import Session

router = APIRouter()

# Returned whether or not the account exists, so the endpoint cannot be used to
# enumerate usernames.
RESET_ACCEPTED = MessageResponse(detail="PIN code sent to your phone number")


class ResetPasswordData(BaseModel):
    username: str


@router.post(
    "/reset-password",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
)
# Bounds both reset-code generation and enumeration attempts.
@limiter.limit(RESET_REQUEST_LIMIT)
def reset_password(
    request: Request,
    data: ResetPasswordData,
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.username == data.username).first()

    # A missing account and a non-customer account both fall through to the
    # same response; the reason is recorded in the audit log instead.
    if not user:
        audit("password_reset_requested", username=data.username, outcome="no_such_user")
        return RESET_ACCEPTED
    if user.role != UserRole.CUSTOMER:
        audit("password_reset_requested", username=data.username, outcome="not_customer")
        return RESET_ACCEPTED

    generate_and_send_code_to_user(user, db)
    audit("password_reset_requested", username=user.username, outcome="code_sent")
    return RESET_ACCEPTED
