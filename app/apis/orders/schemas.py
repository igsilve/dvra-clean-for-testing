from enum import Enum
from typing import List, Optional

from pydantic import BaseModel


class OrderStatus(str, Enum):
    PENDING = "Pending"
    PREPARING = "Preparing"
    ON_THE_WAY = "OnTheWay"
    DELIVERED = "Delivered"
    CANCELLED = "Cancelled"


class OrderItem(BaseModel):
    menu_item_id: int
    quantity: int


class OrderBase(BaseModel):
    delivery_address: str
    phone_number: str


class OrderCreate(OrderBase):
    items: List[OrderItem] = []
    coupon_id: Optional[int] = None


class Order(OrderBase):
    id: int
    user_id: int
    items: List[OrderItem] = []
    status: OrderStatus
    final_price: float

    class Config:
        from_attributes = True


class DeliveryOrder(BaseModel):
    """Minimised projection for the delivery integration.

    A courier needs the drop-off details and nothing else, so the internal
    user id and the order value are not exposed on this route.
    """

    id: int
    delivery_address: str
    phone_number: str
    items: List[OrderItem] = []
    status: OrderStatus

    class Config:
        from_attributes = True
