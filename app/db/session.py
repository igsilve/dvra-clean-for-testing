from typing import Generator

from config import settings
from db import audit_trail
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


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
            echo=False,
        )
    else:
        engine = create_engine(
            sqlalchemy_database_url,
            # Detect a connection the database closed underneath us rather
            # than failing the first query that uses it.
            pool_pre_ping=True,
            # Never True outside a developer's own machine: echo writes bound
            # parameter values, which on this schema means personal data and
            # password hashes, into the application log.
            echo=False,
        )

    session_local = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    # Every ORM mutation is audited from the flush, so a write added later is
    # covered without anyone remembering to instrument it.
    audit_trail.register()
    audit_trail.register_engine()

    return engine, session_local


engine, SessionLocal = _create_engine_and_session()


def verify_runtime_db_account() -> None:
    """Fail fast if the runtime connection is not the low-privilege app account.

    Safe queries do not compensate for an over-privileged login: anyone who
    reaches a query inherits whatever that account can do. Checking the
    effective user at startup catches a deployment wired to the migration or
    an administrative account.
    """
    if settings.DB_BACKEND == "memory":
        return

    with engine.connect() as connection:
        effective_user, is_superuser = connection.execute(
            text("SELECT current_user, usesuper FROM pg_user WHERE usename = current_user")
        ).one()

    if effective_user != settings.POSTGRES_USER:
        raise RuntimeError(
            f"database connection is using {effective_user!r}, expected the "
            f"application account {settings.POSTGRES_USER!r}"
        )
    if is_superuser:
        raise RuntimeError(
            f"application account {effective_user!r} has superuser rights; "
            "the runtime account must be least-privilege"
        )


def get_db() -> Generator:
    try:
        db = SessionLocal()
        yield db
    finally:
        db.close()
