"""What the application must not ship with, and what it must ship on."""

import os
import pathlib
import re

import pytest
from config import ENV, ENVIRONMENT, debug_endpoints_enabled, settings

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]


def test_debug_endpoints_are_off_by_default():
    """The shipped default, with nothing set, is disabled."""
    assert settings.ENABLE_DEBUG_ENDPOINTS is False
    assert "ENABLE_DEBUG_ENDPOINTS" not in os.environ


def _registered_paths(app):
    """The framework no longer flattens included routers into `app.routes`; it
    keeps them behind a wrapper that holds the original router. Walking that
    wrapper is what makes the absence check cover the API routers at all."""
    paths = []
    pending = list(app.routes)
    while pending:
        route = pending.pop()
        nested = getattr(route, "original_router", None) or route
        if nested is not route or hasattr(nested, "routes"):
            pending.extend(getattr(nested, "routes", []))
        path = getattr(route, "path", None)
        if path is not None:
            paths.append(path)
    return paths


def test_the_debug_route_is_not_registered(anon_client):
    """Not mounted rather than guarded: an unmounted route cannot be reached
    by a dependency override or a later change to the role check."""
    response = anon_client.get("/debug")

    assert response.status_code == 404
    paths = _registered_paths(anon_client.app)
    assert paths, "route walk found nothing, so the check below proves nothing"
    assert "/debug" not in paths


def test_the_debug_route_is_absent_from_the_schema(anon_client):
    schema = anon_client.get("/openapi.json").json()

    assert "/debug" not in schema["paths"]


def test_production_is_the_default_environment():
    """An unset ENV must not mean "development"; the safe reading of silence
    is the strict one."""
    assert ENVIRONMENT is ENV.PRODUCTION
    assert "ENV" not in os.environ


@pytest.mark.parametrize("banner", ["server", "Server", "x-powered-by", "X-Powered-By"])
def test_no_response_advertises_the_stack(anon_client, banner):
    """uvicorn sets `server` itself, so this is stripped rather than simply
    never set."""
    response = anon_client.get("/menu")

    assert banner not in response.headers


def test_no_response_body_names_a_framework_version(anon_client):
    response = anon_client.get("/menu")

    for disclosure in ("uvicorn", "starlette", "fastapi", "sqlalchemy"):
        assert disclosure not in response.text.lower()


def test_the_fronting_proxy_suppresses_its_version():
    nginx = (REPO_ROOT / "proxy" / "nginx.conf").read_text()

    assert "server_tokens off;" in nginx


def test_the_shipped_defaults_enable_the_controls_they_rely_on(anon_client):
    """Secure out of the box: a deployment that sets nothing is still
    protected, rather than needing an operator to harden it first."""
    response = anon_client.get("/menu")

    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Content-Security-Policy"]
    assert "max-age=" in response.headers["Strict-Transport-Security"]


def test_no_module_enables_an_interactive_debugger():
    """Werkzeug's console and pdb's hook both hand over a shell."""
    offenders = []
    forbidden = re.compile(r"\b(pdb\.set_trace|breakpoint\(|use_debugger|use_reloader)")
    for path in (REPO_ROOT / "app").rglob("*.py"):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        if forbidden.search(path.read_text()):
            offenders.append(path.name)

    assert offenders == [], f"{offenders} leave an interactive debugger reachable"


def test_the_debugger_scan_examined_the_application():
    scanned = [
        path
        for path in (REPO_ROOT / "app").rglob("*.py")
        if "__pycache__" not in path.parts and "tests" not in path.parts
    ]

    assert len(scanned) > 20


def test_the_debugger_scan_catches_a_planted_offender(tmp_path):
    planted = tmp_path / "planted.py"
    planted.write_text("def handler():\n    breakpoint()\n")

    forbidden = re.compile(r"\b(pdb\.set_trace|breakpoint\(|use_debugger|use_reloader)")
    assert forbidden.search(planted.read_text())


@pytest.mark.parametrize("flag", ["true", "TRUE", " true ", "1", "yes", None, ""])
def test_production_refuses_the_debug_flag_whatever_its_value(flag):
    """The environment is not merely the default: a production deployment
    that sets the flag anyway must still not expose the route."""
    assert debug_endpoints_enabled(flag, ENV.PRODUCTION) is False


@pytest.mark.parametrize(
    "flag,expected",
    [
        ("true", True),
        ("TRUE", True),
        (" true ", True),
        ("false", False),
        ("1", False),
        ("yes", False),
        (None, False),
        ("", False),
    ],
)
def test_outside_production_the_flag_must_be_set_deliberately(flag, expected):
    """Anything other than an explicit "true" leaves it off, so a typo or a
    truthy-looking value does not switch it on."""
    assert debug_endpoints_enabled(flag, ENV.DEVELOPMENT) is expected
