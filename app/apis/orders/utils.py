import json
import logging

import requests
from config import settings
from fastapi import HTTPException, status
from outbound import assert_content_type, read_capped
from tls_policy import TLSPolicyAdapter

logger = logging.getLogger(__name__)

# The status payload is a handful of fields. Anything approaching this size
# is a compromised or malfunctioning upstream, not an order status.
MAX_DELIVERY_RESPONSE_BYTES = 64 * 1024

# Shared session so the pinned TLS floor and cipher list apply to the
# integration rather than whatever the platform happens to default to.
_session = requests.Session()
_session.mount(
    "https://", TLSPolicyAdapter(ca_bundle=settings.DELIVERY_CA_BUNDLE or None)
)


def _delivery_service_config() -> tuple[str, str, tuple[str, str]]:
    """Return (base_url, ca_bundle, client_credential) or fail closed.

    An unauthenticated call is never made: if the peer cannot be verified and
    this service cannot prove its own identity, the integration is unavailable.
    """
    base_url = settings.DELIVERY_SERVICE_URL
    ca_bundle = settings.DELIVERY_CA_BUNDLE
    client_cert = settings.DELIVERY_CLIENT_CERT
    client_key = settings.DELIVERY_CLIENT_KEY

    missing = [
        name
        for name, value in (
            ("DELIVERY_SERVICE_URL", base_url),
            ("DELIVERY_CA_BUNDLE", ca_bundle),
            ("DELIVERY_CLIENT_CERT", client_cert),
            ("DELIVERY_CLIENT_KEY", client_key),
        )
        if not value
    ]
    if missing:
        logger.error("delivery service integration not configured: %s", missing)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Delivery service unavailable",
        )

    if not base_url.startswith("https://"):
        logger.error("delivery service endpoint is not https")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Delivery service unavailable",
        )

    return base_url, ca_bundle, (client_cert, client_key)


def fetch_order_status_from_delivery_service(order_id: int) -> dict:
    base_url, ca_bundle, client_credential = _delivery_service_config()

    try:
        response = _session.get(
            # Operation-based rather than URL-based: the destination comes
            # from configuration and the only caller-influenced part is the
            # order id, coerced to an integer before it reaches the path.
            f"{base_url}/api/orders/{int(order_id)}",
            # Mutual TLS: we verify the peer against a pinned CA and present our
            # own certificate so the peer can authenticate us.
            verify=ca_bundle,
            cert=client_credential,
            timeout=(3.05, 10),
            # A redirect could send our client certificate to a different host.
            allow_redirects=False,
            # Streamed so the body is bounded before it is read, rather than
            # buffered in full and measured afterwards.
            stream=True,
        )
        response.raise_for_status()
    except requests.exceptions.SSLError:
        logger.exception("delivery service presented an untrusted certificate")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Delivery service unavailable",
        )
    except requests.RequestException:
        logger.exception("delivery service request failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Delivery service unavailable",
        )

    assert_content_type(response, ("application/json",))
    body = read_capped(response, MAX_DELIVERY_RESPONSE_BYTES)

    try:
        payload = json.loads(body)
    except ValueError:
        logger.warning("delivery service returned a body that is not JSON")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Delivery service unavailable",
        )

    if not isinstance(payload, dict):
        # The caller indexes this by key; a list or scalar would raise
        # somewhere less obvious.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Delivery service unavailable",
        )

    # Only the field this integration exists to read is passed on. The rest
    # of the upstream body never reaches the caller.
    return {"status": payload.get("status")}
