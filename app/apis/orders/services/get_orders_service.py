from apis.auth.utils import RolesBasedAuthChecker, get_current_user
from apis.envelope import ItemsEnvelope
from apis.orders import schemas
from db.models import Order, User, UserRole
from db.session import get_db
from fastapi import APIRouter, Depends, Query
from rate_limiting import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()


@router.get("/orders", response_model=ItemsEnvelope[schemas.Order])
def get_orders(
    current_user: Annotated[User, Depends(get_current_user)],
    skip: int = Query(0, ge=0),
    # Server-side bound on the record count, so a caller cannot ask for an
    # arbitrarily large page.
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
    auth=Depends(RolesBasedAuthChecker([UserRole.CUSTOMER])),
):
    orders = (
        db.query(Order)
        .filter(Order.user_id == current_user.id)
        # Deterministic order so pages do not overlap or skip rows.
        .order_by(Order.id)
        .offset(skip)
        .limit(limit)
        .all()
    )
    return {"items": orders}
