from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()


class HealthStatus(BaseModel):
    ok: bool


@router.get("/healthcheck", response_model=HealthStatus)
def healthcheck():
    return HealthStatus(ok=True)
