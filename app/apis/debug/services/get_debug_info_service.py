import platform

import psutil
from fastapi import APIRouter, status
from pydantic import BaseModel

router = APIRouter()


class OsInfo(BaseModel):
    system: str
    release: str


class DebugInfo(BaseModel):
    """The complete set of fields this endpoint may ever return.

    FastAPI serialises only what is declared here, so a later change to the
    handler cannot widen the response by accident. That matters more than
    usual on this route: it previously returned dict(os.environ), which is
    every secret handed to the container, alongside sys.path and a listing of
    the working directory.
    """

    os_info: OsInfo
    disk_usage_percent: float
    memory_usage_percent: float


@router.get(
    "/debug",
    response_model=DebugInfo,
    status_code=status.HTTP_200_OK,
)
def get_debug_info_service():
    # Deliberately narrow. platform.node() is the container hostname and
    # platform.version() and processor() identify the kernel build, all of
    # which tell a caller which host to attack and none of which help diagnose
    # this service, so they are left out along with the environment, the
    # working directory and sys.path.
    return DebugInfo(
        os_info=OsInfo(system=platform.system(), release=platform.release()),
        disk_usage_percent=psutil.disk_usage("/").percent,
        memory_usage_percent=psutil.virtual_memory().percent,
    )
