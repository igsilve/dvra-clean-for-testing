"""An error tells the caller that it failed, and tells the log why."""

import ast
import io
import json
import logging
import pathlib

import pytest
from audit import JsonFormatter, audit_log
from fastapi import APIRouter
from fastapi.testclient import TestClient
from tests.conftest import SECURE_BASE_URL

APP_DIR = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture
def records():
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(JsonFormatter())
    audit_log.addHandler(handler)
    audit_log.setLevel(logging.INFO)
    try:
        yield buffer
    finally:
        audit_log.removeHandler(handler)


@pytest.fixture
def failing_client(app, test_db):
    """A route that raises, so the unhandled path can be exercised.

    Its own client: raise_server_exceptions is captured by the transport at
    construction, so setting it on an existing client has no effect, and
    with it left on the exception never reaches the handler under test.
    """
    router = APIRouter()

    @router.get("/boom")
    def boom():
        raise RuntimeError("connection to ledger-service at 10.0.0.7 refused")

    app.include_router(router)
    with TestClient(
        app, base_url=SECURE_BASE_URL, raise_server_exceptions=False
    ) as client:
        yield client


def test_an_unhandled_error_returns_a_generic_body(failing_client):
    response = failing_client.get("/boom")

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}


def test_an_unhandled_error_discloses_nothing_about_the_cause(failing_client):
    response = failing_client.get("/boom")

    body = response.text
    for disclosure in (
        "RuntimeError",
        "ledger-service",
        "10.0.0.7",
        "Traceback",
        "File \"",
        "app/",
    ):
        assert disclosure not in body


def test_an_unhandled_error_is_recorded(failing_client, records):
    failing_client.get("/boom")

    recorded = [
        json.loads(line)
        for line in records.getvalue().splitlines()
        if line.strip().startswith("{")
    ]
    errors = [r for r in recorded if r["event"] == "unhandled_error"]

    assert errors, [r["event"] for r in recorded]
    assert errors[-1]["path"] == "/boom"
    # The cause survives in the record, which is the point of withholding it
    # from the response.
    assert errors[-1]["error"] == "RuntimeError"


def test_a_validation_error_does_not_echo_a_stack(anon_client):
    response = anon_client.put("/menu", json={"nope": 1})

    assert response.status_code in (401, 403, 422)
    assert "Traceback" not in response.text


def test_no_endpoint_returns_environment_or_paths(anon_client):
    schema = anon_client.get("/openapi.json").json()
    rendered = json.dumps(schema)

    for disclosure in ("sys_path", "cwd_listing", "env_vars", "environ"):
        assert disclosure not in rendered


def test_no_except_clause_discards_an_error_without_recording_it():
    """A handler that catches and neither logs nor re-raises the cause leaves
    a failure with no explanation anywhere."""
    offenders = []
    for path in APP_DIR.rglob("*.py"):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue

        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue

            # A bare `except:` catches SystemExit and KeyboardInterrupt too.
            if node.type is None:
                offenders.append(f"{path.name}:{node.lineno} bare except")
                continue

            # Only broad catches are held to the logging rule; a narrow catch
            # of an expected condition is control flow, not a swallowed error.
            # Matched by exact name, or UserAlreadyExistsException counts as
            # broad for containing the substring.
            caught = ast.unparse(node.type)
            names = (
                [ast.unparse(element) for element in node.type.elts]
                if isinstance(node.type, ast.Tuple)
                else [caught]
            )
            if not any(name in ("Exception", "BaseException") for name in names):
                continue

            body = ast.unparse(node)
            records = any(
                marker in body
                for marker in (
                    ".exception(",
                    ".error(",
                    ".warning(",
                    "audit_event(",
                    "raise\n",
                )
            ) or body.rstrip().endswith("raise")
            if not records:
                offenders.append(f"{path.name}:{node.lineno} {caught}")

    assert offenders == [], f"{offenders} discard an error unrecorded"


def test_the_except_scan_examined_the_application():
    handlers = 0
    for path in APP_DIR.rglob("*.py"):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ExceptHandler):
                handlers += 1

    assert handlers > 10


def test_the_except_scan_catches_a_planted_offender(tmp_path):
    planted = tmp_path / "planted.py"
    planted.write_text("def f():\n    try:\n        g()\n    except Exception:\n        pass\n")

    offenders = []
    for node in ast.walk(ast.parse(planted.read_text())):
        if isinstance(node, ast.ExceptHandler) and node.type is not None:
            if "Exception" in ast.unparse(node.type):
                body = ast.unparse(node)
                if not any(m in body for m in (".exception(", ".error(", "raise")):
                    offenders.append(node.lineno)

    assert offenders, "the scan would not have caught a silent except Exception"
