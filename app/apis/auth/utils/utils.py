from datetime import datetime, timedelta, timezone
from typing import Union

import auth_throttle
import jwt
from apis.auth.exceptions import UserAlreadyExistsException
from audit import audit_event
from config import settings
from db.models import User, UserRole
from field_encryption import blind_index
from passlib.context import CryptContext
from password_policy import MIN_PASSWORD_LENGTH, validate_password_policy  # noqa: F401
from secure_random import new_uuid4

# Deliberately not bound here. A module-level copy is taken once at import,
# so rotating the key means editing or restarting rather than re-reading it,
# and the two copies can disagree. Read through settings at use time.
ALGORITHM = "HS256"
ACCESS_TOKEN_TTL = timedelta(minutes=15)

# Argon2id preferred, bcrypt retained so existing hashes still verify and are
# transparently upgraded on the next successful login. Cost parameters are
# pinned here rather than inherited from whatever the library defaults to.
pwd_context = CryptContext(
    schemes=["argon2", "bcrypt"],
    deprecated=["bcrypt"],
    # The "id" variant is stated rather than inherited: a library upgrade
    # that moved the default to argon2i would silently weaken resistance to
    # GPU-accelerated cracking.
    argon2__type="ID",
    argon2__time_cost=3,
    argon2__memory_cost=65536,
    argon2__parallelism=4,
    bcrypt__rounds=12,
)


def verify_password(plain_password: str, hashed_password: str):
    """Return (ok, new_hash); new_hash is set when the stored hash is outdated."""
    return pwd_context.verify_and_update(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    # Delegates to the shared policy so user and system accounts cannot drift
    # apart; see app/password_policy.py.
    validate_password_policy(password)
    return pwd_context.hash(password)


def get_user_by_username(db, username: str) -> User:
    user = db.query(User).filter(User.username == username).first()
    return user


def get_user_by_id(db, user_id: int) -> User:
    user = db.query(User).filter(User.id == user_id).first()
    return user


def update_user_password(db, username: str, password: str) -> User:
    db_user = get_user_by_username(db, username)
    db_user.password = get_password_hash(password)
    # Revoke every token issued before this change.
    db_user.token_version = (db_user.token_version or 0) + 1
    db.add(db_user)
    db.commit()
    db.refresh(db_user)

    return db_user


def get_user_by_phone_number(db, phone_number: str) -> User:
    # Matched on the keyed blind index: the stored phone number is encrypted
    # with a fresh nonce each time and cannot be compared directly.
    return (
        db.query(User)
        .filter(User.phone_number_index == blind_index(phone_number))
        .first()
    )


def authenticate_user(db, username: str, password: str):
    # Checked before any credential verification, so a blocked attempt does no
    # password-hashing work and gains no timing signal.
    if auth_throttle.is_throttled(username):
        return False

    user = get_user_by_username(db, username)
    if not user:
        # Tracked for unknown usernames too, so probing for valid accounts is
        # throttled the same way as guessing a known one.
        auth_throttle.record_failure(username)
        return False
    ok, new_hash = verify_password(password, user.password)
    if not ok:
        auth_throttle.record_failure(username)
        return False
    auth_throttle.record_success(username)
    # The stored hash used a deprecated scheme or cost; upgrade it now that the
    # plaintext is available and known good.
    if new_hash is not None:
        user.password = new_hash
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


def create_user(
    db,
    username: str,
    password: str,
    first_name: str,
    last_name: str,
    phone_number: str,
    role: str = UserRole.CUSTOMER,
    *,
    consent_to_processing: bool = False,
    privacy_notice_version: str | None = None,
):
    if get_user_by_phone_number(db, phone_number) or get_user_by_username(db, username):
        raise UserAlreadyExistsException()

    hashed_password = get_password_hash(password)
    db_user = User(
        username=username,
        password=hashed_password,
        first_name=first_name,
        last_name=last_name,
        phone_number=phone_number,
        phone_number_index=blind_index(phone_number),
        role=role,
        consent_to_processing=consent_to_processing,
        # Timestamped only when consent was actually given, so the absence of
        # a timestamp is itself evidence that it was not.
        consent_granted_at=datetime.now() if consent_to_processing else None,
        privacy_notice_version=(
            privacy_notice_version if consent_to_processing else None
        ),
    )
    db.add(db_user)
    db.commit()
    db.refresh(db_user)

    return db_user


def create_user_if_not_exists(
    db,
    username: str,
    password: str,
    first_name: str,
    last_name: str,
    phone_number: str,
    role: str = UserRole.CUSTOMER,
):
    try:
        return create_user(
            db, username, password, first_name, last_name, phone_number, role
        )
    except UserAlreadyExistsException:
        return None


def update_user(db, username: str, user):
    db_user = get_user_by_username(db, username)

    for var, value in vars(user).items():
        if value:
            setattr(db_user, var, value)

    db.add(db_user)
    db.commit()
    db.refresh(db_user)

    return db_user


def create_access_token(data: dict, expires_delta: Union[timedelta, None] = None):
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + ACCESS_TOKEN_TTL
    # Issuer and audience are stamped here and required at verification, so a
    # token minted for another service is not accepted by this one.
    to_encode.update(
        {
            "exp": expire,
            "iat": now,
            "nbf": now,
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
            # Unique per token, so an individual token can be revoked before
            # it expires.
            "jti": new_uuid4(),
        }
    )
    encoded_jwt = jwt.encode(to_encode, settings.JWT_SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def send_code_to_phone_number(phone_number: str, code: str):
    # normally this would send a code to the phone number using
    # a third party service.
    #
    # The delivery is recorded; the code is not. Printing it put a working
    # credential into stdout, where it outlives the five-minute expiry in
    # whatever the log driver forwards to.
    audit_event("verification_code_sent", phone_number=phone_number)
    return True
