"""Outbound integrations must authenticate the peer and themselves (T558).

These tests stand up a real TLS server with generated certificates rather
than mocking requests, because the property under test is whether the TLS
handshake actually rejects an untrusted peer -- a mock would assert only that
we passed the arguments we meant to pass.
"""

import datetime
import importlib
import io
import ipaddress
import json
import logging
import os
import ssl
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import HTTPException

from audit import JsonFormatter

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


def _name(common_name):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def _write(path, obj, is_key=False):
    with open(path, "wb") as handle:
        if is_key:
            handle.write(
                obj.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.TraditionalOpenSSL,
                    serialization.NoEncryption(),
                )
            )
        else:
            handle.write(obj.public_bytes(serialization.Encoding.PEM))


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    """A trusted CA, an unrelated CA, and leaf certificates from each."""
    out = tmp_path_factory.mktemp("pki")
    now = datetime.datetime.now(datetime.timezone.utc)

    def authority(common_name):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cert = (
            x509.CertificateBuilder()
            .subject_name(_name(common_name))
            .issuer_name(_name(common_name))
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=30))
            .add_extension(
                x509.BasicConstraints(ca=True, path_length=None), critical=True
            )
            .sign(key, hashes.SHA256())
        )
        return key, cert

    def leaf(common_name, issuer_key, issuer_cert, server=False):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        builder = (
            x509.CertificateBuilder()
            .subject_name(_name(common_name))
            .issuer_name(issuer_cert.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=30))
        )
        if server:
            builder = builder.add_extension(
                x509.SubjectAlternativeName(
                    [
                        x509.DNSName("localhost"),
                        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                    ]
                ),
                critical=False,
            )
        return key, builder.sign(issuer_key, hashes.SHA256())

    trusted_key, trusted_cert = authority("delivery-ca")
    rogue_key, rogue_cert = authority("rogue-ca")
    _write(out / "ca.pem", trusted_cert)

    key, cert = leaf("localhost", trusted_key, trusted_cert, server=True)
    _write(out / "server.key", key, is_key=True)
    _write(out / "server.crt", cert)

    key, cert = leaf("localhost", rogue_key, rogue_cert, server=True)
    _write(out / "rogue-server.key", key, is_key=True)
    _write(out / "rogue-server.crt", cert)

    key, cert = leaf("restaurant-api", trusted_key, trusted_cert)
    _write(out / "client.key", key, is_key=True)
    _write(out / "client.crt", cert)
    return out


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"order_id": 1, "status": "ON_THE_WAY"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def _serve(cert, key, ca=None, versions=None, ciphers=None):
    """Start a TLS server; passing `ca` makes a client certificate mandatory.

    `versions` and `ciphers` restrict what the server will negotiate, which is
    how the T21 tests below make a peer that offers only a protocol or suite
    the policy must refuse.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    if versions is not None:
        context.minimum_version, context.maximum_version = versions
    if ciphers is not None:
        # SECLEVEL=0 so OpenSSL's own policy does not refuse the weak suite
        # before our client gets the chance to. The point is to test this
        # service's policy, not the platform's.
        context.set_ciphers(f"{ciphers}:@SECLEVEL=0")
    context.load_cert_chain(cert, key)
    if ca is not None:
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_verify_locations(ca)
    httpd = HTTPServer(("127.0.0.1", 0), _Handler)
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def _configure(port, ca, cert, key):
    import apis.orders.utils as utils
    from config import settings

    settings.DELIVERY_SERVICE_URL = f"https://localhost:{port}"
    settings.DELIVERY_CA_BUNDLE = str(ca)
    settings.DELIVERY_CLIENT_CERT = str(cert)
    settings.DELIVERY_CLIENT_KEY = str(key)
    return importlib.reload(utils)


@pytest.fixture
def restore_settings():
    from config import settings

    saved = {
        name: getattr(settings, name)
        for name in (
            "DELIVERY_SERVICE_URL",
            "DELIVERY_CA_BUNDLE",
            "DELIVERY_CLIENT_CERT",
            "DELIVERY_CLIENT_KEY",
        )
    }
    yield
    for name, value in saved.items():
        setattr(settings, name, value)
    import apis.orders.utils as utils

    importlib.reload(utils)


def test_mutually_authenticated_call_succeeds(pki, restore_settings):
    """The peer proves its identity and this service proves its own (T558)."""
    # The server demands a client certificate, so success here means both
    # directions of the handshake were authenticated.
    httpd = _serve(pki / "server.crt", pki / "server.key", ca=pki / "ca.pem")
    try:
        utils = _configure(
            httpd.server_address[1], pki / "ca.pem", pki / "client.crt", pki / "client.key"
        )
        assert utils.fetch_order_status_from_delivery_service(1) == {
            "order_id": 1,
            "status": "ON_THE_WAY",
        }
    finally:
        httpd.shutdown()


def test_untrusted_peer_certificate_is_refused_and_logged(pki, restore_settings):
    """A certificate from any other issuer must not be accepted (T558)."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    previous = root.handlers
    previous_level = root.level
    root.handlers = [handler]
    # pytest leaves the root logger at WARNING, which would drop the INFO-level
    # audit event and make this assertion pass for the wrong reason.
    root.setLevel(logging.INFO)

    httpd = _serve(pki / "rogue-server.crt", pki / "rogue-server.key")
    try:
        utils = _configure(
            httpd.server_address[1], pki / "ca.pem", pki / "client.crt", pki / "client.key"
        )
        with pytest.raises(HTTPException) as raised:
            utils.fetch_order_status_from_delivery_service(1)
        assert raised.value.status_code == 502
    finally:
        httpd.shutdown()
        root.handlers = previous
        root.setLevel(previous_level)

    events = [
        json.loads(line)["event"]
        for line in stream.getvalue().strip().splitlines()
        if line.strip()
    ]
    assert "delivery_service_tls_failure" in events


def test_plaintext_endpoint_is_refused(pki, restore_settings):
    """An http base URL would send the client certificate in clear (T558)."""
    from config import settings

    settings.DELIVERY_SERVICE_URL = "http://delivery.internal"
    settings.DELIVERY_CA_BUNDLE = str(pki / "ca.pem")
    settings.DELIVERY_CLIENT_CERT = str(pki / "client.crt")
    settings.DELIVERY_CLIENT_KEY = str(pki / "client.key")
    import apis.orders.utils as utils

    importlib.reload(utils)
    with pytest.raises(RuntimeError, match="must use https"):
        utils.fetch_order_status_from_delivery_service(1)


def test_missing_ca_bundle_is_refused(pki, restore_settings):
    """requests falls back to the system trust store for a bad path (T558)."""
    from config import settings

    settings.DELIVERY_SERVICE_URL = "https://delivery.internal"
    settings.DELIVERY_CA_BUNDLE = str(pki / "does-not-exist.pem")
    settings.DELIVERY_CLIENT_CERT = str(pki / "client.crt")
    settings.DELIVERY_CLIENT_KEY = str(pki / "client.key")
    import apis.orders.utils as utils

    importlib.reload(utils)
    with pytest.raises(RuntimeError, match="DELIVERY_CA_BUNDLE"):
        utils.fetch_order_status_from_delivery_service(1)


@pytest.mark.parametrize(
    "missing",
    ["DELIVERY_SERVICE_URL", "DELIVERY_CA_BUNDLE", "DELIVERY_CLIENT_CERT", "DELIVERY_CLIENT_KEY"],
)
def test_partial_configuration_counts_as_unconfigured(pki, restore_settings, missing):
    """Half-configured mutual TLS must not degrade to one-way TLS (T558)."""
    from config import settings

    settings.DELIVERY_SERVICE_URL = "https://delivery.internal"
    settings.DELIVERY_CA_BUNDLE = str(pki / "ca.pem")
    settings.DELIVERY_CLIENT_CERT = str(pki / "client.crt")
    settings.DELIVERY_CLIENT_KEY = str(pki / "client.key")
    setattr(settings, missing, "")
    assert settings.DELIVERY_SERVICE_CONFIGURED is False


def test_production_refuses_an_unconfigured_integration():
    """Invented data is still data from an unauthenticated peer (T558)."""
    import subprocess
    import sys

    probe = (
        "from fastapi import HTTPException;"
        "from apis.orders.utils import fetch_order_status_from_delivery_service as f;"
        "\ntry:\n f(1); print('ACCEPTED')\n"
        "except HTTPException as e: print('refused', e.status_code)"
    )
    app_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=app_dir,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "ENV": "production",
            "DB_BACKEND": "memory",
            "JWT_SECRET_KEY": "a-real-environment-supplied-key-long-01",
            "POSTGRES_PASSWORD": "real-pg-password-16",
            "DELIVERY_SERVICE_URL": "",
            "DELIVERY_CA_BUNDLE": "",
            "DELIVERY_CLIENT_CERT": "",
            "DELIVERY_CLIENT_KEY": "",
        },
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "refused 503", result.stdout


def test_image_fetch_verifies_tls_and_refuses_plaintext():
    """The other outbound integration is also authenticated (T558)."""
    from apis.menu.utils import ALLOWED_IMAGE_SCHEMES

    assert ALLOWED_IMAGE_SCHEMES == {"https"}

    app_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    with open(os.path.join(app_dir, "apis", "menu", "utils.py")) as handle:
        source = handle.read()
    # Certificate verification on, and no redirect to a host never authorised.
    assert "verify=True" in source
    assert "allow_redirects=False" in source
    assert "verify=False" not in source


# ---------------------------------------------------------------------------
# Transport policy: protocol versions and cipher suites (T21)
# ---------------------------------------------------------------------------
#
# These drive real handshakes against a server pinned to one protocol or one
# suite. Asserting on ssl context attributes proves only that the attribute
# was set; the question T21 actually asks is whether a weak peer gets refused,
# and the only way to know is to offer it one.


@pytest.fixture
def delivery_peer(pki, restore_settings):
    """Call the delivery integration against a server with a given policy."""
    servers = []

    def call(**serve_kwargs):
        httpd = _serve(
            pki / "server.crt",
            pki / "server.key",
            ca=pki / "ca.pem",
            **serve_kwargs,
        )
        servers.append(httpd)
        utils = _configure(
            httpd.server_address[1],
            pki / "ca.pem",
            pki / "client.crt",
            pki / "client.key",
        )
        return utils.fetch_order_status_from_delivery_service(1)

    yield call
    for httpd in servers:
        httpd.shutdown()


def test_a_modern_peer_is_accepted(delivery_peer):
    """Positive control for the refusals below (T21).

    Without this, a bug that broke every outbound call would make the next
    four tests pass while proving nothing about protocol or cipher policy.
    """
    result = delivery_peer(
        versions=(ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_2),
        ciphers="ECDHE-RSA-AES256-GCM-SHA384",
    )
    assert result == {"order_id": 1, "status": "ON_THE_WAY"}


def test_tls13_is_accepted(delivery_peer):
    """The ceiling is 1.3, not 1.2, so the best available is still usable."""
    assert delivery_peer(
        versions=(ssl.TLSVersion.TLSv1_3, ssl.TLSVersion.TLSv1_3)
    ) == {"order_id": 1, "status": "ON_THE_WAY"}


@pytest.mark.parametrize("version", ["TLSv1", "TLSv1_1"])
def test_a_legacy_protocol_peer_is_refused(delivery_peer, version):
    """TLS 1.0 and 1.1 are below the floor and must not negotiate (T21)."""
    pinned = getattr(ssl.TLSVersion, version)
    with pytest.raises(HTTPException) as raised:
        delivery_peer(versions=(pinned, pinned), ciphers="ALL")
    # Surfaced as an authentication failure, which is what a peer that cannot
    # offer an acceptable channel is.
    assert raised.value.status_code == 502


def test_a_non_aead_cipher_peer_is_refused(delivery_peer):
    """A CBC suite with an HMAC-SHA1 tag must not be negotiated (T21).

    This is the suite family behind Lucky13 and the BEAST padding oracles, and
    SHA-1 as a MAC is what the project's cipher guidance rules out by name.
    """
    with pytest.raises(HTTPException) as raised:
        delivery_peer(
            versions=(ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_2),
            ciphers="ECDHE-RSA-AES128-SHA",
        )
    assert raised.value.status_code == 502


def test_a_peer_without_forward_secrecy_is_refused(delivery_peer):
    """Static RSA key exchange is refused even though the suite is AEAD (T21).

    AES256-GCM-SHA384 encrypts perfectly well, but the session key is sealed
    to the server's long-term key, so one day's stolen key decrypts every
    conversation ever recorded. Ephemeral key exchange is what prevents that,
    which is why the policy names ECDHE and DHE rather than just banning weak
    ciphers.
    """
    with pytest.raises(HTTPException) as raised:
        delivery_peer(
            versions=(ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_2),
            ciphers="AES256-GCM-SHA384",
        )
    assert raised.value.status_code == 502
