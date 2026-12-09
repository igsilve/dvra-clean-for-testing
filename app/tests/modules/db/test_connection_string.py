"""The DSN must be assembled from escaped components, never interpolated.

A database password is chosen for entropy, not for being URL-safe, so one
containing @ or ? is ordinary. Interpolated into a DSN, @ ends the userinfo
section and repoints the host, and ? starts the query string and appends
driver options such as sslmode=disable.
"""

import ast
import pathlib

import pytest
from config import settings
from sqlalchemy.engine import make_url

APP_DIR = pathlib.Path(__file__).resolve().parents[3]

HOSTILE_PASSWORDS = [
    "p@ssw0rd-with-at",
    "slash/separated",
    "query?sslmode=disable",
    "amp&sslmode=disable&other=1",
    "hash#fragment",
    "colon:inside",
    "space inside",
    "percent%41encoded",
    "p@ss/word?sslmode=disable&x=1",
]


def _settings_with(monkeypatch, **overrides):
    """Point the live settings object at a Postgres backend.

    Attributes are patched on the instance rather than reloading the module:
    other modules bind `settings` at import time, so a reload would leave
    them holding the previous object.
    """
    monkeypatch.setattr(settings, "DB_BACKEND", "postgres")
    monkeypatch.setattr(settings, "POSTGRES_SERVER", "db")
    monkeypatch.setattr(settings, "POSTGRES_PORT", "5432")
    monkeypatch.setattr(settings, "POSTGRES_DB", "restaurant")
    monkeypatch.setattr(settings, "POSTGRES_USER", "restaurant_app")
    for key, value in overrides.items():
        monkeypatch.setattr(settings, key, value)

    return settings


@pytest.mark.parametrize("password", HOSTILE_PASSWORDS)
def test_a_hostile_password_cannot_redirect_the_connection(monkeypatch, password):
    _settings_with(monkeypatch, POSTGRES_PASSWORD=password)

    url = make_url(settings.DATABASE_URL)

    # The round trip is the real assertion: whatever the password contains,
    # it comes back out as the password and nothing else moves.
    assert url.password == password
    assert url.host == "db"
    assert url.port == 5432
    assert url.database == "restaurant"
    assert url.username == "restaurant_app"


@pytest.mark.parametrize("password", HOSTILE_PASSWORDS)
def test_a_hostile_password_cannot_append_connection_options(monkeypatch, password):
    _settings_with(monkeypatch, POSTGRES_PASSWORD=password)

    url = make_url(settings.DATABASE_URL)

    assert dict(url.query) == {"sslmode": "require"}


def test_sslmode_is_set_explicitly(monkeypatch):
    _settings_with(monkeypatch, POSTGRES_PASSWORD="ordinary")

    assert "sslmode=require" in settings.DATABASE_URL


def test_sslmode_default_is_not_libpq_prefer(monkeypatch):
    """"prefer" silently falls back to plaintext when the server declines."""
    _settings_with(monkeypatch, POSTGRES_PASSWORD="ordinary")

    assert settings.POSTGRES_SSLMODE not in ("prefer", "allow", "disable")


def test_the_memory_backend_is_unaffected(monkeypatch):
    _settings_with(monkeypatch, POSTGRES_PASSWORD="ordinary")
    monkeypatch.setattr(settings, "DB_BACKEND", "memory")

    assert settings.DATABASE_URL == "sqlite://"


def test_config_does_not_interpolate_a_dsn():
    """The criterion verbatim, parsed rather than grepped."""
    tree = ast.parse((APP_DIR / "config.py").read_text())

    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            rendered = ast.unparse(node)
            assert "postgresql" not in rendered
            assert "://" not in rendered


def test_the_migration_path_uses_the_same_builder():
    """Two DSN builders is how one ends up without the escaping."""
    source = (APP_DIR / "migrations" / "env.py").read_text()
    tree = ast.parse(source)

    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            assert "postgresql" not in ast.unparse(node)

    assert "settings.DATABASE_URL" in source
