import os

# The application refuses to start without a high-entropy signing key, so the
# suite supplies a throwaway one before anything imports config.
os.environ.setdefault(
    "JWT_SECRET_KEY", "test-only-signing-key-with-enough-entropy-for-tests"
)

# Personal data columns refuse to store cleartext, so the suite supplies a
# throwaway field-encryption key too.
from cryptography.fernet import Fernet  # noqa: E402

os.environ.setdefault("FIELD_ENCRYPTION_KEY", Fernet.generate_key().decode())

# The suite runs against an in-memory SQLite database, so it declares that
# rather than inheriting the Postgres settings a real deployment must supply.
os.environ.setdefault("DB_BACKEND", "memory")

# An unexpected Host is rejected, and the test client calls itself "testserver".
# The deployed allowlist is unchanged; this names the test host alongside it.
os.environ.setdefault(
    "ALLOWED_HOSTS", "testserver,api.restaurant.com,localhost,127.0.0.1"
)

import sys
from typing import Any, Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# this is to include app dir in sys.path so that we can import from db,main.py

from init_app import init_app
import auth_throttle
from rate_limiting import limiter

# disable tests caching
sys.dont_write_bytecode = True

from apis.auth.utils import get_current_user, get_password_hash
from apis.router import api_router
from db.base import Base

# from main import app
from db.models import User, UserRole
from db.session import get_db

SQLALCHEMY_DATABASE_URL = "sqlite://"


engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    try:
        db = TestingSessionLocal()
        yield db
    finally:
        db.close()


# The application refuses plaintext requests in production, and the suite runs
# against the production configuration rather than relaxing it.
SECURE_BASE_URL = "https://testserver"

# Tests that post raw bytes with `content=` declare no content type of their
# own, and the framework no longer guesses JSON for an undeclared body - it
# treats it as text, so the handler sees a string where a model is expected.
# Requiring the declaration is the stricter behaviour and the safer one: a
# body accepted without it can be sent cross-origin as a simple request.
JSON_CONTENT_TYPE = {"Content-Type": "application/json"}
# /token takes an OAuth2 password grant, which is a form post, and a
# client-level JSON default would otherwise mislabel it.
FORM_CONTENT_TYPE = {"Content-Type": "application/x-www-form-urlencoded"}


@pytest.fixture(scope="function", autouse=True)
def reset_rate_limiter():
    """Rate-limit counters are process-global, so clear them between tests."""
    limiter.reset()
    auth_throttle.reset_all()
    yield
    limiter.reset()
    auth_throttle.reset_all()


@pytest.fixture(scope="function")
def app():
    app = init_app()
    return app


@pytest.fixture(scope="function")
def test_db():
    db = TestingSessionLocal()
    Base.metadata.create_all(bind=engine)
    yield db
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="function")
def anon_client(app, test_db: TestingSessionLocal) -> Generator[TestClient, Any, None]:
    """
    Create a new FastAPI TestClient that uses the `db_session` fixture to override
    the `get_db` dependency that is injected into routes.
    """
    app.dependency_overrides[get_db] = lambda: test_db

    with TestClient(app, base_url=SECURE_BASE_URL, headers=JSON_CONTENT_TYPE) as client:
        yield client


@pytest.fixture(scope="function")
def customer_client(
    app, test_db: TestingSessionLocal
) -> Generator[TestClient, Any, None]:
    """
    Create a new FastAPI TestClient that uses the `db_session` fixture to override
    the `get_db` dependency that is injected into routes.
    """
    user = User(
        id=3,
        username="customer",
        password=get_password_hash("correct-horse-battery"),
        first_name="Customer",
        last_name="",
        phone_number="1234",
        role=UserRole.CUSTOMER,
    )
    test_db.add(user)
    test_db.commit()

    app.dependency_overrides[get_db] = lambda: test_db
    app.dependency_overrides[get_current_user] = lambda: user

    with TestClient(app, base_url=SECURE_BASE_URL, headers=JSON_CONTENT_TYPE) as client:
        yield client


@pytest.fixture(scope="function")
def employee_client(
    app, test_db: TestingSessionLocal
) -> Generator[TestClient, Any, None]:
    """
    Create a new FastAPI TestClient that uses the `db_session` fixture to override
    the `get_db` dependency that is injected into routes.
    """
    user = User(
        id=2,
        username="employee",
        password=get_password_hash("correct-horse-battery"),
        first_name="Employee",
        last_name="",
        phone_number="12345",
        role=UserRole.EMPLOYEE,
    )
    test_db.add(user)
    test_db.commit()

    app.dependency_overrides[get_db] = lambda: test_db
    app.dependency_overrides[get_current_user] = lambda: user

    with TestClient(app, base_url=SECURE_BASE_URL, headers=JSON_CONTENT_TYPE) as client:
        yield client


@pytest.fixture(scope="function")
def chef_client(app, test_db: TestingSessionLocal) -> Generator[TestClient, Any, None]:
    """
    Create a new FastAPI TestClient that uses the `db_session` fixture to override
    the `get_db` dependency that is injected into routes.
    """
    user = User(
        id=1,
        username="chef",
        password=get_password_hash("correct-horse-battery"),
        first_name="Chef",
        last_name="",
        phone_number="123456",
        role=UserRole.CHEF,
    )
    test_db.add(user)
    test_db.commit()

    app.dependency_overrides[get_db] = lambda: test_db
    app.dependency_overrides[get_current_user] = lambda: user

    with TestClient(app, base_url=SECURE_BASE_URL, headers=JSON_CONTENT_TYPE) as client:
        yield client
