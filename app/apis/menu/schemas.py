from typing import Optional

from apis.strict import OptionalUserText, StrictModel, UserText
from pydantic import BaseModel, Field, constr


class MenuItemCreate(StrictModel):
    name: constr(min_length=1, max_length=120)
    # Bounded and non-negative: price reaches the order total calculation, so
    # a negative value would credit the customer.
    price: float = Field(ge=0, le=100_000)
    category: constr(min_length=1, max_length=60)
    image_url: Optional[constr(max_length=2048)] = None
    description: Optional[constr(max_length=1000)] = None


class MenuItem(BaseModel):
    id: int
    name: UserText
    price: float
    category: UserText
    description: OptionalUserText = None
    image_base64: Optional[str] = None
