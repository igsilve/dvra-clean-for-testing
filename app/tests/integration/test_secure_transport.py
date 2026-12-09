import ssl

import pytest
from config import settings
from fastapi.testclient import TestClient
from tls_policy import CIPHER_SUITE, build_ssl_context


def test_plaintext_request_is_refused(app):
    """Production refuses http outright rather than redirecting it."""
    with TestClient(app, base_url="http://testserver") as client:
        response = client.get("/healthcheck")

    assert response.status_code == 403
    assert response.json().get("detail") == "HTTPS is required"


def test_forwarded_proto_from_an_untrusted_peer_is_ignored(app, monkeypatch):
    """A header anyone can set must not be able to claim the request was TLS."""
    monkeypatch.setattr(settings, "TRUSTED_PROXIES", [])

    with TestClient(app, base_url="http://testserver") as client:
        response = client.get(
            "/healthcheck", headers={"X-Forwarded-Proto": "https"}
        )

    assert response.status_code == 403


def test_forwarded_proto_from_a_trusted_proxy_is_honoured(app, monkeypatch, mocker):
    monkeypatch.setattr(settings, "TRUSTED_PROXIES", ["127.0.0.1/32"])
    mocker.patch("fastapi.Request.client").host = "127.0.0.1"

    with TestClient(app, base_url="http://testserver") as client:
        response = client.get(
            "/healthcheck", headers={"X-Forwarded-Proto": "https"}
        )

    assert response.status_code == 200


def test_outbound_context_refuses_legacy_protocols():
    context = build_ssl_context()

    assert context.minimum_version is ssl.TLSVersion.TLSv1_2
    assert context.maximum_version is ssl.TLSVersion.TLSv1_3
    assert context.verify_mode is ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert context.options & ssl.OP_NO_COMPRESSION


@pytest.mark.parametrize(
    "weak", ["NULL", "EXPORT", "DES", "RC4", "MD5", "SHA1", "PSK"]
)
def test_cipher_policy_excludes_weak_primitives(weak):
    assert f"!{weak}" in CIPHER_SUITE

    negotiable = {c["name"].upper() for c in build_ssl_context().get_ciphers()}
    assert not any(weak in name for name in negotiable)


def test_outbound_image_fetch_requires_https():
    from apis.menu.utils import _image_url_to_base64
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as excinfo:
        _image_url_to_base64("http://example.test/logo.png")

    assert excinfo.value.status_code == 400


def test_loopback_plaintext_is_accepted(anon_client, mocker):
    """The container healthcheck reaches the app this way."""
    mocker.patch("fastapi.Request.client").host = "127.0.0.1"

    response = anon_client.get("http://testserver/healthcheck")

    assert response.status_code == 200


def test_loopback_carve_out_is_withheld_when_forwarded(anon_client, mocker):
    """A plaintext proxy on loopback must be declared, not assumed."""
    mocker.patch("fastapi.Request.client").host = "127.0.0.1"

    response = anon_client.get(
        "http://testserver/healthcheck", headers={"X-Forwarded-For": "203.0.113.9"}
    )

    assert response.status_code == 403
