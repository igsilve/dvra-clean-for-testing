"""No route may send a browser somewhere a caller chose."""

import ast
import pathlib

import pytest
from apis.redirects import is_safe_target, safe_redirect
from fastapi import HTTPException

APP_DIR = pathlib.Path(__file__).resolve().parents[2]

OFF_SITE_TARGETS = [
    "https://evil.test",
    "http://evil.test",
    "//evil.test",
    "///evil.test",
    "//evil.test/path",
    "https://evil.test@restaurant.com/",
    "https://restaurant.com.evil.test/",
    # Browsers normalise a backslash to a slash, so this leaves the origin.
    "/\\evil.test",
    "/\\\\evil.test",
    "\\\\evil.test",
    "javascript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "java\nscript:alert(1)",
    "\x01https://evil.test",
    "",
    "relative/without/leading/slash",
]

ON_SITE_TARGETS = [
    "/",
    "/orders",
    "/orders/12",
    "/orders?page=2",
    "/orders#section",
]


@pytest.mark.parametrize("target", OFF_SITE_TARGETS)
def test_an_off_site_target_is_refused(target):
    assert is_safe_target(target) is False

    with pytest.raises(HTTPException) as rejection:
        safe_redirect(target)

    assert rejection.value.status_code == 400


@pytest.mark.parametrize("target", ON_SITE_TARGETS)
def test_a_same_origin_target_is_allowed(target):
    assert is_safe_target(target) is True
    assert safe_redirect(target).status_code == 307


def test_the_allowlist_starts_empty():
    """An allowlist that ships populated is one nobody revisits."""
    from apis.redirects import ALLOWED_REDIRECT_HOSTS

    assert ALLOWED_REDIRECT_HOSTS == frozenset()


def test_an_allowlisted_host_is_permitted_over_https(monkeypatch):
    import apis.redirects as redirects

    monkeypatch.setattr(
        redirects, "ALLOWED_REDIRECT_HOSTS", frozenset({"app.restaurant.com"})
    )

    assert redirects.is_safe_target("https://app.restaurant.com/orders") is True
    # Still not over plaintext, even on the allowlist.
    assert redirects.is_safe_target("http://app.restaurant.com/orders") is False


def test_a_rejected_target_is_never_reflected():
    """Echoing the target back puts the attacker's URL on our page."""
    with pytest.raises(HTTPException) as rejection:
        safe_redirect("https://evil.test/login")

    assert "evil.test" not in rejection.value.detail


def test_no_route_builds_a_redirect_directly():
    """Use apis.redirects.safe_redirect instead: a redirect target that
    comes from the request is an open redirect unless it is validated."""
    offenders = []
    for path in APP_DIR.rglob("*.py"):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        if path.name == "redirects.py":
            continue

        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and ast.unparse(node.func).endswith(
                "RedirectResponse"
            ):
                offenders.append(path.name)

    assert offenders == [], (
        f"{offenders} build a redirect directly; use safe_redirect()"
    )


def test_a_foreign_host_header_cannot_drive_the_slash_redirect(anon_client):
    """Starlette's redirect_slashes builds its target from the request Host,
    so the trusted-host check is what keeps that redirect on this origin."""
    response = anon_client.get("/menu/", headers={"Host": "evil.test"})

    assert response.status_code == 400
    assert "evil.test" not in response.text
