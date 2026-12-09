"""Per-user authentication throttling with exponential backoff.

The rate limit on the token route is keyed by IP or bearer token, which does
not defend a single targeted account: an attacker spreading guesses across
addresses still gets unlimited tries at one username. This tracks failures per
username instead.

State is per-process. Across multiple workers each process enforces its own
backoff, which slows an attacker proportionally; a shared store would be needed
to make the limit exact.
"""

import threading
import time
from dataclasses import dataclass

# Failures tolerated before any delay is imposed.
FREE_ATTEMPTS = 3
BASE_DELAY_SECONDS = 2.0
MAX_DELAY_SECONDS = 300.0


@dataclass
class _AttemptState:
    failed_attempts: int = 0
    next_allowed_at: float = 0.0


_states: dict[str, _AttemptState] = {}
_lock = threading.Lock()


def _backoff_seconds(failed_attempts: int) -> float:
    """Delay after `failed_attempts` consecutive failures."""
    if failed_attempts <= FREE_ATTEMPTS:
        return 0.0
    # Elapsed timing uses a monotonic clock, so a wall-clock adjustment cannot
    # shorten or extend a penalty.
    delay = BASE_DELAY_SECONDS * (2 ** (failed_attempts - FREE_ATTEMPTS - 1))
    return min(delay, MAX_DELAY_SECONDS)


def is_throttled(username: str) -> bool:
    """Whether this username is currently serving a backoff penalty."""
    with _lock:
        state = _states.get(username)
        if state is None:
            return False
        return time.monotonic() < state.next_allowed_at


def record_failure(username: str) -> None:
    with _lock:
        state = _states.setdefault(username, _AttemptState())
        state.failed_attempts += 1
        state.next_allowed_at = time.monotonic() + _backoff_seconds(
            state.failed_attempts
        )


def record_success(username: str) -> None:
    with _lock:
        _states.pop(username, None)


def reset_all() -> None:
    """Clear all tracked state. Intended for tests."""
    with _lock:
        _states.clear()
