from apis.admin.service import router as admin_router
from apis.auth.service import router as auth_router
from apis.auth.utils import RolesBasedAuthChecker
from apis.debug.service import router as debug_router
from apis.healthcheck.service import router as healthcheck_router
from apis.menu.service import router as menu_router
from apis.orders.service import router as orders_router
from apis.referrals.service import router as referrals_router
from apis.users.service import router as users_router
from config import ENV, ENVIRONMENT
from db.models import UserRole
from fastapi import APIRouter, Depends

api_router = APIRouter()
api_router.include_router(healthcheck_router, prefix="", tags=["healthcheck"])

# The debug router discloses the process environment, so it is not mounted in
# production at all, and requires a Chef credential everywhere else.
if ENVIRONMENT is not ENV.PRODUCTION:
    api_router.include_router(
        debug_router,
        prefix="",
        tags=["debug"],
        include_in_schema=False,
        dependencies=[Depends(RolesBasedAuthChecker([UserRole.CHEF]))],
    )

api_router.include_router(menu_router, prefix="", tags=["menu"])
api_router.include_router(orders_router, prefix="", tags=["orders"])
api_router.include_router(auth_router, prefix="", tags=["auth"])
api_router.include_router(admin_router, prefix="", tags=["admin"])
api_router.include_router(users_router, prefix="", tags=["users"])
api_router.include_router(referrals_router, prefix="", tags=["referrals"])
