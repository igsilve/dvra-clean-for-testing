"""The one place outbound HTTP destinations and responses are checked.

Every server-side fetch in this application goes through these helpers. That
is the point: the checks were previously local to the module that happened
to need them, so a second caller had to remember to repeat them, and the
caller that forgets is the one that becomes the forgery.

A request made from inside the trust boundary reaches whatever the container
can reach, and in this application the response body is handed back to the
caller, so the destination is decided server-side and the response is bounded
before it is parsed.
"""

import ipaddress
import logging
import socket
from urllib.parse import urlparse

from fastapi import HTTPException, status

logger = logging.getLogger(__name__)

ALLOWED_SCHEMES = {"https"}
ALLOWED_PORTS = {443}


class OutboundTargetRejected(HTTPException):
    """A destination that must not be contacted.

    The message is deliberately uniform: telling a caller whether a host was
    off the allowlist, failed to resolve, or resolved internally turns the
    error into a network scanner.
    """

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Destination not allowed",
        )


def assert_resolves_publicly(hostname: str) -> None:
    """Reject a host resolving anywhere inside the network.

    An allowlist constrains which names may be used; the resolved address is
    what decides where the connection goes, so an allowlisted name pointed at
    169.254.169.254 or 127.0.0.1 is still refused.
    """
    try:
        resolved = socket.getaddrinfo(hostname, 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        logger.warning("outbound host did not resolve: %s", hostname)
        raise OutboundTargetRejected()

    if not resolved:
        raise OutboundTargetRejected()

    for *_, sockaddr in resolved:
        address = ipaddress.ip_address(sockaddr[0])
        if not address.is_global or address.is_multicast:
            # Covers loopback, private ranges, link-local - where cloud
            # instance metadata lives - reserved space, and anything else
            # not routable on the public internet.
            logger.warning(
                "outbound host resolved to a non-public address: %s -> %s",
                hostname,
                address,
            )
            raise OutboundTargetRejected()


def assert_allowed_target(url: str, allowed_hosts) -> None:
    """Validate a destination before any connection is attempted."""
    parsed = urlparse(url)

    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        logger.warning("outbound scheme is not permitted: %s", parsed.scheme)
        raise OutboundTargetRejected()

    hostname = (parsed.hostname or "").lower()
    if hostname not in {host.lower() for host in allowed_hosts}:
        logger.warning("outbound host is not on the allowlist: %s", hostname)
        raise OutboundTargetRejected()

    if parsed.port is not None and parsed.port not in ALLOWED_PORTS:
        logger.warning("outbound port is not permitted: %s", parsed.port)
        raise OutboundTargetRejected()

    assert_resolves_publicly(hostname)


def assert_expected_status(response, url: str) -> None:
    """Accept only 200.

    raise_for_status() lets 3xx through, so with redirects disabled the
    redirect's own body would otherwise be consumed as if it were the content.
    """
    if response.status_code != 200:
        logger.warning(
            "outbound host answered %s rather than content: %s",
            response.status_code,
            url,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream request failed",
        )


def assert_content_type(response, expected_prefixes) -> None:
    """Refuse a body that is not the kind of thing that was asked for."""
    declared = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
    if not any(declared.startswith(prefix) for prefix in expected_prefixes):
        logger.warning("upstream returned unexpected content type: %s", declared)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream request failed",
        )


def read_capped(response, max_bytes: int) -> bytes:
    """Read at most max_bytes, declared length or not.

    Content-Length is only an early rejection: a chunked or lying response
    carries no honest length, so the ceiling is enforced while streaming.
    """
    declared = int(response.headers.get("Content-Length") or 0)
    if declared > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Upstream response too large",
        )

    body = response.raw.read(max_bytes + 1, decode_content=True)
    if len(body) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Upstream response too large",
        )

    return body
