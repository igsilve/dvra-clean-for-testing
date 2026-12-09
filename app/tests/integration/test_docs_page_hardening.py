"""The documentation pages are the only HTML this application renders.

One document interpolates values into three contexts - element text, an href
attribute, and a single-quoted JavaScript string - so a single escaping
function is not the answer for all of them.
"""

import base64
import hashlib
import re

import pytest
from docs_security import (
    docs_csp,
    escaped_title,
    inline_script_hashes,
    validated_root_path,
)

DOCS_PATHS = ["/", "/docs", "/redoc"]


@pytest.fixture(name="docs_client")
def docs_client_fixture():
    """The real application, so the middleware and the registered hashes are
    both in play rather than a stand-in app."""
    from fastapi.testclient import TestClient
    from init_app import init_app
    from main import setup_static_files_and_docs

    # Composed the way main.py composes it, so the middleware and the
    # registered hashes are both in play, but without seeding data.
    app = init_app()
    setup_static_files_and_docs(app)
    return TestClient(app, base_url="https://testserver")

REJECTED_ROOT_PATHS = [
    "/api'+alert(1)+'",
    "/api\"onload=alert(1)",
    "/api</script><script>alert(1)</script>",
    "/api?x=1",
    "/api;alert(1)",
    "javascript:alert(1)",
    "/api ",
    "//evil.example",
]


@pytest.mark.parametrize("root_path", REJECTED_ROOT_PATHS)
def test_a_mount_prefix_that_could_break_out_is_refused(root_path):
    """It lands inside a JavaScript string literal, where HTML escaping
    would not help, so the value itself has to be a plain path."""
    with pytest.raises(RuntimeError):
        validated_root_path(root_path)


@pytest.mark.parametrize("root_path", ["", "/api", "/api/v2", "/a-b_c.d~e"])
def test_an_ordinary_mount_prefix_is_accepted(root_path):
    assert validated_root_path(root_path) == root_path


def test_the_title_is_escaped_for_markup():
    escaped = escaped_title('Bad <script>alert(1)</script> "x"')

    assert "<" not in escaped
    assert ">" not in escaped
    assert '"' not in escaped


@pytest.mark.parametrize("path", DOCS_PATHS)
def test_the_policy_covers_the_script_the_page_actually_serves(
    docs_client, path
):
    """A policy that omits the inline bootstrap's hash is not stricter, it
    is broken: the page renders an empty shell and someone adds
    'unsafe-inline' to fix it."""
    response = docs_client.get(path)

    assert response.status_code == 200
    policy = response.headers["Content-Security-Policy"]

    for body in re.findall(r"<script>(.*?)</script>", response.text, re.DOTALL):
        digest = base64.b64encode(
            hashlib.sha256(body.encode("utf-8")).digest()
        ).decode()
        assert f"'sha256-{digest}'" in policy, "inline script would be blocked"


@pytest.mark.parametrize("path", DOCS_PATHS)
def test_the_policy_does_not_fall_back_to_unsafe_inline(docs_client, path):
    policy = docs_client.get(path).headers["Content-Security-Policy"]

    script_src = next(
        part for part in policy.split(";") if part.strip().startswith("script-src")
    )
    assert "'unsafe-inline'" not in script_src
    assert "'unsafe-eval'" not in script_src


@pytest.mark.parametrize("path", DOCS_PATHS)
def test_the_pages_deny_framing_and_sniffing(docs_client, path):
    headers = docs_client.get(path).headers

    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"


@pytest.mark.parametrize("path", DOCS_PATHS)
def test_the_pages_cannot_be_used_as_a_form_or_base_target(docs_client, path):
    policy = docs_client.get(path).headers["Content-Security-Policy"]

    assert "form-action 'none'" in policy
    assert "base-uri 'none'" in policy


def test_the_hash_helper_matches_a_browser_computation():
    """A browser hashes the element's text content exactly, so the helper
    must not normalise whitespace."""
    html = "<script>\n  const x = 1;\n</script>"
    body = "\n  const x = 1;\n"
    expected = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()

    assert inline_script_hashes(html) == [f"'sha256-{expected}'"]


def test_a_script_with_a_src_attribute_is_not_hashed():
    """It has no body, so hashing it would produce a meaningless entry."""
    assert inline_script_hashes('<script src="https://cdn/x.js"></script>') == []


def test_the_default_policy_permits_no_inline_script():
    """Before the hashes are registered the page fails closed."""
    policy = docs_csp()

    assert "sha256-" not in policy
    assert "'unsafe-inline'" not in policy.split("style-src")[0]
