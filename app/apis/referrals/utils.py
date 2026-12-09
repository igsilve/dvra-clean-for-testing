import secrets

from db.models import User
from sqlalchemy.orm import Session

# 160 bits: not enumerable, and two codes cannot be correlated.
REFERRAL_CODE_BYTES = 20


def _generate_code() -> str:
    """Generate an unguessable referral code.

    A referral code is redeemable for a discount and links two accounts, so
    it is both a credential and a pseudonymous identifier. Eight characters
    over a 36-symbol alphabet is about 41 bits, which is enumerable; 160
    bits of CSPRNG output is neither guessable nor correlatable.
    """
    return secrets.token_urlsafe(REFERRAL_CODE_BYTES)


def get_referral_code(db: Session, db_user: User) -> str:
    """Get or generate a referral code for the user."""
    if db_user.referral_code is None:
        db_user.referral_code = _generate_code()
        db.add(db_user)
        db.commit()
        db.refresh(db_user)

    return db_user.referral_code
