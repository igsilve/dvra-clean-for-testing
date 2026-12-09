import secrets
from datetime import datetime, timedelta, timezone
from typing import Union

from apis.auth.exceptions import PasswordPolicyError, UserAlreadyExistsException
from audit import audit
from config import settings
from db.models import User, UserRole
from jose import jwt
from passlib.context import CryptContext

ALGORITHM = "HS256"

# Argon2id preferred; bcrypt retained so existing hashes still verify and are
# transparently upgraded on the next successful login. Cost parameters are
# pinned here rather than inherited from library defaults.
pwd_context = CryptContext(
    schemes=["argon2", "bcrypt"],
    deprecated=["bcrypt"],
    argon2__time_cost=3,
    argon2__memory_cost=65536,
    argon2__parallelism=4,
    bcrypt__rounds=12,
)

MIN_PASSWORD_LENGTH = 12


def validate_password_strength(password: str) -> None:
    """Reject passwords that do not meet the minimum policy.

    Enforced at the registration and password-reset boundaries rather than
    inside the hashing primitive, so hashing stays a pure function.
    """
    if password is None or len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordPolicyError(
            f"password must be at least {MIN_PASSWORD_LENGTH} characters"
        )


def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password):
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
    # Every password change revokes tokens issued before it, so a stolen
    # session cannot outlive the reset that was meant to end it. Incremented
    # in SQL rather than in Python to stay correct under concurrent changes.
    db_user.token_version = User.token_version + 1
    db.add(db_user)
    db.commit()
    db.refresh(db_user)

    return db_user


def get_user_by_phone_number(db, phone_number: str) -> User:
    user = db.query(User).filter(User.phone_number == phone_number).first()
    return user


def authenticate_user(db, username: str, password: str):
    user = get_user_by_username(db, username)
    if not user:
        return False

    ok, new_hash = pwd_context.verify_and_update(password, user.password)
    if not ok:
        return False

    # Transparently upgrade a hash stored under a deprecated scheme.
    if new_hash:
        user.password = new_hash
        db.add(user)
        db.commit()

    return user


def create_user(
    db,
    username: str,
    password: str,
    first_name: str,
    last_name: str,
    phone_number: str,
    role: str = UserRole.CUSTOMER,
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
        role=role,
        # Record the consent evidence, not just the flag: without the timestamp
        # and notice version there is no way to show what was agreed to, or when.
        consent_to_processing=consent_to_processing,
        consent_granted_at=(
            datetime.now(timezone.utc) if consent_to_processing else None
        ),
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
        expire = now + timedelta(minutes=15)
    to_encode.update(
        {
            "exp": expire,
            "iat": now,
            "aud": settings.JWT_AUDIENCE,
            "iss": settings.JWT_ISSUER,
            # Without this, two logins by the same account in the same second
            # produce byte-identical tokens, so one session cannot be told
            # apart from another. The identifier is server-generated from a
            # CSPRNG; nothing supplied by the client ever becomes one.
            "jti": secrets.token_urlsafe(32),
        }
    )
    # Read through settings at use time so the key can be rotated.
    encoded_jwt = jwt.encode(to_encode, settings.JWT_SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def revoke_user_tokens(db, user: User) -> None:
    """Invalidate every access token already issued for this account.

    Tokens carry the credential generation they were minted under, so raising
    it strands all of them. Used after a password change and after a role
    change, so an elevation or demotion cannot be straddled by an old session.
    """
    db.query(User).filter(User.id == user.id).update(
        {"token_version": User.token_version + 1}, synchronize_session=False
    )
    db.commit()


def send_code_to_phone_number(phone_number: str, code: str):
    # normally this would send a code to the phone number using
    # a third party service.
    #
    # Neither the code nor the full phone number is recorded: the code is a
    # live credential, and the log is a lower-trust store than the database.
    audit("reset_code_dispatched", phone_number_suffix=phone_number[-4:])
    return True
