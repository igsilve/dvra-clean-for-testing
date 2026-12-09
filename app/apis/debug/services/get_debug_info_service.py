import platform

import psutil
from apis.auth.utils import RolesBasedAuthChecker, get_current_user
from db.models import User, UserRole
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from typing_extensions import Annotated

router = APIRouter()


class OsInfo(BaseModel):
    system: str
    release: str


class DebugInfo(BaseModel):
    # An explicit contract: fields not listed here can never be serialised, so a
    # future change to the handler cannot leak new data by accident.
    os_info: OsInfo
    disk_usage_percent: float
    memory_usage_percent: float


@router.get("/debug", response_model=DebugInfo, status_code=status.HTTP_200_OK)
def get_debug_info_service(
    current_user: Annotated[User, Depends(get_current_user)],
    auth=Depends(RolesBasedAuthChecker([UserRole.CHEF])),
):
    # Environment variables, cwd listing and sys.path are never returned.
    return DebugInfo(
        os_info=OsInfo(system=platform.system(), release=platform.release()),
        disk_usage_percent=psutil.disk_usage("/").percent,
        memory_usage_percent=psutil.virtual_memory().percent,
    )
