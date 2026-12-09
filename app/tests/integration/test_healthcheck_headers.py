def test_healthcheck_response_headers(anon_client):
    """
    Checks the response headers returned by the "/healthcheck" endpoint.

    Confirms that the endpoint responds with HTTP 200, advertises nothing about
    the server stack, and carries the protective headers applied by
    SecurityHeadersMiddleware.
    """

    response = anon_client.get("/healthcheck")
    assert response.status_code == 200

    assert response.headers.get("X-Powered-By") is None
    assert response.headers.get("Server") is None

    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]


def test_framing_is_denied_on_every_route(anon_client):
    """
    The framing controls come from middleware, so no route may omit them.
    """

    for path in ("/healthcheck", "/menu", "/docs", "/"):
        response = anon_client.get(path)
        assert response.headers["X-Frame-Options"] == "DENY", path
        assert (
            "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
        ), path
