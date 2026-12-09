"""Central source of security-sensitive random values.

Every bit that matters for security comes from one place, so there is no
call site where a counter, a timestamp or the `random` module could be
mixed in without it being obvious.
"""

import secrets
import uuid

# Explicit sizes rather than numbers scattered across call sites.
TOKEN_BYTES = 32
UUID_BYTES = 16


def new_token() -> str:
    """A URL-safe token for reset codes, CSRF tokens and similar."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def new_uuid4() -> str:
    """A version 4 UUID whose bits come from a CSPRNG.

    Version 4 UUIDs are only as unpredictable as the generator behind them.
    CPython's uuid4() does read os.urandom, but that is an implementation
    detail; drawing the bytes from `secrets` makes the guarantee explicit
    and keeps it true on any runtime.
    """
    return str(uuid.UUID(bytes=secrets.token_bytes(UUID_BYTES), version=4))
