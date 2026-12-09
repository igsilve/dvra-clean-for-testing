from datetime import datetime

import auth_throttle

from apis.auth.schemas import NewPasswordData
from apis.auth.utils import update_user_password
from apis.auth.utils.text_code_utils import reset_code_matches
from audit import audit_event
from db.models import User
from db.session import get_db
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from rate_limiting import limiter
from sqlalchemy.orm import Session

ACCESS_TOKEN_EXPIRE_MINUTES = 7 * 24 * 60  # 1 week

GENERIC_RESET_FAILURE = "Invalid or expired reset request."

router = APIRouter()


class NewPasswordResponse(BaseModel):
    detail: str


@router.post(
    "/reset-password/new-password",
    response_model=NewPasswordResponse,
    status_code=status.HTTP_200_OK,
)
@limiter.limit("5/hour")
def set_new_password(
    request: Request,
    data: NewPasswordData,
    db: Session = Depends(get_db),
):
    # One generic failure for every rejection below. Distinguishing "no such
    # user" from "expired" from "wrong code" tells an attacker which usernames
    # exist and which codes are live; the specifics are logged server-side.
    invalid = HTTPException(
        status_code=400,
        detail=GENERIC_RESET_FAILURE,
    )

    # Per-account limit. The route's rate limit is keyed by source address, so
    # on its own it does not bound guesses against one targeted account.
    throttle_key = f"reset:{data.username}"
    if auth_throttle.is_throttled(throttle_key):
        audit_event("password_reset_denied", reason="throttled")
        raise invalid

    user = db.query(User).filter(User.username == data.username).first()
    if user is None:
        auth_throttle.record_failure(throttle_key)
        audit_event("password_reset_denied", reason="unknown_username")
        raise invalid

    if not user.reset_password_code:
        auth_throttle.record_failure(throttle_key)
        audit_event("password_reset_denied", reason="not_initiated", user_id=user.id)
        raise invalid

    if datetime.now() > user.reset_password_code_expiry_date:
        auth_throttle.record_failure(throttle_key)
        audit_event("password_reset_denied", reason="code_expired", user_id=user.id)
        raise invalid

    if not reset_code_matches(data.reset_password_code, user.reset_password_code):
        auth_throttle.record_failure(throttle_key)
        audit_event("password_reset_denied", reason="code_mismatch", user_id=user.id)
        raise invalid

    # Clear the code in the same transaction that consumes it, so two parallel
    # requests cannot both pass validation with the same code.
    auth_throttle.record_success(throttle_key)
    user.reset_password_code = None
    user.reset_password_code_expiry_date = None
    db.add(user)
    db.flush()

    # Bumps token_version, which revokes every access token issued before the
    # reset.
    update_user_password(db, user.username, data.new_password)

    audit_event("password_reset_completed", user_id=user.id)
    return {"detail": "Password updated successfully!"}
