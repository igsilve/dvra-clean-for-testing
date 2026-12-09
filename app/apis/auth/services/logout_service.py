import token_revocation
from apis.auth.utils import get_current_user
from apis.auth.utils.jwt_auth import oauth2_scheme, verify_access_token
from audit import audit_event
from csrf import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from db.models import User
from db.session import get_db
from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()


class LogoutResponse(BaseModel):
    detail: str


@router.post("/logout", response_model=LogoutResponse, status_code=status.HTTP_200_OK)
def logout(
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Session = Depends(get_db),
):
    """Invalidate the presented token rather than only forgetting it client-side.

    Without this the revocation list is unreachable and a stolen token stays
    usable for the rest of its lifetime after the user has logged out.
    """
    claims = verify_access_token(token)
    token_revocation.revoke(db, claims["jti"], claims["exp"], user_id=current_user.id)

    # Tell the client to drop anything it cached while authenticated; revoking
    # the token server-side does nothing about a response already in the
    # browser's cache or a copy of the profile in local storage.
    response.headers["Clear-Site-Data"] = '"cache", "cookies", "storage"'
    response.headers["Cache-Control"] = "no-store"

    # Attributes must match the ones the cookies were written with in csrf.py,
    # or the browser treats these as different cookies and leaves the originals
    # in place.
    response.delete_cookie(SESSION_COOKIE_NAME, path="/", secure=True, samesite="strict")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/", secure=True, samesite="strict")

    audit_event("logout", user_id=current_user.id)
    return LogoutResponse(detail="Logged out.")
