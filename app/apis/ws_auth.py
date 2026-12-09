"""Handshake checks required of every WebSocket endpoint.

There is no WebSocket route in this application yet. This module exists so
that the first one cannot be written without the checks, because the two
mistakes it guards against are both silent:

- CORS middleware does not run on a WebSocket upgrade. A route that relies on
  the CORSMiddleware configured in init_app would accept connections from any
  website, and nothing in the handshake would look wrong.
- Calling accept() before authenticating leaves an open socket to an
  unidentified peer. Closing it afterwards still means the connection existed,
  and any message already queued has been received.

app/tests/security/test_security_regressions.py asserts that every WebSocket
route in the mounted application routes through authenticate_websocket, so a
route added without it fails the suite rather than shipping.
"""

from apis.auth.utils.jwt_auth import TokenInvalid, resolve_user_from_token
from audit import audit
from config import settings
from fastapi import WebSocket, WebSocketException, status
from sqlalchemy.orm import Session


async def authenticate_websocket(websocket: WebSocket, db: Session):
    """Validate the Origin and the token, then accept the connection.

    Returns the authenticated user. Every failure closes the handshake with a
    policy violation and no detail, so a caller cannot tell a rejected origin
    from a rejected token.
    """
    origin = websocket.headers.get("origin")
    # Compared against an exact allowlist, never a pattern. A substring or
    # suffix match on a host is how "evilrestaurant.com" passes a check meant
    # for "restaurant.com".
    if origin not in settings.WS_ALLOWED_ORIGINS:
        audit("websocket_origin_rejected", origin=origin, path=websocket.url.path)
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION)

    # Read from the Sec-WebSocket-Protocol header in preference to the query
    # string: query strings are recorded in proxy and server access logs, so a
    # token placed there outlives the connection in plain text.
    token = _token_from_subprotocol(websocket) or websocket.query_params.get("token")
    if not token:
        audit("websocket_unauthenticated", path=websocket.url.path)
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION)

    try:
        # The same verification HTTP requests use, so the pinned algorithm,
        # audience, issuer and token-version checks cannot drift apart here.
        user = resolve_user_from_token(token, db)
    except TokenInvalid:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION)

    # Only now, with the peer identified.
    await websocket.accept()
    audit("websocket_accepted", user_id=user.id, path=websocket.url.path)
    return user


def _token_from_subprotocol(websocket: WebSocket):
    """Extract a bearer token offered as a WebSocket subprotocol."""
    for offered in websocket.headers.get("sec-websocket-protocol", "").split(","):
        value = offered.strip()
        if value.startswith("bearer.") and len(value) > len("bearer."):
            return value[len("bearer.") :]
    return None
