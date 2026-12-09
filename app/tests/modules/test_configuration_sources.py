import jwt
import os
import pathlib
import subprocess
import sys

import pytest

APP_DIR = pathlib.Path(__file__).resolve().parents[2]

REQUIRED_DB_SETTINGS = ["POSTGRES_USER", "POSTGRES_SERVER", "POSTGRES_DB"]


def _import_config(env):
    """Import config in a clean interpreter with a controlled environment."""
    return subprocess.run(
        [sys.executable, "-c", "import config"],
        cwd=APP_DIR,
        env=env,
        capture_output=True,
        text=True,
    )


def _base_env(**overrides):
    env = {
        "PATH": os.environ["PATH"],
        "JWT_SECRET_KEY": "test-only-signing-key-with-enough-entropy-for-tests",
        "POSTGRES_USER": "restaurant_app",
        "POSTGRES_PASSWORD": "test-only-database-password",
        "POSTGRES_SERVER": "db",
        "POSTGRES_DB": "restaurant",
    }
    env.update(overrides)
    return env


def test_config_imports_when_required_settings_are_present():
    assert _import_config(_base_env()).returncode == 0


@pytest.mark.parametrize("missing", REQUIRED_DB_SETTINGS)
def test_startup_fails_when_required_configuration_is_absent(missing):
    """A default here would let a misconfigured deployment look healthy."""
    env = _base_env()
    del env[missing]

    result = _import_config(env)

    assert result.returncode != 0
    assert f"required configuration {missing} is not set" in result.stderr


def test_blank_configuration_is_treated_as_absent():
    result = _import_config(_base_env(POSTGRES_DB="   "))

    assert result.returncode != 0
    assert "POSTGRES_DB" in result.stderr


def test_in_memory_backend_needs_no_database_settings():
    """There is no database to point at, so the placeholders are fine."""
    env = {
        "PATH": os.environ["PATH"],
        "JWT_SECRET_KEY": "test-only-signing-key-with-enough-entropy-for-tests",
        "DB_BACKEND": "memory",
    }

    assert _import_config(env).returncode == 0


def test_no_configuration_file_is_loaded_from_a_relative_path():
    source = (APP_DIR / "config.py").read_text()
    statements = "\n".join(
        line
        for line in source.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )

    assert "load_dotenv" not in statements
    assert 'Path(".")' not in statements


def test_working_directory_does_not_change_which_configuration_loads(tmp_path):
    """Imported from an unrelated directory, the result is identical."""
    from_app = subprocess.run(
        [sys.executable, "-c", "import config; print(config.settings.POSTGRES_DB)"],
        cwd=APP_DIR,
        env=_base_env(),
        capture_output=True,
        text=True,
    )
    (tmp_path / ".env").write_text("POSTGRES_DB=attacker_supplied\n")
    from_elsewhere = subprocess.run(
        [
            sys.executable,
            "-c",
            f"import sys; sys.path.insert(0, {str(APP_DIR)!r}); "
            "import config; print(config.settings.POSTGRES_DB)",
        ],
        cwd=tmp_path,
        env=_base_env(),
        capture_output=True,
        text=True,
    )

    assert from_app.stdout.strip() == "restaurant"
    assert from_elsewhere.stdout.strip() == "restaurant"


def test_startup_fails_without_a_database_password():
    """Without a floor an unset value reads as "" and the database is reached
    with an empty password."""
    env = _base_env()
    del env["POSTGRES_PASSWORD"]

    result = _import_config(env)

    assert result.returncode != 0
    assert "POSTGRES_PASSWORD" in result.stderr


def test_startup_fails_on_a_short_database_password():
    result = _import_config(_base_env(POSTGRES_PASSWORD="short"))

    assert result.returncode != 0
    assert "at least 16 characters" in result.stderr


def test_a_mounted_database_password_file_is_preferred(tmp_path):
    """The file form keeps the value out of the environment, where any
    docker inspect can read it."""
    secret = tmp_path / "postgres_password"
    secret.write_text("file-supplied-database-password\n")

    env = _base_env(
        POSTGRES_PASSWORD_FILE=str(secret),
        SECRETS_ROOT=str(tmp_path),
    )
    del env["POSTGRES_PASSWORD"]

    assert _import_config(env).returncode == 0


def test_the_signing_key_is_not_copied_at_import():
    """A module-level copy is taken once, so rotation means editing or
    restarting, and two copies can disagree."""
    source = (
        pathlib.Path(__file__).resolve().parents[2]
        / "apis"
        / "auth"
        / "utils"
        / "utils.py"
    ).read_text()

    assert "SECRET_KEY = settings.JWT_SECRET_KEY" not in source
    assert "settings.JWT_SECRET_KEY" in source


def test_rotating_the_signing_key_needs_no_source_change(monkeypatch):
    from apis.auth.utils.utils import create_access_token
    from config import settings

    rotated = "a-rotated-signing-key-with-enough-entropy-to-pass"
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", rotated)

    token = create_access_token(data={"sub": "someone", "ver": 0})

    # Verifies under the new key, which only holds if the key was read at use
    # time rather than captured when the module loaded.
    decoded = jwt.decode(
        token,
        rotated,
        algorithms=["HS256"],
        audience=settings.JWT_AUDIENCE,
        issuer=settings.JWT_ISSUER,
    )
    assert decoded["sub"] == "someone"
