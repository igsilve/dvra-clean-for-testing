from datetime import timedelta

from apis.auth.schemas import Token
from apis.auth.utils import authenticate_user, create_access_token
from audit import audit
from db.session import get_db
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from rate_limiting import LOGIN_LIMIT, limiter
from sqlalchemy.orm import Session
from typing_extensions import Annotated

ACCESS_TOKEN_EXPIRE_MINUTES = 30

router = APIRouter()


@router.post("/token")
# Bounds credential stuffing. slowapi reads the client key off `request`.
@limiter.limit(LOGIN_LIMIT)
async def get_token(
    request: Request,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Session = Depends(get_db),
) -> Token:
    user = authenticate_user(db, form_data.username, form_data.password)
    if not user:
        audit("login_failed", username=form_data.username)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    audit("login_succeeded", username=user.username, role=user.role)
    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        # "ver" binds the token to the account's current credential generation;
        # a password reset bumps it and strands tokens issued before it.
        data={"sub": user.username, "ver": user.token_version},
        expires_delta=access_token_expires,
    )
    return Token(access_token=access_token, token_type="bearer")
