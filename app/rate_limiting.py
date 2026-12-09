from config import ENV, ENVIRONMENT
from slowapi import Limiter
from slowapi.util import get_remote_address

# Limits for credential-handling routes, kept here so they are reviewable in
# one place rather than scattered across decorators.
LOGIN_LIMIT = "10/minute"
REGISTER_LIMIT = "5/hour"
RESET_REQUEST_LIMIT = "3/hour"
RESET_SUBMIT_LIMIT = "5/hour"

# Under test every request arrives from the same client address, so leaving the
# limiter active would make results depend on test ordering.
limiter = Limiter(
    key_func=get_remote_address,
    enabled=ENVIRONMENT is not ENV.TESTING,
)
