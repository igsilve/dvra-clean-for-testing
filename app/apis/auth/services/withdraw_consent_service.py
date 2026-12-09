from datetime import datetime, timezone

from apis.auth.utils import get_current_user, get_password_hash, get_user_by_username
from audit import audit_event
from db.models import User
from db.session import get_db
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from secure_random import new_token
from sqlalchemy.orm import Session
from typing_extensions import Annotated


router = APIRouter()


class WithdrawConsentResponse(BaseModel):
    detail: str


@router.post(
    "/profile/withdraw-consent",
    response_model=WithdrawConsentResponse,
    status_code=status.HTTP_200_OK,
)
def withdraw_consent(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Session = Depends(get_db),
):
    """Withdraw consent for the authenticated user and erase personal data.

    The subject is the token's own identity, so there is no request field
    through which one user could erase another's account.
    """
    db_user = get_user_by_username(db, current_user.username)

    # Record the withdrawal, then remove the identifying fields. Order rows are
    # retained for the legal record but are de-identified.
    db_user.consent_to_processing = False
    db_user.consent_withdrawn_at = datetime.now(timezone.utc)
    db_user.processing_restricted = True

    db_user.first_name = None
    db_user.last_name = None
    # Unique but non-identifying. Assigning through the attribute keeps the
    # keyed lookup index in step, so the real number no longer resolves to
    # this account.
    db_user.phone_number = f"erased-{db_user.id}"
    db_user.username = f"erased-{db_user.id}"
    db_user.password = get_password_hash(new_token())  # unusable
    db_user.referral_code = None

    # Tokens minted before the withdrawal stop working immediately rather
    # than lingering until they expire.
    db_user.token_version = (db_user.token_version or 0) + 1

    db.add(db_user)
    db.commit()

    audit_event("consent_withdrawn", user_id=db_user.id)
    return WithdrawConsentResponse(
        detail="Consent withdrawn and personal information erased"
    )
