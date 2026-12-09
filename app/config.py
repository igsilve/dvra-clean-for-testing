import os
from enum import Enum
from pathlib import Path
from typing import Optional

from sqlalchemy.engine import URL

# No .env is read. The file would sit in the working directory, which is the
# code tree, and every secret below already arrives through a read-only
# *_FILE mount outside it. Keeping both means a dropped .env silently
# overrides the mounted secret.


class ENV(Enum):
    DEVELOPMENT = "development"
    PRODUCTION = "production"
    TESTING = "testing"


ENVIRONMENT = ENV(os.getenv("ENV", ENV.PRODUCTION.value))


def debug_endpoints_enabled(flag, environment) -> bool:
    """Whether the debug router may be mounted.

    Two conditions, not one. Being outside production is not on its own a
    reason to expose process detail, and a deployment mislabelled as
    development must not become one by accident - so the flag has to be set
    deliberately and the environment must still not be production.

    A separate function so the decision can be exercised without reloading
    this module, which would leave every importer holding the old settings.
    """
    if environment is ENV.PRODUCTION:
        return False
    return (flag or "").strip().lower() == "true"


# Secret mounts live here and nowhere else. The environment names which file
# to read, so without a root the environment also chooses *any* file the
# process can open.
SECRETS_ROOT = Path(os.getenv("SECRETS_ROOT", "/run/secrets")).resolve()


def _secret_path(raw: str) -> Path:
    """Resolve a secret path, refusing anything outside the secrets root.

    Resolved before the check so that a traversal such as
    /run/secrets/../../etc/passwd is compared in its final form rather than
    the one that was written.
    """
    candidate = Path(raw).resolve()
    if candidate != SECRETS_ROOT and SECRETS_ROOT not in candidate.parents:
        raise RuntimeError(f"secret path {raw!r} is outside {SECRETS_ROOT}")
    return candidate


def _secret_from_env(name: str) -> str:
    """Read a secret, preferring a mounted file over an environment literal.

    `{NAME}_FILE` points at a path such as /run/secrets/postgres_password. A
    file keeps the value out of the container environment and the process
    list, where any `docker inspect` or `ps` can read it.
    """
    path = os.getenv(f"{name}_FILE")
    if path:
        with open(_secret_path(path), encoding="utf-8") as handle:
            return handle.read().strip()
    # No default parameter: a secret with a fallback value is a secret the
    # application will start without, and the fallback is in the source for
    # anyone to read. Absence has to be an error, which the callers enforce.
    return os.getenv(name, "")


def _require(name: str) -> str:
    """Return a required setting or refuse to start.

    A default would let a deployment that forgot this value start and look
    healthy while pointing at the wrong database or answering for the wrong
    host, which is harder to notice than a failure at boot.
    """
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"required configuration {name} is not set")
    return value


MIN_SIGNING_KEY_LENGTH = 32

# A credential a human or a provisioning tool supplies, rather than a key this
# application mints, so the floor is lower than a signing key's but still a
# floor: without one an unset value reads as "" and the database is reached
# with an empty password.
MIN_DB_PASSWORD_LENGTH = 16


def _require_secret(name: str, min_length: int) -> str:
    """Return a supplied secret of at least ``min_length``, or refuse to start."""
    value = _secret_from_env(name)
    if not value:
        raise RuntimeError(f"required secret {name} is not set")
    if len(value) < min_length:
        raise RuntimeError(
            f"{name} must be at least {min_length} characters"
        )
    return value


def _require_signing_key(name: str) -> str:
    """Return a high-entropy signing key or refuse to start.

    There is deliberately no generated fallback: a key the application invents
    at import time would be guessable, unshared between workers, and silently
    wrong. Mint one with:
        python -c "import secrets; print(secrets.token_urlsafe(64))"
    and supply it through the secret manager.
    """
    key = _secret_from_env(name)
    if len(key) < MIN_SIGNING_KEY_LENGTH:
        raise RuntimeError(
            f"{name} must be at least {MIN_SIGNING_KEY_LENGTH} bytes of "
            "high-entropy material"
        )
    return key


class Settings:
    # Records go to stdout for a collector to forward; see app/audit.py.
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")

    ENABLE_DEBUG_ENDPOINTS: bool = debug_endpoints_enabled(
        os.getenv("ENABLE_DEBUG_ENDPOINTS"), ENVIRONMENT
    )

    JWT_SECRET_KEY = _require_signing_key("JWT_SECRET_KEY")
    CHEF_USERNAME = os.getenv("CHEF_USERNAME", "chef")

    # Signature verification is not configurable. There is deliberately no
    # JWT_VERIFY_SIGNATURE switch: a deployment must not be able to turn
    # verification off.
    # Administrative surfaces answer only to these networks. Loopback by
    # default; a deployment behind a reverse proxy must name the operator
    # network explicitly rather than inherit a permissive default.
    # Fernet key protecting personal data at rest. Unset means the
    # application refuses to store that data rather than writing cleartext.
    FIELD_ENCRYPTION_KEY: str = _secret_from_env("FIELD_ENCRYPTION_KEY")

    # Only these peers may assert the original scheme via X-Forwarded-Proto.
    # Empty means no proxy is trusted and only a real TLS connection counts.
    TRUSTED_PROXIES: list[str] = [
        network.strip()
        for network in os.getenv("TRUSTED_PROXIES", "").split(",")
        if network.strip()
    ]
    ADMIN_TRUSTED_NETWORKS: list[str] = [
        network.strip()
        for network in os.getenv("ADMIN_TRUSTED_NETWORKS", "127.0.0.1/32,::1/128").split(",")
        if network.strip()
    ]
    # Second-level secret for account recovery. Unset means the recovery
    # path is disabled.
    ADMIN_BREAK_GLASS_TOKEN: str = _secret_from_env("ADMIN_BREAK_GLASS_TOKEN")

    JWT_ISSUER: str = os.getenv("JWT_ISSUER", "restaurant-api")
    JWT_AUDIENCE: str = os.getenv("JWT_AUDIENCE", "restaurant-api-clients")

    # Application-specific runtime account, not a generic admin login. Schema
    # changes run as a separate migration account with DDL rights that this
    # one does not have.
    # Required rather than defaulted: these name a specific database, and a
    # deployment that silently fell back to "restaurant" on "localhost" would
    # look healthy while talking to the wrong place. The in-memory backend has
    # no database to point at, so it keeps the placeholders.
    _DB_REQUIRED = os.getenv("DB_BACKEND", "postgres").lower() != "memory"

    POSTGRES_USER: str = (
        _require("POSTGRES_USER") if _DB_REQUIRED else "restaurant_app"
    )
    POSTGRES_PASSWORD = (
        _require_secret("POSTGRES_PASSWORD", MIN_DB_PASSWORD_LENGTH)
        if _DB_REQUIRED
        else ""
    )
    POSTGRES_SERVER: str = (
        _require("POSTGRES_SERVER") if _DB_REQUIRED else "localhost"
    )
    POSTGRES_PORT: str = os.getenv("POSTGRES_PORT", 5432)
    POSTGRES_DB: str = _require("POSTGRES_DB") if _DB_REQUIRED else "restaurant"

    # Explicit origin allowlist shared by the CORS middleware and the WebSocket
    # handshake guard. WebSocket upgrades bypass CORS middleware entirely, so the
    # same list has to be enforced by hand there.
    ALLOWED_ORIGINS: list[str] = [
        origin.strip()
        for origin in os.getenv(
            "ALLOWED_ORIGINS",
            "https://app.restaurant.com,https://partner.deliveryservice.com",
        ).split(",")
        if origin.strip()
    ]

    # Host headers this deployment answers to. Configuration-driven rather
    # than hard-coded per environment, and exact names rather than a wildcard:
    # an unexpected Host is how a generated link gets pointed at someone
    # else's domain.
    ALLOWED_HOSTS: list[str] = [
        host.strip()
        # The loopback names are here for the container healthcheck; a link
        # poisoned to point at localhost leads nowhere useful.
        for host in os.getenv(
            "ALLOWED_HOSTS", "api.restaurant.com,localhost,127.0.0.1"
        ).split(",")
        if host.strip()
    ]

    # Hosts the menu importer may fetch an image from. An allowlist rather
    # than a denylist of internal ranges: the fetch happens inside the trust
    # boundary, so the only safe default is "nowhere".
    ALLOWED_IMAGE_HOSTS: list[str] = [
        host.strip().lower()
        for host in os.getenv(
            "ALLOWED_IMAGE_HOSTS",
            "cdn.restaurant.example,images.restaurant.example",
        ).split(",")
        if host.strip()
    ]

    # Outbound delivery-service integration. Empty by default so an
    # unconfigured deployment fails closed instead of talking to an
    # unauthenticated peer.
    DELIVERY_SERVICE_URL: str = os.getenv("DELIVERY_SERVICE_URL", "")
    DELIVERY_CA_BUNDLE: str = os.getenv("DELIVERY_CA_BUNDLE", "")
    DELIVERY_CLIENT_CERT: str = os.getenv("DELIVERY_CLIENT_CERT", "")
    DELIVERY_CLIENT_KEY: str = os.getenv("DELIVERY_CLIENT_KEY", "")

    TITLE: str = "RESTaurant API"
    DESCRIPTION: str = (
        "RESTaurant API - a restaurant ordering and menu management service."
    )
    VERSION: str = "1.0.0"

    # Allow switching between Postgres (default) and in-memory SQLite.
    # This keeps Postgres as the default behavior while enabling
    # self-contained in-memory runs when DB_BACKEND=memory is set.
    DB_BACKEND: str = os.getenv("DB_BACKEND", "postgres")

    # Set here rather than left to libpq's default of "prefer", which silently
    # falls back to plaintext when the server declines TLS.
    POSTGRES_SSLMODE: str = os.getenv("POSTGRES_SSLMODE", "require")

    @property
    def DATABASE_URL(self) -> str:
        if self.DB_BACKEND == "memory":
            return "sqlite://"

        # URL.create escapes every component, so a password containing @, /,
        # ? or & cannot change which host is reached or append driver options
        # such as sslmode=disable. The single builder for the whole project:
        # migrations/env.py reads this property rather than assembling its
        # own, because two builders is how one ends up without the escaping.
        return URL.create(
            drivername="postgresql+psycopg2",
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_SERVER,
            port=int(self.POSTGRES_PORT),
            database=self.POSTGRES_DB,
            query={"sslmode": self.POSTGRES_SSLMODE},
        ).render_as_string(hide_password=False)

    @property
    def SERVER_URL(self) -> str:
        return "http://localhost:8091/"

    @property
    def SERVERS(self) -> list[dict]:
        return [{"url": self.SERVER_URL, "description": self.SERVER_DESCRIPTION}]

    @property
    def ROOT_PATH(self) -> str:
        return ""

    @property
    def SERVER_DESCRIPTION(self) -> str:
        return "Local API server"


settings = Settings()
