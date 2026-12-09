from pathlib import Path
from urllib.parse import urlparse

import requests
import tls_policy
from audit import audit
from config import ENV, ENVIRONMENT, settings
from fastapi import HTTPException

# Connect and read timeouts. An integration with no timeout ties up a worker
# for as long as the peer cares to keep the socket open.
DELIVERY_TIMEOUT = (3.05, 10)

# The stub payload used when no delivery service is configured. Only ever
# returned outside production; see _unconfigured() below.
_STUB_RESPONSE = {
    "status": "ON_THE_WAY",
    "delivery_notes": "Your order is on the way!",
}


def _delivery_endpoint(order_id: int) -> str:
    """Build and check the outbound URL.

    The base comes from configuration, and the scheme is re-checked here
    rather than trusted: a misconfigured http:// base would send the client
    certificate and the response over plaintext.
    """
    base = settings.DELIVERY_SERVICE_URL.rstrip("/")
    parsed = urlparse(base)
    if parsed.scheme != "https":
        raise RuntimeError(
            "DELIVERY_SERVICE_URL must use https; refusing to call "
            f"{parsed.scheme or 'a schemeless URL'}"
        )
    if not parsed.hostname:
        raise RuntimeError("DELIVERY_SERVICE_URL has no host")
    # int() so a caller-supplied value cannot add path segments or a query.
    return f"{base}/api/orders/{int(order_id)}"


def _client_credentials() -> tuple[str, tuple[str, str]]:
    """Resolve the CA bundle and client key pair, failing if absent.

    requests silently falls back to the system trust store when `verify` names
    a path that does not exist, which would drop the pinning this integration
    depends on, so the files are checked up front.
    """
    ca_bundle = settings.DELIVERY_CA_BUNDLE
    client_cert = settings.DELIVERY_CLIENT_CERT
    client_key = settings.DELIVERY_CLIENT_KEY
    for label, path in (
        ("DELIVERY_CA_BUNDLE", ca_bundle),
        ("DELIVERY_CLIENT_CERT", client_cert),
        ("DELIVERY_CLIENT_KEY", client_key),
    ):
        if not Path(path).is_file():
            raise RuntimeError(f"{label} does not point at a readable file: {path}")
    return ca_bundle, (client_cert, client_key)


def _unconfigured(order_id: int) -> dict:
    """Behaviour when no delivery service is configured.

    Production refuses: returning invented data would mean accepting delivery
    status from no authenticated peer at all. Outside production the stub is
    returned so the feature remains exercisable without a real peer.
    """
    if ENVIRONMENT is ENV.PRODUCTION:
        audit("delivery_service_unconfigured", order_id=order_id)
        raise HTTPException(
            status_code=503,
            detail="Delivery service integration is not configured",
        )
    return {"order_id": order_id, **_STUB_RESPONSE}


def fetch_order_status_from_delivery_service(order_id: int) -> dict:
    """Fetch one order's status from the delivery service over mutual TLS."""
    if not settings.DELIVERY_SERVICE_CONFIGURED:
        return _unconfigured(order_id)

    url = _delivery_endpoint(order_id)
    ca_bundle, client_cert = _client_credentials()

    # The session pins the protocol floor and the cipher suites (T21), which
    # verification alone does not: verification establishes who the peer is,
    # not how weak a channel we would accept to it.
    client = tls_policy.session(ca_bundle=ca_bundle, client_cert=client_cert)

    try:
        response = client.get(
            url,
            # Passed again per-request, not left to the session's context
            # alone. requests copies `verify` and `cert` onto the urllib3
            # connection, and urllib3 then loads them into whatever context it
            # was handed -- so omitting them here would let requests default
            # `verify=True` add the certifi bundle alongside the pinned CA and
            # quietly widen who may vouch for this peer.
            verify=ca_bundle,
            cert=client_cert,
            timeout=DELIVERY_TIMEOUT,
            # A redirect would move the request to a host this configuration
            # never authorised, after the handshake has already happened.
            allow_redirects=False,
        )
    except requests.exceptions.SSLError as exc:
        # The peer could not prove its identity. Logged as its own event: this
        # is the signature of an interception attempt, not a transient fault.
        audit(
            "delivery_service_tls_failure",
            order_id=order_id,
            host=urlparse(url).hostname,
            reason=type(exc).__name__,
        )
        raise HTTPException(
            status_code=502, detail="Delivery service could not be authenticated"
        ) from exc
    except requests.exceptions.RequestException as exc:
        audit(
            "delivery_service_unreachable",
            order_id=order_id,
            reason=type(exc).__name__,
        )
        raise HTTPException(
            status_code=502, detail="Delivery service unavailable"
        ) from exc

    if response.status_code >= 400:
        audit(
            "delivery_service_error",
            order_id=order_id,
            status=response.status_code,
        )
        raise HTTPException(status_code=502, detail="Delivery service error")

    try:
        payload = response.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=502, detail="Delivery service returned a malformed response"
        ) from exc

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=502, detail="Delivery service returned a malformed response"
        )
    return payload
