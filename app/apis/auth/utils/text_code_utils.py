import hashlib
import hmac
from datetime import datetime, timedelta

from config import settings
from secure_random import new_token
from db.models import User
from sqlalchemy.orm import Session

from .utils import send_code_to_phone_number

RESET_CODE_TTL = timedelta(minutes=15)

# Derived from the signing key with a distinct label so the two uses cannot be
# confused, rather than reusing the signing key directly.
_RESET_CODE_KEY = hmac.new(
    settings.JWT_SECRET_KEY.encode(), b"password-reset-code-v1", hashlib.sha256
).digest()


def hash_reset_code(code: str) -> str:
    """Derive the stored form of a reset code.

    Keyed HMAC rather than a bare digest: an unkeyed hash of a code is
    attackable offline by anyone who reads the database, whereas an HMAC is
    useless without the server-side key.
    """
    return hmac.new(_RESET_CODE_KEY, code.encode(), hashlib.sha256).hexdigest()


def reset_code_matches(code: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_reset_code(code), stored_hash)


def generate_and_send_code_to_user(user: User, db: Session):
    # A short numeric code is guessable in a few thousand tries; the token is
    # cryptographically random and only its hash is persisted.
    code = new_token()
    user.reset_password_code = hash_reset_code(code)
    user.reset_password_code_expiry_date = datetime.now() + RESET_CODE_TTL
    db.add(user)
    db.commit()

    success = send_code_to_phone_number(user.phone_number, code)
    return success
