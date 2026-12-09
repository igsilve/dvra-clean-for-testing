from apis.router import api_router
from audit import RequestContextMiddleware, audit, configure_logging
from config import ENV, ENVIRONMENT, settings
from dependency_guard import assert_patched_dependencies
from fastapi import FastAPI, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from rate_limiting import limiter
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from starlette.middleware.httpsredirect import HTTPSRedirectMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware


def init_app():
    configure_logging()

    # Before anything is constructed or served, not after.
    assert_patched_dependencies()

    app = FastAPI(
        title=settings.TITLE,
        description=settings.DESCRIPTION,
        version=settings.VERSION,
        servers=settings.SERVERS,
        root_path=settings.ROOT_PATH,
        # Explicit rather than inherited from framework defaults.
        debug=False,
        docs_url=None,
        redoc_url=None,
        openapi_url=None if ENVIRONMENT is ENV.PRODUCTION else "/openapi.json",
    )

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        # Stop content-type sniffing on any stored content we serve back,
        # including menu-item images.
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if ENVIRONMENT is ENV.PRODUCTION:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=63072000; includeSubDomains",
            )
        return response

    app.add_middleware(RequestContextMiddleware)

    # Reject requests whose Host header is not one we serve, so a poisoned Host
    # cannot be reflected into generated links. Driven by ALLOWED_HOSTS.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.ALLOWED_HOSTS)

    if ENVIRONMENT is ENV.PRODUCTION:
        app.add_middleware(HTTPSRedirectMiddleware)

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=".*.(restaurant.com|deliveryservice.com)",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        """Report what was wrong without quoting back what was sent (T36).

        Pydantic's default body includes an `input` field holding the rejected
        value verbatim, so a request carrying markup gets that markup
        reflected in the response. The JSON content type and nosniff keep it
        from executing in a browser, but a client that renders `detail` into
        the page -- which is the obvious thing to do with a validation
        message -- turns it into cross-site scripting anyway, and the echo
        earns nothing: the caller already knows what it sent.

        `loc`, `msg` and `type` are kept, so a client can still point at the
        offending field. `ctx` goes with `input` because it carries
        value-derived detail, and `url` is a link to Pydantic's docs.
        """
        audit("request_validation_failed", path=request.url.path)
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "detail": [
                    {"loc": error.get("loc"), "msg": error.get("msg"), "type": error.get("type")}
                    for error in exc.errors()
                ]
            },
        )

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    app.include_router(api_router)

    return app
