from apis.auth.utils import get_current_user
from apis.orders.utils import fetch_order_status_from_delivery_service
from db.models import Order, OrderStatus, User
from db.query_guard import UPDATE, run_query
from db.session import get_db
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()


def _known_status(reported) -> OrderStatus:
    """Map a reported status onto one this application defines.

    Accepts either the member value or its name, since the wire format is the
    third party's choice, and fails closed on anything else rather than
    inventing a status to store and echo back.
    """
    if isinstance(reported, str):
        try:
            return OrderStatus(reported)
        except ValueError:
            pass
        try:
            return OrderStatus[reported]
        except KeyError:
            pass

    raise HTTPException(
        status_code=502, detail="Delivery service returned an unknown status"
    )


class OrderStatusResponse(BaseModel):
    status: str
    order_id: int


@router.get("/orders/status/{order_id}", response_model=OrderStatusResponse)
def get_order_status(
    order_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Session = Depends(get_db),
):
    # Scope the query by owner so a non-owner can never match a row; a
    # post-fetch comparison has already loaded someone else's record.
    db_order = (
        db.query(Order)
        .filter(Order.id == order_id, Order.user_id == current_user.id)
        .first()
    )
    if db_order is None:
        # Same response for "missing" and "not yours": do not leak existence.
        raise HTTPException(status_code=404, detail="Order not found")

    # fetch the order status from a third-party delivery service
    delivery_data = fetch_order_status_from_delivery_service(order_id)

    # The delivery service is a third party, so its answer is untrusted input
    # like any other. Accepted only as a key into the statuses this
    # application defines; anything else is a failed integration, not a new
    # status to store and echo back.
    order_status = _known_status(delivery_data.get("status"))

    run_query(
        db,
        current_user,
        table="orders",
        operation=UPDATE,
        statement="UPDATE orders SET status = :status WHERE id = :order_id",
        # The column is Enum(OrderStatus), which persists member names.
        params={"status": order_status.name, "order_id": order_id},
    )
    db.commit()

    return OrderStatusResponse(order_id=db_order.id, status=order_status.value)
