"""Response bytes must never be readable as markup.

There is no HTML surface in this API, so escaping is not about a template:
it is about the bytes a browser would see if a response were inlined into a
page or its content type were ignored. The substitutions are plain JSON
escapes, so a client parsing the body gets the original characters back.
"""

import json

import pytest
from apis.json_response import EscapedJSONResponse

MARKUP_PAYLOADS = [
    "<script>alert(1)</script>",
    "</script><script>alert(1)</script>",
    '"><img src=x onerror=alert(1)>',
    "<svg/onload=alert(1)>",
    "&lt;already-encoded&gt;",
    "javascript:alert(1)",
    "\u2028alert(1)\u2029",
]


@pytest.mark.parametrize("payload", MARKUP_PAYLOADS)
def test_markup_never_appears_raw_in_a_rendered_body(payload):
    body = EscapedJSONResponse(content={"detail": payload}).body.decode()

    assert "<" not in body
    assert ">" not in body
    assert "&" not in body
    assert "\u2028" not in body
    assert "\u2029" not in body


@pytest.mark.parametrize("payload", MARKUP_PAYLOADS)
def test_escaping_is_transparent_to_a_json_parser(payload):
    """Escaped output must decode back to exactly what went in, or the
    escaping would be a breaking change dressed up as a control."""
    body = EscapedJSONResponse(content={"detail": payload}).body

    assert json.loads(body) == {"detail": payload}


def test_a_reflected_error_detail_is_escaped(test_db, anon_client):
    """404 bodies carry a message; confirm the path is escaped end to end."""
    response = anon_client.get("/menu/999999")

    assert "<" not in response.text
    assert response.headers["content-type"].startswith("application/json")


def test_a_rejected_field_value_is_escaped_in_the_422_body(test_db, anon_client):
    """FastAPI's own validation handler echoes the rejected input, which is
    the one place request data is reflected into a response."""
    payload = {
        "username": "<script>alert(1)</script>",
        "password": "<img src=x onerror=alert(1)>",
        "phone_number": "15551230001",
        "first_name": "a",
        "last_name": "b",
        "consent_to_processing": True,
        "unexpected": "<svg/onload=alert(1)>",
    }

    response = anon_client.post("/register", content=json.dumps(payload))

    assert response.status_code == 422
    assert "<script>" not in response.text
    assert "<svg" not in response.text
    assert "<img" not in response.text
    # Still valid JSON carrying the real values, not a mangled body.
    assert response.json()["detail"]


def test_every_response_route_uses_the_escaping_class():
    """A handler returning a plain JSONResponse would bypass this."""
    import ast
    import pathlib

    app_dir = pathlib.Path(__file__).resolve().parents[2]
    offenders = []
    for path in app_dir.rglob("*.py"):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        if path.name == "json_response.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and ast.unparse(node.func).endswith(
                "JSONResponse"
            ):
                if not ast.unparse(node.func).startswith("Escaped"):
                    offenders.append(f"{path.name}: {ast.unparse(node.func)}")

    assert offenders == []


def test_the_application_sets_the_escaping_class_as_its_default():
    from init_app import init_app

    assert init_app().router.default_response_class.__name__ == (
        "EscapedJSONResponse"
    )


TEMPLATE_PAYLOADS = [
    "{{ 7 * 7 }}",
    "${7 * 7}",
    "{{ ''.__class__.__mro__[1].__subclasses__() }}",
    "{% for x in ().__class__.__bases__ %}{{ x }}{% endfor %}",
    "<%= 7 * 7 %>",
    "#{7 * 7}",
]


@pytest.mark.parametrize("payload", TEMPLATE_PAYLOADS)
def test_template_syntax_is_stored_and_returned_as_literal_text(
    test_db, customer_client, payload
):
    """The Quick Verification, through the real API: a template expression
    must come back as itself, never as its result."""
    response = customer_client.patch(
        "/profile", content=json.dumps({"first_name": payload})
    )

    assert response.status_code == 200
    # Returned byte for byte. Checking for substrings like "class" would only
    # match the payload echoing itself; evaluation shows up as its result.
    assert response.json()["first_name"] == payload
    for evidence in ("49", "<class ", "<type ", "object at 0x"):
        assert evidence not in response.text
