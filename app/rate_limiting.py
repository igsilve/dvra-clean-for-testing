from slowapi import Limiter
from slowapi.util import get_remote_address

# Resource-level throttling: the largest page any list endpoint will return,
# regardless of what the caller asks for, and the page size used when the
# caller does not ask for one.
MAX_PAGE_SIZE = 100
DEFAULT_PAGE_SIZE = 50


def identify_client(request) -> str:
    """Throttling identity for a request.

    IP alone throttles every user behind the same NAT or proxy together, so an
    authenticated caller is keyed by its bearer token and only anonymous traffic
    falls back to the remote address.
    """
    authorization = request.headers.get("authorization", "")
    scheme, _, credentials = authorization.partition(" ")
    if scheme.lower() == "bearer" and credentials:
        return f"token:{credentials}"
    return f"ip:{get_remote_address(request)}"


# A default limit applies API-wide (API-level tier); routes that need stricter
# policies declare their own @limiter.limit (user/operation-level tiers).
limiter = Limiter(
    key_func=identify_client,
    default_limits=["120/minute"],
)
