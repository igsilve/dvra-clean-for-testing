from datetime import timedelta

from apis.auth.schemas import Token
from apis.auth.utils import authenticate_user, create_access_token
from audit import audit_event
from db.session import get_db
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from rate_limiting import limiter
from sqlalchemy.orm import Session
from typing_extensions import Annotated

# Short-lived by design; revocation covers the window before expiry.
ACCESS_TOKEN_EXPIRE_MINUTES = 15

router = APIRouter()


@router.post("/token", response_model=Token)
@limiter.limit("10/minute")
def get_token(
    request: Request,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Session = Depends(get_db),
) -> Token:
    user = authenticate_user(db, form_data.username, form_data.password)
    if not user:
        # The username is recorded because a burst against one account and a
        # burst across many are different attacks and the log has to tell
        # them apart. The password is not, not even its length.
        audit_event("authentication_failed", username=form_data.username)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        # "ver" pins the token to the current password generation.
        data={"sub": user.username, "ver": user.token_version or 0},
        expires_delta=access_token_expires,
    )
    audit_event("authentication_succeeded", user_id=user.id, role=str(user.role))
    return Token(access_token=access_token, token_type="bearer")
