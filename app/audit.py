"""Structured audit logging.

Two separate problems. The first is having a record at all: before this,
nothing recorded a login, a logout, an authorization denial or a role change,
so there was no way to answer who did what. The second is that a log is a
copy of production data in a place with weaker access control than the
database, so what goes into it has to be chosen rather than inherited.

Records go to stdout as one JSON object per line. That is deliberately not a
file: the process should not own log retention, and a collector reading
stdout is what lets records leave the host (see Shipping, below).
"""

import contextvars
import json
import logging
import re
import sys
from typing import Any

# The request id for the call in flight. Held in a context variable rather
# than passed down, because the events worth auditing are raised deep inside
# handlers and helpers that have no reason to accept a logging parameter.
# Logging the id only in the middleware - as the obvious implementation does -
# correlates the request but leaves every event inside it uncorrelated.
request_id_var = contextvars.ContextVar("request_id", default=None)

# The authenticated caller for the operation in flight, for the same reason:
# the code that writes a row is several frames below the code that knows who
# asked for it.
actor_id_var = contextvars.ContextVar("actor_id", default=None)

# Field names whose value must never be written, matched case-insensitively
# and by substring, so "new_password" and "x_csrf_token" are covered without
# enumerating every variant. Only words that do not occur innocently.
SENSITIVE_FRAGMENTS = (
    "password",
    "passphrase",
    "token",
    "secret",
    "authorization",
    "cookie",
    "credential",
    "signature",
)

# Words that are sensitive on their own but also appear in ordinary field
# names, so they are matched as whole segments rather than as substrings:
# "key" would otherwise catch "monkey_bars" and "pin" would catch "pinned".
SENSITIVE_SEGMENTS = frozenset({"key", "code", "otp", "pin", "hash", "salt", "nonce"})

# Segments above still over-match: "status_code" and "postal_code" carry
# nothing. Exempted explicitly rather than by narrowing the rule, so an
# unrecognised "*_code" field is redacted instead of waved through.
BENIGN_KEYS = frozenset(
    {
        "status_code",
        "error_code",
        "country_code",
        "postal_code",
        "currency_code",
        "http_code",
        "code_sent",
        "status",
    }
)

# Identifying values that are useful in a log but only in masked form.
MASKED_FIELDS = ("phone_number", "phone", "email")

REDACTED = "[redacted]"

# Attributes LogRecord sets itself; anything else on a record came from the
# caller's `extra` and belongs in the payload.
_RESERVED = frozenset(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__
) | {"message", "asctime", "taskName"}

_MAX_DEPTH = 6


def is_sensitive(name: str) -> bool:
    lowered = str(name).lower()
    if lowered in BENIGN_KEYS:
        return False
    if any(fragment in lowered for fragment in SENSITIVE_FRAGMENTS):
        return True
    segments = re.split(r"[^a-z0-9]+", lowered)
    return any(segment in SENSITIVE_SEGMENTS for segment in segments)


def mask_identifier(value: Any) -> str:
    """Keep the last four characters, so records can be correlated to a
    person during an investigation without the log holding the identifier."""
    text = str(value)
    if len(text) <= 4:
        return REDACTED
    return f"***{text[-4:]}"


def scrub(value: Any, _depth: int = 0) -> Any:
    """Redact sensitive entries anywhere in a structure.

    Walking the whole value rather than only its top-level keys: a field is
    just as readable nested inside the dict someone passed as `details`, and
    that is the shape audit payloads tend to grow into.
    """
    if _depth > _MAX_DEPTH:
        return REDACTED

    if isinstance(value, dict):
        scrubbed = {}
        for key, item in value.items():
            if is_sensitive(key):
                scrubbed[key] = REDACTED
            elif str(key).lower() in MASKED_FIELDS:
                scrubbed[key] = mask_identifier(item)
            else:
                scrubbed[key] = scrub(item, _depth + 1)
        return scrubbed

    if isinstance(value, (list, tuple, set)):
        return [scrub(item, _depth + 1) for item in value]

    if isinstance(value, (str, int, float, bool)) or value is None:
        return value

    # An arbitrary object's repr can carry anything, including the fields
    # above, so it is named rather than rendered.
    return f"<{type(value).__name__}>"


class JsonFormatter(logging.Formatter):
    """One JSON object per record, with caller fields scrubbed."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }

        request_id = request_id_var.get()
        if request_id is not None:
            payload["request_id"] = request_id

        actor_id = actor_id_var.get()
        if actor_id is not None:
            payload["actor_id"] = actor_id

        for key, value in record.__dict__.items():
            if key in _RESERVED:
                continue
            if is_sensitive(key):
                payload[key] = REDACTED
            elif key.lower() in MASKED_FIELDS:
                payload[key] = mask_identifier(value)
            else:
                payload[key] = scrub(value)

        if record.exc_info:
            # The type and message, not the traceback: frames carry local
            # variables, and locals on an auth path hold credentials.
            exception = record.exc_info[1]
            payload["error"] = type(exception).__name__
            payload["error_detail"] = str(exception)

        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Install the JSON formatter as the only handler on the root logger.

    Replacing existing handlers rather than adding to them: a second handler
    with the default formatter would re-emit every record unscrubbed, which
    is worse than having no structured logging at all.
    """
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(level)

    # Uvicorn installs its own handlers and would otherwise duplicate every
    # record in its own plain-text format.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True


audit_log = logging.getLogger("audit")


def audit_event(event: str, **fields: Any) -> None:
    """Record a security-relevant event.

    Callers pass identifiers, never values. The scrubbing below is a backstop
    for the call that gets that wrong, not a licence to pass secrets.
    """
    audit_log.info(event, extra=scrub(fields))


# Shipping
# --------
# Records are written to stdout as JSON lines so that the container runtime's
# log driver forwards them to a central store. Which store, and the retention
# and access controls on it, are deployment configuration and are not
# expressible here; the application's obligation is to emit parseable records
# and to keep nothing only on local disk, which it does by never opening a
# log file.


def current_actor_id():
    return actor_id_var.get()
