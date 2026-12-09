from pathlib import Path

from config import settings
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
    """Setup static files and custom documentation endpoints with favicon"""
    if not STATIC_DIR.is_dir():
        raise RuntimeError(f"static directory missing: {STATIC_DIR}")

    app.mount(
        "/static",
        StaticFiles(directory=STATIC_DIR, html=False, follow_symlink=False),
        name="static",
    )

    @app.get("/", include_in_schema=False)
    def root_docs():
        return get_swagger_ui_html(
            openapi_url=f"{app.root_path}/openapi.json",
            title=settings.TITLE,
            swagger_favicon_url=f"{app.root_path}/static/img/favicon-32x32.png",
        )

    @app.get("/docs", include_in_schema=False)
    def overridden_swagger():
        return get_swagger_ui_html(
            openapi_url=f"{app.root_path}/openapi.json",
            title=settings.TITLE,
            swagger_favicon_url=f"{app.root_path}/static/img/favicon-32x32.png",
        )

    @app.get("/redoc", include_in_schema=False)
    def overridden_redoc():
        return get_redoc_html(
            openapi_url=f"{app.root_path}/openapi.json",
            title=settings.TITLE,
            redoc_favicon_url=f"{app.root_path}/static/img/favicon-32x32.png",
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
