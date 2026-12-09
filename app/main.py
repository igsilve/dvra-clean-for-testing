import html
from pathlib import Path

from config import ENV, ENVIRONMENT, settings
from db.base import Base
from db.session import assert_runtime_least_privilege, engine
from fastapi import FastAPI
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.staticfiles import StaticFiles
from init import load_initial_data
from init_app import init_app

# Anchored to this module rather than the process working directory, so the
# directory being served cannot change with however the app was launched. This
# tree holds public assets only -- no source, config or secrets.
STATIC_DIR = (Path(__file__).resolve().parent / "static").resolve()


def setup_static_files_and_docs(app: FastAPI):
    """Mount the static tree, and the documentation pages outside production.

    These three routes are the only HTML this service emits; everything else
    is JSON. They are also the reason production used to serve documentation
    despite init_app passing docs_url=None and redoc_url=None -- declaring
    them here put them straight back, and only /openapi.json stayed gone, so
    production shipped three pages that rendered against a 404.
    """
    if not STATIC_DIR.is_dir():
        raise RuntimeError(f"static directory missing: {STATIC_DIR}")

    app.mount(
        "/static",
        StaticFiles(directory=STATIC_DIR, html=False, follow_symlink=False),
        name="static",
    )

    if ENVIRONMENT is ENV.PRODUCTION:
        return

    # Escaped for the context each value lands in. FastAPI escapes the JSON it
    # embeds in the page's <script>, but the title goes into element content
    # and both URLs go into attributes through plain f-string interpolation,
    # with no template engine and so no auto-escaping to fall back on. None of
    # these three values is attacker-controlled today -- the title is a
    # literal and root_path is empty -- but root_path is exactly what gets
    # wired to an environment variable the day this runs behind a proxy at a
    # sub-path, and quote=True is what stops a value containing a quote from
    # ending the attribute and starting an event handler.
    title = html.escape(settings.TITLE, quote=True)
    openapi_url = html.escape(f"{app.root_path}/openapi.json", quote=True)
    favicon_url = html.escape(
        f"{app.root_path}/static/img/favicon-32x32.png", quote=True
    )

    def swagger():
        return get_swagger_ui_html(
            openapi_url=openapi_url,
            title=title,
            swagger_favicon_url=favicon_url,
        )

    app.get("/", include_in_schema=False)(swagger)
    app.get("/docs", include_in_schema=False)(swagger)

    @app.get("/redoc", include_in_schema=False)
    def overridden_redoc():
        return get_redoc_html(
            openapi_url=openapi_url,
            title=title,
            redoc_favicon_url=favicon_url,
        )


def start_application():
    app = init_app()
    # The only schema creation in the application, and it is reachable only
    # with the throwaway in-memory backend. Against a real database the schema
    # comes from alembic, run as a separate account that has the DDL rights
    # this process deliberately lacks (T19).
    if settings.DB_BACKEND == "memory":
        Base.metadata.create_all(bind=engine)
    else:
        assert_runtime_least_privilege()

    setup_static_files_and_docs(app)
    load_initial_data()
    return app


app = start_application()
