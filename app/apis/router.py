from apis.admin.service import router as admin_router
from apis.auth.service import router as auth_router
from apis.auth.utils import get_current_user
from apis.debug.service import router as debug_router
from apis.healthcheck.service import router as healthcheck_router
from apis.menu.service import router as menu_router
from apis.orders.service import router as orders_router
from apis.referrals.service import router as referrals_router
from apis.users.service import router as users_router
from config import settings
from csrf import require_csrf
from fastapi import APIRouter, Depends

# Applied once at the router level so every state-changing route is validated,
# rather than relying on each handler to remember.
api_router = APIRouter(dependencies=[Depends(require_csrf)])
api_router.include_router(healthcheck_router, prefix="", tags=["healthcheck"])

# Process detail has no place in a production deployment, so the router is not
# mounted at all rather than relying on the role check alone - an unmounted
# route cannot be reached by a dependency override, a mounted sub-application
# or a later change to the guard. Off unless switched on deliberately, since
# being outside production is not on its own a reason to expose it.
if settings.ENABLE_DEBUG_ENDPOINTS:
    api_router.include_router(
        debug_router, prefix="", tags=["debug"], include_in_schema=False
    )

api_router.include_router(menu_router, prefix="", tags=["menu"])
# Default-deny for the whole orders router; individual routes add role checks
# on top. Without this a new route is reachable unauthenticated by omission.
api_router.include_router(
    orders_router,
    prefix="",
    tags=["orders"],
    dependencies=[Depends(get_current_user)],
)
api_router.include_router(auth_router, prefix="", tags=["auth"])
api_router.include_router(admin_router, prefix="", tags=["admin"])
api_router.include_router(users_router, prefix="", tags=["users"])
api_router.include_router(referrals_router, prefix="", tags=["referrals"])
