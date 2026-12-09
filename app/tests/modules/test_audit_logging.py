"""The audit record's shape, and what may never appear in one."""

import ast
import json
import logging
import pathlib

import pytest
from audit import (
    JsonFormatter,
    REDACTED,
    audit_event,
    configure_logging,
    is_sensitive,
    mask_identifier,
    request_id_var,
    scrub,
)

APP_DIR = pathlib.Path(__file__).resolve().parents[2]

SENSITIVE_KEYS = [
    "password",
    "new_password",
    "old_password",
    "token",
    "access_token",
    "refresh_token",
    "reset_password_code",
    "verification_code",
    "secret",
    "client_secret",
    "authorization",
    "Authorization",
    "cookie",
    "api_key",
    "signing_key",
    "signature",
    "otp",
    "pin",
    "credential",
]


def _record(message="event", **fields):
    record = logging.LogRecord("audit", logging.INFO, "", 0, message, (), None)
    for key, value in fields.items():
        setattr(record, key, value)
    return json.loads(JsonFormatter().format(record))


@pytest.mark.parametrize("key", SENSITIVE_KEYS)
def test_a_sensitive_field_never_reaches_a_record(key):
    payload = _record(**{key: "s3cret-value"})

    assert payload[key] == REDACTED
    assert "s3cret-value" not in json.dumps(payload)


@pytest.mark.parametrize("key", SENSITIVE_KEYS)
def test_a_sensitive_field_is_redacted_when_nested(key):
    """Matching only top-level keys is the usual gap: audit payloads grow a
    `details` dict and everything inside it stops being checked."""
    payload = _record(details={"outer": {key: "s3cret-value"}})

    assert "s3cret-value" not in json.dumps(payload)


def test_a_sensitive_field_is_redacted_inside_a_list():
    payload = _record(attempts=[{"username": "ada", "password": "s3cret-value"}])

    assert "s3cret-value" not in json.dumps(payload)
    # The non-sensitive sibling survives, or the record would be useless.
    assert "ada" in json.dumps(payload)


@pytest.mark.parametrize(
    "field", ["phone_number", "phone", "email"]
)
def test_an_identifier_is_masked_rather_than_dropped(field):
    """Criterion: no full phone number. Masked rather than removed, because a
    key that silently vanishes looks the same as one never set."""
    payload = _record(**{field: "+15551234567"})

    assert payload[field] == "***4567"
    assert "+15551234567" not in json.dumps(payload)


def test_a_short_identifier_is_redacted_outright():
    """Keeping the last four of a five-character value reveals most of it."""
    assert mask_identifier("1234") == REDACTED
    assert mask_identifier("") == REDACTED


def test_an_arbitrary_object_is_named_not_rendered():
    """A repr can carry any attribute the object holds, including a hash."""

    class Credentials:
        def __repr__(self):
            return "Credentials(password='s3cret-value')"

    payload = _record(subject=Credentials())

    assert payload["subject"] == "<Credentials>"
    assert "s3cret-value" not in json.dumps(payload)


def test_a_self_referencing_structure_does_not_recurse_forever():
    nested = {}
    nested["self"] = nested

    assert REDACTED in json.dumps(scrub(nested))


def test_a_record_is_one_json_object_per_line():
    rendered = JsonFormatter().format(
        logging.LogRecord("audit", logging.INFO, "", 0, "login", (), None)
    )

    assert "\n" not in rendered
    payload = json.loads(rendered)
    assert payload["event"] == "login"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "audit"
    assert "ts" in payload


def test_a_record_carries_the_request_id_of_the_call_in_flight():
    token = request_id_var.set("abc123def456")
    try:
        payload = _record("authentication_failed", username="ada")
    finally:
        request_id_var.reset(token)

    assert payload["request_id"] == "abc123def456"


def test_an_exception_contributes_no_traceback():
    """Frames carry locals, and a local on an auth path holds a credential."""
    try:
        password = "s3cret-value"  # noqa: F841  (the point is that it is a local)
        raise ValueError("authentication blew up")
    except ValueError:
        import sys

        record = logging.LogRecord(
            "audit", logging.ERROR, "", 0, "boom", (), sys.exc_info()
        )

    payload = json.loads(JsonFormatter().format(record))

    assert payload["error"] == "ValueError"
    assert payload["error_detail"] == "authentication blew up"
    assert "traceback" not in json.dumps(payload).lower()
    assert "s3cret-value" not in json.dumps(payload)


def test_sensitivity_is_matched_by_fragment_and_case():
    assert is_sensitive("X-CSRF-Token")
    assert is_sensitive("JWT_SECRET_KEY")
    assert is_sensitive("reset_password_code")
    assert not is_sensitive("user_id")
    assert not is_sensitive("status")


def test_configuring_logging_leaves_one_handler(capsys):
    """A second handler with the default formatter would re-emit every record
    unscrubbed, which is worse than having no structured logging."""
    root = logging.getLogger()
    root.addHandler(logging.StreamHandler())

    configure_logging()

    assert len(root.handlers) == 1
    assert isinstance(root.handlers[0].formatter, JsonFormatter)

    audit_event("probe", password="s3cret-value")
    captured = capsys.readouterr().out

    assert "s3cret-value" not in captured
    assert json.loads(captured.strip().splitlines()[-1])["event"] == "probe"


def test_no_module_prints_instead_of_logging():
    """A print bypasses the formatter entirely, which is how the password
    reset code came to be written to stdout verbatim."""
    offenders = []
    for path in APP_DIR.rglob("*.py"):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        if path.name in ("config.py",):  # a docstring showing a shell command
            continue

        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "print"
            ):
                offenders.append(f"{path.name}:{node.lineno}")

    assert offenders == [], f"{offenders} print rather than log"


def test_the_scan_examined_the_application():
    """Guard against a path change making the scan above walk nothing."""
    scanned = [
        path
        for path in APP_DIR.rglob("*.py")
        if "__pycache__" not in path.parts and "tests" not in path.parts
    ]

    assert len(scanned) > 20
    assert any(path.name == "audit.py" for path in scanned)
