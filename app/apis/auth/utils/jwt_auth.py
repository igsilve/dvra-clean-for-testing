import jwt
import token_revocation
from apis.auth.schemas import TokenData
from apis.auth.utils.utils import get_user_by_username
from audit import actor_id_var
from config import settings
from db.session import get_db
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jwt import PyJWTError
from sqlalchemy.orm import Session
from typing_extensions import Annotated

# Single, explicitly pinned algorithm.
ALGORITHM = "HS256"

# The verifier's policy, stated in one place so no check can be turned off by
# accident at a call site. Signature verification is never optional and there
# is no configuration switch that can disable it.
JWT_DECODE_OPTIONS = {
    "verify_signature": True,
    "verify_exp": True,
    "verify_nbf": True,
    "verify_iat": True,
    "verify_iss": True,
    "verify_aud": True,
    # A token missing any of these is rejected rather than treated as having
    # an absent-but-acceptable claim.
    "require": ["exp", "iat", "nbf", "aud", "iss", "sub", "jti"],
    # The audience must match exactly; without this a token carrying several
    # audiences is accepted as long as one of them happens to match.
    "strict_aud": True,
}

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")


def verify_access_token(token: str) -> dict:
    """Decode and verify an access token.

    The signature is always verified and the accepted algorithm is pinned to a
    single symmetric algorithm, so a token presenting `alg: none` or an
    asymmetric algorithm is rejected rather than trusted. This is the only token
    verification path in the application; HTTP and WebSocket callers share it.

    PyJWT additionally refuses an asymmetric key handed to an HMAC algorithm,
    which is the confusion that repeatedly broke the library this replaced.
    """
    return jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[ALGORITHM],
        issuer=settings.JWT_ISSUER,
        audience=settings.JWT_AUDIENCE,
        options=JWT_DECODE_OPTIONS,
    )


def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Session = Depends(get_db),
):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = verify_access_token(token)
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
        token_data = TokenData(username=username)
    except PyJWTError:
        raise credentials_exception

    # A specific token can be withdrawn before its exp passes.
    if token_revocation.is_revoked(db, payload["jti"]):
        raise credentials_exception
    user = get_user_by_username(db, username=token_data.username)
    if user is None:
        raise credentials_exception
    # Enforced on every authenticated request; bumping the version at reset
    # time only revokes sessions if it is checked here.
    if payload.get("ver", 0) != (user.token_version or 0):
        raise credentials_exception
    # Published for the rest of the request so a record written several
    # frames down names who caused it, without every write taking an actor
    # parameter it would otherwise have to be handed.
    actor_id_var.set(user.id)
    return user
