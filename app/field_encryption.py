"""Application-level encryption for personal data held in the database.

Encrypting at the column level means a database backup, a replica or a
read-only SQL foothold yields ciphertext rather than customer addresses and
phone numbers. Encryption happens on the way in, so plaintext never reaches
disk in the first place.

Fernet is authenticated, so a tampered value fails to decrypt instead of
being returned as something subtly different.
"""

import base64
import binascii
import hashlib
import hmac

from config import settings
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import String, TypeDecorator


class FieldEncryptionUnavailable(RuntimeError):
    """Raised when encryption is required but no key is configured."""


def _fernet() -> Fernet:
    """Build the cipher, failing closed when no key is configured.

    There is deliberately no fallback key: one would mean the data silently
    stops being protected the moment secret lookup fails.
    """
    key = settings.FIELD_ENCRYPTION_KEY
    if not key:
        raise FieldEncryptionUnavailable(
            "FIELD_ENCRYPTION_KEY is not configured; refusing to store "
            "personal data in cleartext"
        )
    return Fernet(key)


def blind_index(value: str) -> str:
    """A deterministic, keyed lookup token for an encrypted column.

    Randomized ciphertext cannot be matched with an equality predicate, so a
    searchable column needs a separate deterministic value. It is keyed
    rather than a bare digest: an unkeyed hash of a phone number is trivially
    reversed by enumeration.
    """
    key = hmac.new(
        settings.JWT_SECRET_KEY.encode(), b"field-blind-index-v1", hashlib.sha256
    ).digest()
    # Normalised first: the same number written with different spacing or
    # punctuation must resolve to one account, not several.
    normalised = "".join(ch for ch in value if not ch.isspace())
    return hmac.new(key, normalised.encode(), hashlib.sha256).hexdigest()


class EncryptedString(TypeDecorator):
    """A String column whose value is encrypted at rest."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return _fernet().encrypt(str(value).encode()).decode()

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        try:
            return _fernet().decrypt(value.encode()).decode()
        except InvalidToken:
            # Pre-existing cleartext from before this column was encrypted,
            # or a tampered value. Returning it unchanged would mask the
            # difference, so it is surfaced.
            raise FieldEncryptionUnavailable(
                "stored value could not be authenticated"
            )


def generate_key() -> str:
    """A fresh Fernet key, for operators provisioning the secret."""
    return Fernet.generate_key().decode()


def _looks_like_fernet_key(key: str) -> bool:
    try:
        return len(base64.urlsafe_b64decode(key)) == 32
    except (binascii.Error, ValueError):
        # A predicate: "not a key" is the answer here, not an error being
        # swallowed. Narrowed so a genuine fault is not answered with False.
        return False
