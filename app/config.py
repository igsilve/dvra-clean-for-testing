import logging
import os
import secrets
from enum import Enum
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import URL


class ENV(Enum):
    DEVELOPMENT = "development"
    PRODUCTION = "production"
    TESTING = "testing"


# Resolved from the real process environment before any file is read. If ENV
# itself could come from .env, a file dropped in the source tree could decide
# which environment the service believes it is running in.
ENVIRONMENT = ENV(os.getenv("ENV", ENV.PRODUCTION.value))

_ENV_FILE = Path(".") / ".env"

if ENVIRONMENT is ENV.PRODUCTION:
    # Production secrets arrive as environment variables or as read-only
    # mounted files referenced by <NAME>_FILE (see _resolve_secret). A .env
    # beside the code would put them inside the deployed tree, so it is not
    # read here even if present.
    if _ENV_FILE.exists():
        logging.getLogger(__name__).warning(
            "ignoring %s: production secrets must come from the environment "
            "or a mounted <NAME>_FILE, not from the source tree",
            _ENV_FILE,
        )
else:
    load_dotenv(dotenv_path=_ENV_FILE)

MIN_SECRET_LENGTH = 32

# A secret long enough to pass the length check can still be a well-known
# default, so these are rejected outright rather than only measured.
PLACEHOLDER_SECRETS = {
    "changeme",
    "change-me",
    "default",
    "dev",
    "development",
    "example",
    "password",
    "placeholder",
    "secret",
    "test",
    "todo",
}

# Generated fallbacks must be stable for the life of the process, otherwise a
# token signed on one request could not be verified on the next.
_EPHEMERAL_SECRETS: dict[str, str] = {}


def _resolve_secret(name: str, min_len: int = MIN_SECRET_LENGTH) -> str:
    """Resolve a secret from a mounted file or the environment.

    A mounted `<NAME>_FILE` wins over `<NAME>` so orchestrators can inject
    secrets without putting them in the process environment. Production must
    supply every secret explicitly and refuses to start otherwise; outside
    production an ephemeral CSPRNG value is used so the application can never
    fall back to a guessable constant.
    """
    file_path = os.environ.get(f"{name}_FILE")
    if file_path:
        value = Path(file_path).read_text(encoding="utf-8").strip()
    else:
        value = os.environ.get(name, "")

    if not value:
        if ENVIRONMENT is ENV.PRODUCTION:
            raise RuntimeError(f"{name} must be supplied; refusing to start")
        return _EPHEMERAL_SECRETS.setdefault(name, secrets.token_urlsafe(48))

    if value.strip().lower() in PLACEHOLDER_SECRETS:
        raise RuntimeError(f"{name} is a placeholder value; supply a real secret")

    if len(value) < min_len:
        raise RuntimeError(f"{name} must be at least {min_len} characters")
    return value


class Settings:
    CHEF_USERNAME = os.getenv("CHEF_USERNAME", "chef")

    POSTGRES_USER: str = os.getenv("POSTGRES_USER", "restaurant_app")
    POSTGRES_SERVER: str = os.getenv("POSTGRES_SERVER", "localhost")
    POSTGRES_PORT: str = os.getenv("POSTGRES_PORT", 5432)
    POSTGRES_DB: str = os.getenv("POSTGRES_DB", "restaurant")

    TITLE: str = "RESTaurant API"
    DESCRIPTION: str = (
        "RESTaurant API - a restaurant ordering and menu management service."
    )
    VERSION: str = "1.0.0"

    # Allow switching between Postgres (default) and in-memory SQLite.
    # This keeps Postgres as the default behavior while enabling
    # self-contained in-memory runs when DB_BACKEND=memory is set.
    DB_BACKEND: str = os.getenv("DB_BACKEND", "postgres")

    # Hosts the service will answer for, and the origins allowed to call it.
    ALLOWED_HOSTS: list[str] = [
        h.strip()
        for h in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
        if h.strip()
    ]
    CORS_ALLOWED_ORIGINS: list[str] = [
        o.strip() for o in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",") if o.strip()
    ]

    # Origins permitted to open a WebSocket. Kept separate from
    # CORS_ALLOWED_ORIGINS rather than reused, because CORS middleware does not
    # run on a WebSocket upgrade at all: these are enforced by the handshake
    # code itself, so conflating them would suggest a protection that the
    # middleware is not providing. Empty by default, which refuses every
    # handshake until an origin is configured deliberately.
    WS_ALLOWED_ORIGINS: frozenset[str] = frozenset(
        o.strip() for o in os.getenv("WS_ALLOWED_ORIGINS", "").split(",") if o.strip()
    )

    # Only these hosts may be fetched when importing a menu-item image.
    ALLOWED_IMAGE_HOSTS: list[str] = [
        h.strip()
        for h in os.getenv("ALLOWED_IMAGE_HOSTS", "").split(",")
        if h.strip()
    ]

    # Outbound delivery-service integration. Configured, never hard-coded, and
    # mutually authenticated: DELIVERY_CA_BUNDLE is the only authority trusted
    # for the peer's certificate, and the client cert/key pair is how this
    # service proves its own identity to that peer.
    DELIVERY_SERVICE_URL: str = os.getenv("DELIVERY_SERVICE_URL", "").strip()
    DELIVERY_CA_BUNDLE: str = os.getenv("DELIVERY_CA_BUNDLE", "").strip()
    DELIVERY_CLIENT_CERT: str = os.getenv("DELIVERY_CLIENT_CERT", "").strip()
    DELIVERY_CLIENT_KEY: str = os.getenv("DELIVERY_CLIENT_KEY", "").strip()

    @property
    def DELIVERY_SERVICE_CONFIGURED(self) -> bool:
        """True only when every piece needed for mutual TLS is present.

        Partial configuration is treated as unconfigured rather than silently
        downgraded to one-way TLS or no verification at all.
        """
        return all(
            (
                self.DELIVERY_SERVICE_URL,
                self.DELIVERY_CA_BUNDLE,
                self.DELIVERY_CLIENT_CERT,
                self.DELIVERY_CLIENT_KEY,
            )
        )

    # Who tokens are for and who issued them. Checking these stops a token
    # minted by a sibling service that happens to share the signing key, or
    # one intended for a different audience, from being accepted here.
    JWT_AUDIENCE: str = os.getenv("JWT_AUDIENCE", "restaurant-api")
    JWT_ISSUER: str = os.getenv("JWT_ISSUER", "restaurant-auth")
    # Tolerance for clock skew between issuer and verifier, in seconds. Small
    # and explicit rather than left to the library default.
    JWT_LEEWAY_SECONDS: int = int(os.getenv("JWT_LEEWAY_SECONDS", "10"))

    @property
    def JWT_SECRET_KEY(self) -> str:
        """Read at use time so the key can be rotated without a code change."""
        return _resolve_secret("JWT_SECRET_KEY")

    @property
    def POSTGRES_PASSWORD(self) -> str:
        return _resolve_secret("POSTGRES_PASSWORD", min_len=16)

    @property
    def ADMIN_RESET_TOKEN(self) -> str:
        """Break-glass credential for the chef password-reset route.

        Deliberately not auto-generated: leaving it unset disables the route,
        so the recovery path is opt-in rather than permanently reachable.
        """
        file_path = os.environ.get("ADMIN_RESET_TOKEN_FILE")
        if file_path:
            return Path(file_path).read_text(encoding="utf-8").strip()
        return os.environ.get("ADMIN_RESET_TOKEN", "")

    # Modes that encrypt but do not establish who the server is. libpq's
    # "require" means "require encryption", not "require a trustworthy peer":
    # it accepts any certificate, including one an interceptor generated, so
    # it defends against passive capture and not against a man in the middle.
    SSLMODES_WITHOUT_ENCRYPTION = frozenset({"disable", "allow", "prefer"})
    SSLMODES_WITHOUT_AUTHENTICATION = SSLMODES_WITHOUT_ENCRYPTION | {"require"}

    # The authority the database server's certificate must chain to. Named
    # explicitly rather than relying on a system store, so only the authority
    # that issued this cluster's certificate can vouch for it.
    POSTGRES_SSLROOTCERT: str = os.getenv("POSTGRES_SSLROOTCERT", "").strip()

    @property
    def POSTGRES_SSLMODE(self) -> str:
        """TLS mode for the database connection.

        Checked against a fixed set rather than passed through, so this cannot
        become a way to append arbitrary driver options to the DSN.

        Production demands verify-full, which both encrypts and checks the
        server's certificate against POSTGRES_SSLROOTCERT and its hostname.
        Elsewhere TLS is preferred but not demanded, because the Postgres
        container in docker-compose.yml serves no TLS at all -- which is also
        why a local stack has to run with ENV=development.
        """
        allowed = {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}
        default = "verify-full" if ENVIRONMENT is ENV.PRODUCTION else "prefer"
        # An empty value counts as unset, not as an invalid mode: compose
        # passes POSTGRES_SSLMODE through with an empty default, and that must
        # mean "use the default for this environment" rather than fail to boot.
        value = os.getenv("POSTGRES_SSLMODE", "").strip() or default
        if value not in allowed:
            raise RuntimeError(
                f"POSTGRES_SSLMODE must be one of {sorted(allowed)}, got {value!r}"
            )
        if ENVIRONMENT is ENV.PRODUCTION and value in self.SSLMODES_WITHOUT_AUTHENTICATION:
            raise RuntimeError(
                f"POSTGRES_SSLMODE={value!r} does not authenticate the database "
                "server; refusing to start in production. Use verify-full."
            )
        if value.startswith("verify-") and not self.POSTGRES_SSLROOTCERT:
            raise RuntimeError(
                f"POSTGRES_SSLMODE={value!r} needs POSTGRES_SSLROOTCERT to "
                "verify against; without it libpq falls back to "
                "~/.postgresql/root.crt, which does not exist in this image"
            )
        return value

    # The account migrations run as. Separate from the runtime account because
    # the runtime account is deliberately denied the DDL that migrations need:
    # one set of credentials for both would mean the request-handling process
    # could also rewrite the schema.
    POSTGRES_MIGRATION_USER: str = os.getenv("POSTGRES_MIGRATION_USER", "").strip()

    @property
    def POSTGRES_MIGRATION_PASSWORD(self) -> str:
        return _resolve_secret("POSTGRES_MIGRATION_PASSWORD", min_len=16)

    @property
    def MIGRATION_DATABASE_URL(self) -> str:
        """The DSN alembic connects with.

        Falls back to the runtime account only when no migration account is
        configured, so an existing single-account deployment still migrates;
        production refuses that fallback, since it would hand DDL rights back
        to the account the application uses.
        """
        if self.DB_BACKEND == "memory":
            return "sqlite://"
        if not self.POSTGRES_MIGRATION_USER:
            if ENVIRONMENT is ENV.PRODUCTION:
                raise RuntimeError(
                    "POSTGRES_MIGRATION_USER must be set; migrations must not "
                    "run as the application's runtime account"
                )
            return self.DATABASE_URL
        return self._dsn(
            self.POSTGRES_MIGRATION_USER, self.POSTGRES_MIGRATION_PASSWORD
        )

    def _dsn(self, username: str, password: str) -> str:
        query = {"sslmode": self.POSTGRES_SSLMODE}
        # Only meaningful for the verify-* modes, and those refuse to start
        # without it, so this is never the thing that silently does nothing.
        if self.POSTGRES_SSLROOTCERT:
            query["sslrootcert"] = self.POSTGRES_SSLROOTCERT
        return URL.create(
            drivername="postgresql+psycopg2",
            username=username,
            password=password,
            host=self.POSTGRES_SERVER,
            port=int(self.POSTGRES_PORT),
            database=self.POSTGRES_DB,
            query=query,
        ).render_as_string(hide_password=False)

    @property
    def DATABASE_URL(self) -> str:
        if self.DB_BACKEND == "memory":
            return "sqlite://"
        # URL.create escapes every component, so a password containing @, /, ?
        # or & cannot change which host is contacted or smuggle in extra
        # connection parameters such as sslmode=disable. The query is set here
        # in code, never taken from a credential.
        return self._dsn(self.POSTGRES_USER, self.POSTGRES_PASSWORD)

    @property
    def SERVER_URL(self) -> str:
        """The base URL this API advertises in its OpenAPI document.

        Production refuses a cleartext one. This string is not decoration:
        generated clients and the Swagger "Try it out" button send credentials
        to whatever it names, so an http:// value here is an instruction to
        every consumer to put their password on the wire in clear (T21).
        """
        # Empty counts as unset, the same way POSTGRES_SSLMODE does: compose
        # passes this through with an empty default.
        value = os.getenv("SERVER_URL", "").strip() or "http://localhost:8091/"
        if ENVIRONMENT is ENV.PRODUCTION and not value.startswith("https://"):
            raise RuntimeError(
                f"SERVER_URL must use https in production, got {value!r}"
            )
        return value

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
