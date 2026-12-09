"""Structured audit logging.

Security-relevant events are emitted as single-line JSON records so they can be
shipped to a central store and queried. Records are written to stdout, which is
what a container log driver collects; nothing security-relevant is kept only on
the host filesystem.
"""

import json
import logging
import sys
import uuid

from starlette.middleware.base import BaseHTTPMiddleware

# Keys that must never reach a log record, whatever a caller passes in.
REDACT = {
    "password",
    "new_password",
    "token",
    "access_token",
    "refresh_token",
    "secret",
    "reset_password_code",
    "authorization",
    "cookie",
    "phone_number",
}

# Attributes present on every LogRecord; anything else was supplied by a caller
# via `extra=` and is the structured payload we want to serialise.
_RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {
    "args",
    "msg",
    "exc_info",
    "exc_text",
    "stack_info",
    "taskName",
    "message",
    "asctime",
}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record),
            "level": record.levelname,
            "event": record.getMessage(),
            "logger": record.name,
        }
        for key, value in record.__dict__.items():
            if key in _RESERVED or key in REDACT:
                continue
            payload[key] = value
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__
        return json.dumps(payload, default=str)


def configure_logging(level: int = logging.INFO) -> None:
    """Install the JSON formatter as the only root handler."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(level)

    # Uvicorn installs its own plain-text handlers; route them through ours.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True

    # Outbound HTTP clients log full request URLs at INFO, which can carry
    # query parameters; keep them out of the audit stream.
    for name in ("httpx", "httpcore", "urllib3"):
        logging.getLogger(name).setLevel(logging.WARNING)


def audit(event: str, **fields) -> None:
    """Emit one audit event. Sensitive keys are dropped by the formatter."""
    logging.getLogger("audit").info(event, extra=fields)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Tag every request/response pair with a correlatable id."""

    async def dispatch(self, request, call_next):
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        request.state.request_id = request_id

        response = await call_next(request)

        logging.getLogger("audit.http").info(
            "request_completed",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
            },
        )
        response.headers["X-Request-ID"] = request_id
        return response
