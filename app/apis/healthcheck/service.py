from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()


class HealthStatus(BaseModel):
    ok: bool


@router.get("/healthcheck", response_model=HealthStatus)
def healthcheck():
    """Liveness only.

    This used to advertise the interpreter and framework versions in an
    X-Powered-By header, which tells an attacker which advisories to try and
    gives a caller nothing. The response body is deliberately a constant: a
    health probe should not disclose build, version or dependency detail.
    The response model keeps it that way, since a field added to the handler
    is not serialised unless it is also declared above.
    """
    return HealthStatus(ok=True)
