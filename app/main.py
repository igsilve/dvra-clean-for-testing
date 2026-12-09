from config import settings
from db.base import Base
from db.session import engine, verify_runtime_db_account
from fastapi import FastAPI
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from docs_security import (
    escaped_title,
    inline_script_hashes,
    validated_root_path,
)
from init import load_initial_data
from init_app import init_app
from middlewares import set_docs_script_hashes
from password_policy import (
    MIN_SYSTEM_CREDENTIAL_LENGTH,
    PasswordPolicyError,
    validate_password_policy,
)
from static_assets import AllowlistedStaticFiles, static_directory


def setup_static_files_and_docs(app: FastAPI):
    """Setup static files and custom documentation endpoints with favicon"""
    app.mount(
        "/static",
        AllowlistedStaticFiles(
            directory=static_directory(),
            # No directory listings or index.html substitution, and a symlink
            # is not a way out of the asset tree.
            html=False,
            follow_symlink=False,
        ),
        name="static",
    )

    # These pages are the only HTML this application renders. The prefix is
    # validated rather than escaped because it is interpolated into a
    # JavaScript string, where HTML entities are not decoded; the title is
    # escaped because it lands in element text.
    root_path = validated_root_path(app.root_path)
    title = escaped_title(settings.TITLE)
    openapi_url = f"{root_path}/openapi.json"
    favicon_url = f"{root_path}/static/img/favicon-32x32.png"

    def _swagger():
        return get_swagger_ui_html(
            openapi_url=openapi_url,
            title=title,
            swagger_favicon_url=favicon_url,
        )

    def _redoc():
        return get_redoc_html(
            openapi_url=openapi_url,
            title=title,
            redoc_favicon_url=favicon_url,
        )

    # Hashing what is actually rendered, so the policy permits exactly these
    # scripts. Without this the inline bootstrap is blocked and the page is
    # an empty shell, which is how 'unsafe-inline' gets added later.
    set_docs_script_hashes(
        inline_script_hashes(_swagger().body.decode())
        + inline_script_hashes(_redoc().body.decode())
    )

    @app.get("/", include_in_schema=False)
    def root_docs():
        return _swagger()

    @app.get("/docs", include_in_schema=False)
    def overridden_swagger():
        return _swagger()

    @app.get("/redoc", include_in_schema=False)
    def overridden_redoc():
        return _redoc()


def validate_system_credentials():
    """Hold configured system-account credentials to the shared password policy.

    A credential that arrives from the environment or a secret store is not
    trusted by virtue of where it came from; a weak one would otherwise reach
    production silently.
    """
    if settings.DB_BACKEND == "memory":
        return

    try:
        validate_password_policy(
            settings.POSTGRES_PASSWORD, min_length=MIN_SYSTEM_CREDENTIAL_LENGTH
        )
    except PasswordPolicyError as exc:
        raise RuntimeError(
            f"POSTGRES_PASSWORD does not meet the password policy: {exc}"
        ) from exc


def start_application():
    validate_system_credentials()
    verify_runtime_db_account()
    app = init_app()
    # DDL only against the self-contained in-memory backend. Schema changes
    # for a real database are the migration account's job, not the runtime
    # account's.
    if settings.DB_BACKEND == "memory":
        Base.metadata.create_all(bind=engine)

    setup_static_files_and_docs(app)
    load_initial_data()
    return app


app = start_application()
