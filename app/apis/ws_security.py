"""Handshake guard for WebSocket endpoints.

The CORS middleware configured in `init_app` does not apply to WebSocket
upgrades, so an endpoint added without an explicit check would accept
cross-origin connections from any site. Every `@router.websocket` route must
obtain its user through `authenticated_ws` before exchanging any data.
"""

from apis.auth.utils.jwt_auth import verify_access_token
from apis.auth.utils.utils import get_user_by_username
from config import settings
from db.models import User
from fastapi import WebSocket, WebSocketException, status
from jwt import PyJWTError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

ALLOWED_WS_ORIGINS = set(settings.ALLOWED_ORIGINS)


async def authenticated_ws(websocket: WebSocket, db: Session) -> User:
    """Validate the Origin and authenticate the caller, then accept the socket.

    Raises WebSocketException(WS_1008_POLICY_VIOLATION) without accepting the
    connection when the origin is not allowlisted or the token is missing or
    invalid, so an unauthenticated peer never reaches an open socket.
    """
    if websocket.headers.get("origin") not in ALLOWED_WS_ORIGINS:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION)

    token = websocket.query_params.get("token")
    if not token:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION)

    try:
        payload = verify_access_token(token)
    except PyJWTError:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION)

    username = payload.get("sub")
    if not username:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION)

    # This coroutine has to stay async to await accept(), so the blocking
    # lookup is pushed off the event loop.
    user = await run_in_threadpool(get_user_by_username, db, username)
    if user is None:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION)

    await websocket.accept()
    return user
