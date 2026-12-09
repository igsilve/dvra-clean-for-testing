"""The central outbound layer, tested directly.

Every server-side fetch routes through these helpers, so they are worth
asserting on their own rather than only through the two callers.
"""

import ast
import pathlib

import pytest
from fastapi import HTTPException
from outbound import (
    OutboundTargetRejected,
    assert_allowed_target,
    assert_content_type,
    assert_expected_status,
    assert_resolves_publicly,
    read_capped,
)

APP_DIR = pathlib.Path(__file__).resolve().parents[2]

ALLOWED = {"cdn.restaurant.example"}

# One address from each range that is reachable from inside a container and
# must never be the destination of a request a caller influenced.
NON_PUBLIC_ADDRESSES = [
    "127.0.0.1",
    "10.0.0.5",
    "172.16.0.5",
    "192.168.1.1",
    "169.254.169.254",  # cloud instance metadata
    "0.0.0.0",
    "224.0.0.1",
    "100.64.0.1",  # carrier-grade NAT
]

REJECTED_SCHEMES = [
    "http://cdn.restaurant.example/x",
    "file:///etc/passwd",
    "gopher://cdn.restaurant.example/_x",
    "ftp://cdn.restaurant.example/x",
    "//cdn.restaurant.example/x",
]


class _FakeRaw:
    def __init__(self, body):
        self._body = body

    def read(self, size, decode_content=True):
        return self._body[:size]


class _FakeResponse:
    def __init__(self, body=b"", status_code=200, headers=None):
        self.status_code = status_code
        self.headers = headers or {}
        self.raw = _FakeRaw(body)


@pytest.mark.parametrize("address", NON_PUBLIC_ADDRESSES)
def test_a_host_resolving_internally_is_rejected(mocker, address):
    mocker.patch(
        "outbound.socket.getaddrinfo",
        return_value=[(2, 1, 6, "", (address, 443))],
    )

    with pytest.raises(OutboundTargetRejected):
        assert_resolves_publicly("cdn.restaurant.example")


def test_a_host_resolving_to_several_addresses_is_rejected_if_any_is_internal(
    mocker,
):
    """One public answer does not excuse a private one; the client may use
    either."""
    mocker.patch(
        "outbound.socket.getaddrinfo",
        return_value=[
            (2, 1, 6, "", ("93.184.216.34", 443)),
            (2, 1, 6, "", ("127.0.0.1", 443)),
        ],
    )

    with pytest.raises(OutboundTargetRejected):
        assert_resolves_publicly("cdn.restaurant.example")


def test_a_host_that_does_not_resolve_is_rejected(mocker):
    import socket as socket_module

    mocker.patch("outbound.socket.getaddrinfo", side_effect=socket_module.gaierror)

    with pytest.raises(OutboundTargetRejected):
        assert_resolves_publicly("nowhere.invalid")


def test_a_public_host_is_accepted(mocker):
    mocker.patch(
        "outbound.socket.getaddrinfo",
        return_value=[(2, 1, 6, "", ("93.184.216.34", 443))],
    )

    assert_resolves_publicly("cdn.restaurant.example")


@pytest.mark.parametrize("url", REJECTED_SCHEMES)
def test_only_https_is_permitted(url):
    with pytest.raises(OutboundTargetRejected):
        assert_allowed_target(url, ALLOWED)


def test_a_host_off_the_allowlist_is_rejected():
    with pytest.raises(OutboundTargetRejected):
        assert_allowed_target("https://attacker.example/x", ALLOWED)


def test_a_non_default_port_is_rejected(mocker):
    mocker.patch(
        "outbound.socket.getaddrinfo",
        return_value=[(2, 1, 6, "", ("93.184.216.34", 443))],
    )

    with pytest.raises(OutboundTargetRejected):
        assert_allowed_target("https://cdn.restaurant.example:8091/x", ALLOWED)


def test_the_rejection_message_does_not_say_why():
    """Distinguishing 'not allowed' from 'resolved internally' would make the
    error a network scanner."""
    with pytest.raises(OutboundTargetRejected) as off_list:
        assert_allowed_target("https://attacker.example/x", ALLOWED)

    with pytest.raises(OutboundTargetRejected) as bad_scheme:
        assert_allowed_target("http://cdn.restaurant.example/x", ALLOWED)

    assert off_list.value.detail == bad_scheme.value.detail
    assert off_list.value.status_code == 400


@pytest.mark.parametrize("status_code", [301, 302, 303, 307, 308, 204])
def test_only_200_is_accepted(status_code):
    """raise_for_status lets 3xx through, so the redirect body would
    otherwise be consumed as content."""
    with pytest.raises(HTTPException) as rejection:
        assert_expected_status(_FakeResponse(status_code=status_code), "https://x/")

    assert rejection.value.status_code == 502


def test_an_unexpected_content_type_is_rejected():
    response = _FakeResponse(headers={"Content-Type": "text/html; charset=utf-8"})

    with pytest.raises(HTTPException) as rejection:
        assert_content_type(response, ("image/",))

    assert rejection.value.status_code == 502


def test_a_missing_content_type_is_rejected():
    with pytest.raises(HTTPException):
        assert_content_type(_FakeResponse(), ("image/",))


def test_an_expected_content_type_is_accepted():
    response = _FakeResponse(headers={"Content-Type": "image/png"})

    assert_content_type(response, ("image/",))


def test_a_declared_oversize_length_is_rejected_before_reading():
    response = _FakeResponse(b"x", headers={"Content-Length": "9999999"})

    with pytest.raises(HTTPException) as rejection:
        read_capped(response, 1024)

    assert rejection.value.status_code == 413


def test_an_undeclared_oversize_body_is_rejected_while_reading():
    """A chunked or lying response carries no honest length."""
    response = _FakeResponse(b"x" * 5000)

    with pytest.raises(HTTPException) as rejection:
        read_capped(response, 1024)

    assert rejection.value.status_code == 413


def test_a_body_within_the_cap_is_returned():
    response = _FakeResponse(b"small")

    assert read_capped(response, 1024) == b"small"


def test_every_outbound_call_goes_through_the_central_layer():
    """A caller that reimplements these checks is the one that forgets one."""
    offenders = []
    for path in APP_DIR.rglob("*.py"):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        if path.name in ("outbound.py", "tls_policy.py"):
            continue

        source = path.read_text()
        tree = ast.parse(source)
        makes_request = any(
            isinstance(node, ast.Call)
            and ast.unparse(node.func).endswith(("_session.get", "requests.get"))
            for node in ast.walk(tree)
        )
        if makes_request and "from outbound import" not in source:
            offenders.append(path.name)

    assert offenders == []


def test_no_caller_reimplements_address_validation():
    """getaddrinfo outside the central layer means a second, divergent copy."""
    offenders = []
    for path in APP_DIR.rglob("*.py"):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        if path.name == "outbound.py":
            continue
        if "getaddrinfo" in path.read_text():
            offenders.append(path.name)

    assert offenders == []
