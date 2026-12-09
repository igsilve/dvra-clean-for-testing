from apis.auth.utils import get_current_user
from apis.orders.utils import fetch_order_status_from_delivery_service
from db.models import Order, OrderStatus, User
from db.session import get_db
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()


class OrderStatusResponse(BaseModel):
    status: str
    order_id: int


def _resolve_delivery_status(raw_status: object) -> OrderStatus:
    """Map a delivery-service status onto the OrderStatus enum.

    The upstream service reports enum member names ("ON_THE_WAY") while the
    column stores enum values ("OnTheWay"), so both spellings are accepted.
    Anything else is rejected rather than reaching the database.
    """
    if isinstance(raw_status, OrderStatus):
        return raw_status
    if isinstance(raw_status, str):
        try:
            return OrderStatus[raw_status]
        except KeyError:
            pass
        try:
            return OrderStatus(raw_status)
        except ValueError:
            pass
    raise HTTPException(status_code=502, detail="Unrecognised delivery status")


@router.get("/orders/status/{order_id}", response_model=OrderStatusResponse)
def get_order_status(
    order_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Session = Depends(get_db),
):
    db_order = db.query(Order).filter(Order.id == order_id).first()
    if db_order is None:
        raise HTTPException(status_code=404, detail="Order not found")

    if db_order.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Order not found")

    # fetch the order status from a third-party delivery service
    delivery_data = fetch_order_status_from_delivery_service(order_id)
    status_value = _resolve_delivery_status(delivery_data.get("status"))

    # Let the ORM build the statement so the status and id are bound parameters
    # rather than interpolated SQL text.
    db.query(Order).filter(Order.id == db_order.id).update(
        {Order.status: status_value}, synchronize_session=False
    )
    db.commit()

    return OrderStatusResponse(
        order_id=db_order.id,
        status=delivery_data["status"],
    )
