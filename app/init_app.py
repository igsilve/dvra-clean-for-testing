from apis.router import api_router
from audit import RequestContextMiddleware, configure_logging
from config import ENV, ENVIRONMENT, settings
from dependency_guard import assert_patched_dependencies
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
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
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    app.include_router(api_router)

    return app
