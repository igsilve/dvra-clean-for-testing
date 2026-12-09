from enum import Enum
from typing import List, Optional

from apis.auth.personal_data import PHONE_PATTERN
from apis.strict import StrictModel
from pydantic import BaseModel, Field, constr


class OrderStatus(str, Enum):
    PENDING = "Pending"
    PREPARING = "Preparing"
    ON_THE_WAY = "OnTheWay"
    DELIVERED = "Delivered"
    CANCELLED = "Cancelled"


class OrderItem(StrictModel):
    menu_item_id: int = Field(ge=1)
    # Bounded on both ends: zero or a negative quantity would subtract from
    # the total, and an unbounded one is a cheap way to exhaust memory.
    quantity: int = Field(ge=1, le=100)


class OrderBase(StrictModel):
    delivery_address: constr(min_length=1, max_length=300)
    # The same E.164 rule the profile routes enforce, so an order cannot
    # store a number the profile would reject.
    phone_number: constr(pattern=PHONE_PATTERN)


class OrderCreate(OrderBase):
    # Capped so one request cannot enqueue an unbounded amount of work.
    items: List[OrderItem] = Field(default_factory=list, max_length=50)
    coupon_id: Optional[int] = Field(default=None, ge=1)


class Order(BaseModel):
    """Response shape, deliberately not inheriting the write constraints.

    Reusing the request model here would apply the write-side rules to data
    already stored, so a row that predates them could no longer be read back.
    """

    id: int
    user_id: int
    delivery_address: str
    phone_number: str
    items: List[OrderItem] = []
    status: OrderStatus
    final_price: float

    class Config:
        from_attributes = True
