"""Authorization enforced inside business functions, not only at the route.

A route guard protects one call path. Enforcing again here means a background
job, CLI command or internal helper that reaches the same function is still
subject to the check.

The caller is always a server-derived `User` loaded from a verified token;
nothing here reads a role from request data.
"""

import hmac
import ipaddress

from audit import audit_event
from config import settings
from db.models import User, UserRole
from fastapi import HTTPException, Request, status

MANAGEMENT_ROLES = (UserRole.EMPLOYEE, UserRole.CHEF)

BREAK_GLASS_HEADER = "X-Admin-Recovery-Token"


def require_roles(caller: User, allowed_roles) -> None:
    """Deny by default: anything that is not an allowed role is rejected."""
    if caller is None or caller.role not in allowed_roles:
        audit_event(
            "authorization_denied",
            reason="role_not_permitted",
            user_id=getattr(caller, "id", None),
            role=str(getattr(caller, "role", None)),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Unauthorized",
        )


def _client_address(request: Request):
    """The transport peer, ignoring any client-supplied forwarding header.

    A header the caller can set is not evidence of where a request came
    from, so only the peer address counts here.
    """
    if request.client is None:
        return None
    try:
        return ipaddress.ip_address(request.client.host)
    except ValueError:
        return None


def require_trusted_network(request: Request) -> None:
    """Administrative surfaces answer only to explicitly trusted networks."""
    address = _client_address(request)
    if address is None:
        audit_event("authorization_denied", reason="peer_address_unavailable")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden",
        )

    for network in settings.ADMIN_TRUSTED_NETWORKS:
        if address in ipaddress.ip_network(network, strict=False):
            return

    audit_event(
        "authorization_denied",
        reason="untrusted_network",
        peer=str(address),
    )
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


def require_break_glass_secret(request: Request) -> None:
    """Second-level authentication for the account-recovery path.

    Demanding the chef's own credential to reset the chef password would be
    circular, so recovery is gated on a separate operator-held secret. With
    no secret configured the path is closed outright rather than falling
    back to the network check on its own.
    """
    expected = settings.ADMIN_BREAK_GLASS_TOKEN
    if not expected:
        audit_event("authorization_denied", reason="break_glass_not_configured")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrative recovery is not enabled",
        )

    presented = request.headers.get(BREAK_GLASS_HEADER, "")
    if not hmac.compare_digest(presented, expected):
        # Use of the recovery path is itself worth recording, successful or
        # not: it is the one route that bypasses normal authentication.
        audit_event("authorization_denied", reason="break_glass_secret_mismatch")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden",
        )

    audit_event("break_glass_accepted")
