import secrets
from apis.schemas import MessageResponse
from datetime import datetime, timezone

from apis.auth.utils import get_current_user, get_password_hash, get_user_by_username
from audit import audit
from db.models import User
from db.session import get_db
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()


@router.post(
    "/profile/withdraw-consent",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
)
def withdraw_consent(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Session = Depends(get_db),
):
    """Withdraw consent for the authenticated user and erase personal data."""
    # Resolved from the credential, never from the request body, so withdrawal
    # can only ever affect the caller's own record.
    db_user = get_user_by_username(db, current_user.username)

    # Record the withdrawal, then remove the identifying fields. Order rows are
    # retained for the legal record but no longer resolve to a person.
    db_user.consent_to_processing = False
    db_user.consent_withdrawn_at = datetime.now(timezone.utc)
    db_user.processing_restricted = True

    db_user.first_name = None
    db_user.last_name = None
    db_user.phone_number = f"erased-{db_user.id}"  # unique, non-identifying
    db_user.username = f"erased-{db_user.id}"
    db_user.referral_code = None

    # Hash of a value nobody holds, so the old credentials no longer work and
    # no password-equality check can succeed.
    db_user.password = get_password_hash(secrets.token_urlsafe(32))

    db.add(db_user)
    db.commit()

    audit("consent_withdrawn", user_id=db_user.id)
    return MessageResponse(
        detail="Consent withdrawn and personal information erased"
    )
