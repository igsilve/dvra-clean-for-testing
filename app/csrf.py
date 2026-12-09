"""Double-submit CSRF tokens for state-changing requests.

The API authenticates with `Authorization: Bearer`, which a browser does not
attach to a cross-site request, so those calls are not forgeable. A request that
presents the session cookie, however, carries an ambient credential and must
also prove it knows the token.

The token is required in the `X-CSRF-Token` header as well as the cookie: an
attacker can make a browser send the cookie with a simple cross-site form, but
cannot set a custom header. The token is never accepted from the query string,
where it would leak through logs, history and Referer.
"""

import hmac

from fastapi import HTTPException, Request, Response, status
from secure_random import new_token

SESSION_MAX_AGE_SECONDS = 900

CSRF_COOKIE_NAME = "csrf_token"
CSRF_HEADER_NAME = "X-CSRF-Token"
SESSION_COOKIE_NAME = "session_id"
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def issue_csrf_token() -> str:
    """Return a fresh, unpredictable CSRF token."""
    return new_token()


def set_session_cookie(response: Response, session_id: str) -> None:
    """Set the session cookie with the only attributes it may ever have.

    Authentication currently uses bearer tokens in the Authorization header and
    nothing calls this. It exists so that if cookie auth is introduced it cannot
    be introduced without HttpOnly, Secure and SameSite.
    """
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_id,
        httponly=True,  # not readable from JavaScript
        secure=True,  # never sent over plaintext HTTP
        samesite="strict",  # not attached to cross-site requests
        path="/",
        max_age=SESSION_MAX_AGE_SECONDS,
    )


def set_csrf_cookie(response: Response, token: str) -> None:
    """Set the CSRF cookie that pairs with the X-CSRF-Token header.

    Deliberately not HttpOnly: the double-submit pattern requires the client to
    read this value and echo it back in a header the attacker cannot set.
    """
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=token,
        httponly=False,
        secure=True,
        samesite="strict",
        path="/",
        max_age=SESSION_MAX_AGE_SECONDS,
    )


def require_csrf(request: Request) -> None:
    """Reject an unsafe cookie-authenticated request without a matching token.

    Registered as a router-level dependency so every state-changing route is
    covered rather than a hand-picked subset.
    """
    if request.method not in UNSAFE_METHODS:
        return

    # No ambient credential means nothing to forge.
    if SESSION_COOKIE_NAME not in request.cookies:
        return

    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
    header_token = request.headers.get(CSRF_HEADER_NAME)

    if not cookie_token or not header_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing CSRF token",
        )

    if not hmac.compare_digest(cookie_token, header_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid CSRF token",
        )
