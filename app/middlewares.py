"""Application-wide security middleware."""

import ipaddress
import re

from apis.json_response import EscapedJSONResponse
from audit import actor_id_var, audit_event, request_id_var
from config import ENV, ENVIRONMENT, settings
from docs_security import docs_csp
from fastapi import Request, status
from secure_random import new_uuid4
from starlette.middleware.base import BaseHTTPMiddleware

MAX_BODY_BYTES = 1 * 1024 * 1024  # 1 MiB is ample for this API's JSON payloads

TOO_LARGE = EscapedJSONResponse(
    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
    content={"detail": "Request body too large"},
)
BAD_LENGTH = EscapedJSONResponse(
    status_code=status.HTTP_400_BAD_REQUEST,
    content={"detail": "Invalid Content-Length"},
)


def _header(scope, name: bytes):
    for key, value in scope.get("headers", []):
        if key == name:
            return value.decode("latin-1")
    return None


async def _refuse(scope, receive, send, response):
    await response(scope, receive, send)

# A supplied request id is echoed into every record for the request, so it is
# accepted only in a shape that cannot carry a newline or a quote.
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


# The documentation UI is HTML that pulls its script and stylesheet from a CDN,
# so a blanket "default-src 'none'" would stop those pages rendering. Framing is
# still denied on them.
DOCS_PATHS = frozenset({"/", "/docs", "/redoc"})
API_CSP = "default-src 'none'; frame-ancestors 'none'"

# Replaced at startup by set_docs_script_hashes() with a policy naming the
# hash of the inline bootstrap each page actually renders. Until then the
# policy permits no inline script at all, so a misconfigured startup fails
# closed rather than serving the pages unprotected.
_DOCS_CSP = docs_csp()


def set_docs_script_hashes(hashes) -> None:
    """Record the hashes of the inline scripts the docs pages render.

    The middleware stays the single place that sets the header - a route
    cannot omit or weaken it - but the value it sets is derived from the
    real output rather than guessed.
    """
    global _DOCS_CSP
    _DOCS_CSP = docs_csp(hashes)


def docs_content_security_policy() -> str:
    return _DOCS_CSP


class RequireSecureTransportMiddleware(BaseHTTPMiddleware):
    """Refuse plaintext requests outright instead of redirecting them.

    Enforcement is whole-site rather than only on the authentication routes:
    allowing plaintext anywhere puts every non-Secure cookie and any bearer
    token on the wire for an eavesdropper, and a redirect still carries the
    original request in cleartext before it is answered.
    """

    async def dispatch(self, request: Request, call_next):
        if ENVIRONMENT is ENV.PRODUCTION and not _is_secure(request):
            return EscapedJSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"detail": "HTTPS is required"},
            )
        return await call_next(request)


def _is_secure(request: Request) -> bool:
    """Whether the request reached us over TLS.

    A forwarded-proto header is only evidence when the peer that set it is a
    proxy we trust; from anyone else it is attacker-controlled input that
    would otherwise let a plaintext request claim to be encrypted.
    """
    if request.url.scheme == "https":
        return True

    if _from_trusted_proxy(request):
        forwarded = request.headers.get("x-forwarded-proto", "")
        # A proxy chain sets a comma-separated list; the first entry is the
        # scheme the original client used.
        return forwarded.split(",")[0].strip().lower() == "https"

    return _is_loopback(request)


def _is_loopback(request: Request) -> bool:
    """Whether the peer is on the loopback interface.

    Traffic that never leaves the host cannot be read off the wire, which is
    what the HTTPS requirement exists to prevent; the container healthcheck
    reaches the app this way. Withheld when a forwarding header is present, so
    a plaintext reverse proxy sharing the loopback interface still has to be
    declared a trusted proxy rather than inheriting this.
    """
    if request.headers.get("x-forwarded-proto") or request.headers.get(
        "x-forwarded-for"
    ):
        return False
    if request.client is None:
        return False
    try:
        return ipaddress.ip_address(request.client.host).is_loopback
    except ValueError:
        return False


def _from_trusted_proxy(request: Request) -> bool:
    if request.client is None:
        return False
    try:
        peer = ipaddress.ip_address(request.client.host)
    except ValueError:
        return False

    return any(
        peer in ipaddress.ip_network(network, strict=False)
        for network in settings.TRUSTED_PROXIES
    )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Set protective response headers and strip stack banners.

    Applied as middleware so an individual route cannot omit them.
    """

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        # frame-ancestors is the modern control; X-Frame-Options covers old clients.
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            docs_content_security_policy()
            if request.url.path in DOCS_PATHS
            else API_CSP
        )
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cache-Control"] = "no-store"
        if ENVIRONMENT is ENV.PRODUCTION:
            response.headers["Strict-Transport-Security"] = (
                "max-age=63072000; includeSubDomains"
            )
        # Never advertise the language or framework version. Starlette's
        # MutableHeaders has no pop(), so delete only what is present.
        for banner in ("x-powered-by", "server"):
            if banner in response.headers:
                del response.headers[banner]
        return response


class BodySizeLimitMiddleware:
    """Reject oversized request bodies before a handler buffers them.

    Content-Length is checked first so an oversized request is refused without
    reading it. A chunked request can omit or understate Content-Length, so the
    streamed body is also counted and the request is cut off once it passes the
    ceiling rather than trusting the declared length.

    Written as plain ASGI rather than on BaseHTTPMiddleware because this is the
    one middleware that has to read the body. BaseHTTPMiddleware builds its own
    receive channel for the downstream app, so assigning request._receive there
    is silently discarded and every request body arrives empty - which presents
    as "Field required" on every POST, not as a middleware fault.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        declared = _header(scope, b"content-length")
        if declared is not None:
            try:
                if int(declared) > MAX_BODY_BYTES:
                    return await _refuse(scope, receive, send, TOO_LARGE)
            except ValueError:
                return await _refuse(scope, receive, send, BAD_LENGTH)

        chunks = []
        received = 0
        more_body = True
        while more_body:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            received += len(chunk)
            if received > MAX_BODY_BYTES:
                return await _refuse(scope, receive, send, TOO_LARGE)
            chunks.append(chunk)
            more_body = message.get("more_body", False)

        body = b"".join(chunks)
        delivered = False

        async def replay():
            # The body is handed over once; a second read sees the
            # disconnect it would see from a real stream.
            nonlocal delivered
            if delivered:
                return {"type": "http.disconnect"}
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, replay, send)


class RequestAuditMiddleware(BaseHTTPMiddleware):
    """Assign a request id, publish it for the whole call, and record the outcome.

    The id is generated here rather than trusted from the header when the
    header's value is not a plain token: a client-supplied id is written into
    every record for the request, so an unconstrained one is log injection.
    """

    async def dispatch(self, request: Request, call_next):
        supplied = request.headers.get("x-request-id", "")
        request_id = supplied if _REQUEST_ID_PATTERN.match(supplied) else new_uuid4()
        token = request_id_var.set(request_id)
        # Cleared per request as well as set: a worker thread reused between
        # requests would otherwise attribute an anonymous call to whoever
        # last authenticated on it.
        actor_token = actor_id_var.set(None)

        try:
            response = await call_next(request)
            audit_event(
                "request_completed",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
            )
        except Exception:
            audit_event(
                "request_failed",
                method=request.method,
                path=request.url.path,
            )
            raise
        finally:
            # Reset after the outcome is recorded, not before: resetting
            # first leaves the one record that names the request without the
            # id that identifies it.
            request_id_var.reset(token)
            actor_id_var.reset(actor_token)

        # Returned so a caller reporting a problem can quote the id that
        # identifies their request in the logs.
        response.headers["X-Request-ID"] = request_id
        return response
