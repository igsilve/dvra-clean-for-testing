from datetime import datetime

from apis.schemas import MessageResponse
from apis.auth.schemas import NewPasswordData
from apis.auth.utils import update_user_password
from apis.auth.utils.text_code_utils import MAX_ATTEMPTS, reset_code_matches
from audit import audit
from db.models import User
from db.session import get_db
from fastapi import APIRouter, Depends, HTTPException, Request, status
from rate_limiting import RESET_SUBMIT_LIMIT, limiter
from sqlalchemy.orm import Session

ACCESS_TOKEN_EXPIRE_MINUTES = 7 * 24 * 60  # 1 week

router = APIRouter()


def _reset_failed() -> HTTPException:
    """The single response for every failure of this endpoint.

    Unknown user, never-initiated, expired, wrong code and exhausted attempts
    all look identical from outside. Distinguishing them would say whether an
    account exists and whether a reset is in flight; the specific reason goes
    to the audit log instead.
    """
    return HTTPException(
        status_code=400,
        detail="Invalid or expired password reset request",
    )


@router.post(
    "/reset-password/new-password",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
)
# Bounds brute-forcing the reset code to the configured attempts per hour.
@limiter.limit(RESET_SUBMIT_LIMIT)
def set_new_password(
    request: Request,
    data: NewPasswordData,
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.username == data.username).first()
    if not user:
        audit("password_reset_failed", reason="no_such_user")
        raise _reset_failed()

    if not user.reset_password_code or not user.reset_password_code_expiry_date:
        audit("password_reset_failed", reason="not_initiated", user_id=user.id)
        raise _reset_failed()

    if datetime.now() > user.reset_password_code_expiry_date:
        _discard_code(db, user)
        audit("password_reset_failed", reason="expired", user_id=user.id)
        raise _reset_failed()

    if user.reset_password_attempts >= MAX_ATTEMPTS:
        _discard_code(db, user)
        audit("password_reset_failed", reason="attempts_exhausted", user_id=user.id)
        raise _reset_failed()

    if not reset_code_matches(user, data.reset_password_code):
        user.reset_password_attempts = user.reset_password_attempts + 1
        db.add(user)
        db.commit()
        audit(
            "password_reset_failed",
            reason="wrong_code",
            user_id=user.id,
            attempts=user.reset_password_attempts,
        )
        raise _reset_failed()

    # Consume the code in one conditional UPDATE. The filter on the current
    # digest is what makes this one-time: two concurrent requests carrying the
    # same code both reach here, but only the first matches a row, and the
    # second is told the request is invalid. Existing sessions are revoked by
    # update_user_password below.
    consumed = (
        db.query(User)
        .filter(
            User.id == user.id,
            User.reset_password_code == user.reset_password_code,
        )
        .update(
            {
                "reset_password_code": None,
                "reset_password_code_expiry_date": None,
                "reset_password_attempts": 0,
            },
            synchronize_session=False,
        )
    )
    db.commit()
    if consumed != 1:
        audit("password_reset_failed", reason="code_already_used", user_id=user.id)
        raise _reset_failed()

    update_user_password(db, user.username, data.new_password)
    audit("password_reset_completed", user_id=user.id)

    return MessageResponse(detail="Password updated successfully!")


def _discard_code(db: Session, user: User) -> None:
    """Drop an unusable code so it cannot be attacked further."""
    user.reset_password_code = None
    user.reset_password_code_expiry_date = None
    user.reset_password_attempts = 0
    db.add(user)
    db.commit()
