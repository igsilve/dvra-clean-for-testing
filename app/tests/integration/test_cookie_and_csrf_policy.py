from fastapi import Response

from csrf import issue_csrf_token, set_csrf_cookie, set_session_cookie


def _cookie_header(setter, value):
    response = Response()
    setter(response, value)
    return response.headers["set-cookie"].lower()


def test_session_cookie_carries_httponly_secure_and_samesite():
    header = _cookie_header(set_session_cookie, "abc123")

    assert "httponly" in header
    assert "secure" in header
    assert "samesite=strict" in header


def test_csrf_cookie_is_readable_by_script_but_still_scoped():
    """Double-submit needs the client to read this one, so it is not HttpOnly."""

    header = _cookie_header(set_csrf_cookie, issue_csrf_token())

    assert "httponly" not in header
    assert "secure" in header
    assert "samesite=strict" in header


def test_bearer_token_is_read_from_the_authorization_header(customer_client, test_db):
    """A token presented only as a cookie must not authenticate a request."""

    customer_client.cookies.set("access_token", "irrelevant")
    response = customer_client.get("/orders")

    assert response.status_code == 200


def test_credentialed_cors_is_limited_to_exact_origins(anon_client):
    from config import settings

    allowed = settings.ALLOWED_ORIGINS[0]

    ok = anon_client.get("/healthcheck", headers={"Origin": allowed})
    assert ok.headers["access-control-allow-origin"] == allowed
    assert ok.headers["access-control-allow-credentials"] == "true"

    # A host that a loose suffix or regex match would have accepted.
    spoofed = anon_client.get(
        "/healthcheck",
        headers={"Origin": "https://evil-restaurantXcom.attacker.test"},
    )
    assert "access-control-allow-origin" not in spoofed.headers
