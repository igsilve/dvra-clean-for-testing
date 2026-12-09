import logging
from typing import Generator

from config import ENV, ENVIRONMENT, settings
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

logger = logging.getLogger(__name__)


def _create_engine_and_session():
    sqlalchemy_database_url = settings.DATABASE_URL

    # When using in-memory SQLite, we need StaticPool to share the same
    # in-memory database across all threads, and check_same_thread=False
    # to allow FastAPI's thread pool to access it.
    if sqlalchemy_database_url == "sqlite://":
        engine = create_engine(
            sqlalchemy_database_url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    else:
        engine = create_engine(sqlalchemy_database_url)

    session_local = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return engine, session_local


engine, SessionLocal = _create_engine_and_session()


class ExcessiveDatabasePrivilege(RuntimeError):
    """The runtime account holds rights the application must not have."""


def assert_runtime_least_privilege(bind=None) -> list[str]:
    """Check the account this process actually connected as (T19).

    Parameterised queries do not help if the account behind them can read any
    table or rewrite the schema, so the privileges are verified rather than
    assumed. Returns the list of findings; production refuses to start on any,
    and elsewhere they are logged so a developer sees the drift without being
    blocked.

    Skipped for the in-memory SQLite backend, which has no role system to
    check and never holds real data.
    """
    if settings.DB_BACKEND == "memory":
        return []

    findings = []
    with (bind or engine).connect() as conn:
        effective = conn.execute(text("SELECT current_user")).scalar()
        if effective != settings.POSTGRES_USER:
            findings.append(
                f"connected as {effective!r}, expected {settings.POSTGRES_USER!r}"
            )
        if conn.execute(
            text("SELECT usesuper FROM pg_user WHERE usename = current_user")
        ).scalar():
            findings.append(f"{effective!r} is a superuser")
        # CREATE on the schema is what makes DDL possible, so denying it is
        # what keeps migrations the only path to a schema change.
        if conn.execute(
            text("SELECT has_schema_privilege(current_user, 'public', 'CREATE')")
        ).scalar():
            findings.append(f"{effective!r} may create objects in schema public")

    if findings:
        message = "database account is over-privileged: " + "; ".join(findings)
        if ENVIRONMENT is ENV.PRODUCTION:
            raise ExcessiveDatabasePrivilege(message)
        logger.warning("%s", message)
    return findings


def get_db() -> Generator:
    try:
        db = SessionLocal()
        yield db
    finally:
        db.close()
