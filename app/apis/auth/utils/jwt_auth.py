from apis.auth.schemas import TokenData
from apis.auth.utils.utils import get_user_by_username
from audit import audit
from config import settings
from db.session import get_db
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session
from typing_extensions import Annotated

ALGORITHM = "HS256"

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")


class TokenInvalid(Exception):
    """A bearer token failed verification.

    Transport-neutral on purpose. HTTP callers turn this into a 401 and
    WebSocket handshakes into a policy-violation close, but both reach it
    through resolve_user_from_token, so there is one verification
    implementation rather than two that can drift apart.
    """


def resolve_user_from_token(token: str, db: Session):
    """Verify a token and return the account it authenticates.

    Raises TokenInvalid for every failure, with the reason recorded in the
    audit log rather than returned to the caller.
    """
    try:
        payload = jwt.decode(
            token,
            # Read through settings at use time so the key can be rotated.
            settings.JWT_SECRET_KEY,
            # Pin the accepted algorithm so a token cannot select its own
            # (e.g. "none"), and require the signature and expiry to be checked.
            algorithms=[ALGORITHM],
            # Checked, not merely decoded: a token addressed to another
            # audience or minted by another issuer is not valid here even if
            # it carries a good signature.
            audience=settings.JWT_AUDIENCE,
            issuer=settings.JWT_ISSUER,
            options={
                "verify_signature": True,
                "verify_exp": True,
                "verify_aud": True,
                "verify_iss": True,
                "require_exp": True,
                # Absent claims must fail closed; without this a token simply
                # omitting "aud" would skip the audience check.
                "require_aud": True,
                "require_iss": True,
                "require_sub": True,
                "require_iat": True,
                # Bounded tolerance for clock skew instead of an open window.
                "leeway": settings.JWT_LEEWAY_SECONDS,
            },
        )
        username = payload.get("sub")
        if not isinstance(username, str) or not username:
            raise TokenInvalid
        token_data = TokenData(username=username)
    except JWTError as exc:
        # Reason only, never the token itself.
        audit("token_rejected", reason=type(exc).__name__)
        raise TokenInvalid from exc
    user = get_user_by_username(db, username=token_data.username)
    if user is None:
        audit("token_subject_unknown", username=token_data.username)
        raise TokenInvalid
    # Bumping token_version at reset time only revokes anything if it is
    # checked here, on every authenticated request. A token minted before this
    # field existed has no "ver" claim and is treated as stale.
    if payload.get("ver") != user.token_version:
        audit("token_version_stale", user_id=user.id)
        raise TokenInvalid
    return user


async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Session = Depends(get_db),
):
    try:
        return resolve_user_from_token(token, db)
    except TokenInvalid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
