from apis.auth.utils import RolesBasedAuthChecker, get_current_user
from apis.envelope import ItemsEnvelope
from apis.orders import schemas
from db.models import Order, User, UserRole
from db.session import get_db
from fastapi import APIRouter, Depends, Query, Request
from rate_limiting import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()


@router.get(
    "/delivery/orders",
    response_model=ItemsEnvelope[schemas.Order],
    include_in_schema=False,
)
def get_orders(
    current_user: Annotated[User, Depends(get_current_user)],
    skip: int = Query(0, ge=0),
    # Server-side bound on the record count, so a caller cannot ask for an
    # arbitrarily large page.
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
    # Only the delivery-service principal may read every customer's address
    # and phone number.
    auth=Depends(RolesBasedAuthChecker([UserRole.EMPLOYEE])),
):
    """
    This is a dedicated endpoint for delivery services to integrate with
    the Restaurant. Delivery services can use this endpoint to get a list of
    latest orders with their details.
    """
    orders = (
        db.query(Order)
        .join(User, Order.user_id == User.id)
        # Delivery is a secondary purpose. A subject who has restricted
        # processing keeps their order history, but it stops being handed to
        # a third party.
        .filter(User.processing_restricted.is_(False))
        # date_ordered alone is not unique, so a second key keeps paging stable.
        .order_by(Order.date_ordered.desc(), Order.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return {"items": orders}
