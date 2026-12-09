import hmac
import secrets
from datetime import datetime, timedelta
from hashlib import sha256

from config import settings
from db.models import User
from sqlalchemy.orm import Session

from .utils import send_code_to_phone_number

# A six-digit space (1,000,000 codes) rather than four (10,000). Combined with
# MAX_ATTEMPTS below this leaves guessing well short of practical.
CODE_DIGITS = 6
CODE_TTL = timedelta(minutes=15)
# Wrong guesses allowed against one code before it is discarded entirely.
MAX_ATTEMPTS = 5


def hash_reset_code(code: str) -> str:
    """Keyed digest of a reset code.

    An unkeyed hash of a six-digit code would be exhausted in under a second,
    so the server secret is mixed in as a pepper. The digest is what gets
    stored; the code itself only ever travels to the user's phone.
    """
    return hmac.new(
        settings.JWT_SECRET_KEY.encode(), code.encode(), sha256
    ).hexdigest()


def reset_code_matches(user: User, candidate: str) -> bool:
    """Compare a submitted code against the stored digest in constant time."""
    if not user.reset_password_code:
        return False
    return hmac.compare_digest(user.reset_password_code, hash_reset_code(candidate))


def generate_and_send_code_to_user(user: User, db: Session):
    code = f"{secrets.randbelow(10 ** CODE_DIGITS):0{CODE_DIGITS}d}"
    user.reset_password_code = hash_reset_code(code)
    user.reset_password_code_expiry_date = datetime.now() + CODE_TTL
    # A new code starts a fresh attempt budget; requesting another code is
    # already rate limited, so this cannot be used to refill the budget faster
    # than the limiter allows.
    user.reset_password_attempts = 0
    db.add(user)
    db.commit()

    success = send_code_to_phone_number(user.phone_number, code)
    return success
