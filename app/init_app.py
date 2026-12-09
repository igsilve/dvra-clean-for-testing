from apis.errors import ErrorResponse
from apis.json_response import EscapedJSONResponse
from apis.router import api_router
from audit import audit_log, configure_logging
from config import settings
from dependency_floors import assert_patched_dependencies
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from middlewares import (
    BodySizeLimitMiddleware,
    RequestAuditMiddleware,
    RequireSecureTransportMiddleware,
    SecurityHeadersMiddleware,
)
from rate_limiting import limiter
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware


def init_app():
    # Before anything else, so a failure during startup is recorded in the
    # same structured form as everything after it.
    configure_logging(settings.LOG_LEVEL)

    # Checked here rather than in CI alone: the versions that matter are the
    # ones this process imported, and a build can install something other
    # than what the lock file last resolved.
    assert_patched_dependencies()

    app = FastAPI(
        title=settings.TITLE,
        description=settings.DESCRIPTION,
        version=settings.VERSION,
        servers=settings.SERVERS,
        root_path=settings.ROOT_PATH,
        docs_url=None,
        redoc_url=None,
        # Markup characters are escaped at the point the body is written,
        # on every route, rather than per handler.
        default_response_class=EscapedJSONResponse,
    )
    # Protective headers on every response, regardless of route.
    app.add_middleware(SecurityHeadersMiddleware)

    # Inside the transport and host checks, so a request rejected by those is
    # not assigned an id or audited as handled, but outside everything that
    # raises an auditable event, so every one of them is correlated.
    app.add_middleware(RequestAuditMiddleware)

    # Cap request bodies for every route before a handler buffers them.
    app.add_middleware(BodySizeLimitMiddleware)

    # Exact-match allowlist. A regex or suffix check such as
    # ".*.(restaurant.com|deliveryservice.com)" is unanchored and treats "." as
    # any character, so "evil-restaurantXcom.attacker.test" would match. Methods
    # and headers are enumerated rather than wildcarded because credentials are
    # allowed on these origins.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        max_age=600,
    )

    # Error bodies go through a declared schema too, so a handler cannot widen
    # them with an internal message or a raw record.
    @app.exception_handler(HTTPException)
    def http_exception_handler(request: Request, exc: HTTPException):
        return EscapedJSONResponse(
            status_code=exc.status_code,
            content=ErrorResponse(detail=str(exc.detail)).model_dump(),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    def validation_exception_handler(request: Request, exc: RequestValidationError):
        """FastAPI's built-in handler builds its own response, so it does not
        pick up default_response_class - and its body echoes the rejected
        input verbatim, which is the one place request data is reflected."""
        return EscapedJSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": jsonable_encoder(exc.errors())},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        """Generic body, detail to the log.

        Not left to Starlette's default: that body is generic only while
        debug stays false, and it records nothing, so an unhandled error
        would otherwise leave no trace at all.
        """
        audit_log.exception(
            "unhandled_error",
            extra={"method": request.method, "path": request.url.path},
        )
        return EscapedJSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            # No exception type, message or stack: the type alone names the
            # library that failed and often the operation it was attempting.
            content=ErrorResponse(detail="Internal server error").model_dump(),
        )

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    # Applies the limiter's default per-identity limit to every route, so a new
    # endpoint is throttled even if it forgets its own @limiter.limit.
    app.add_middleware(SlowAPIMiddleware)

    # Registered last so it wraps everything else: a plaintext request is
    # refused before any other middleware reads its body or a handler sees
    # its credentials.
    app.add_middleware(RequireSecureTransportMiddleware)

    # Outermost of all: a Host header we do not serve is rejected with 400
    # before any other middleware or handler can read it back into a link,
    # a redirect or a password-reset URL.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.ALLOWED_HOSTS)

    app.include_router(api_router)

    return app
