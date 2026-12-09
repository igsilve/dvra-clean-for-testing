import datetime
import enum

from db.base import Base
from field_encryption import EncryptedString, blind_index
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    event,
    String,
    Text,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import false as sa_false


class UserRole(str, enum.Enum):
    CHEF = "Chef"
    EMPLOYEE = "Employee"
    CUSTOMER = "Customer"


class OrderStatus(str, enum.Enum):
    PENDING = "Pending"
    PREPARING = "Preparing"
    ON_THE_WAY = "OnTheWay"
    DELIVERED = "Delivered"
    CANCELLED = "Cancelled"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True)
    password = Column(String)
    role = Column(Enum(UserRole), default=UserRole.CUSTOMER)
    # Encrypted at rest alongside the phone number: a name is identifying
    # on its own, and leaving it readable undoes the point of protecting
    # the number next to it.
    first_name = Column(EncryptedString)
    last_name = Column(EncryptedString)
    # Encrypted at rest. Equality lookups and the uniqueness constraint move
    # to the keyed blind index below, since Fernet ciphertext differs on
    # every write and cannot be matched directly.
    phone_number = Column(EncryptedString, nullable=True)
    phone_number_index = Column(String, unique=True, index=True, nullable=True)
    # A number the subject typed is asserted, not confirmed. Cleared whenever
    # the number changes so a stale confirmation is never carried forward.
    phone_number_verified = Column(
        Boolean, nullable=False, default=False, server_default=sa_false()
    )
    reset_password_code = Column(String, nullable=True)
    reset_password_code_expiry_date = Column(DateTime, nullable=True)
    referral_code = Column(String, unique=True, index=True, nullable=True)
    # Bumped whenever the password changes; tokens carrying an older value are
    # rejected, which logs out sessions that existed before the reset.
    token_version = Column(Integer, nullable=False, default=0, server_default="0")

    # Evidence that collection was agreed to. Consent defaults to false and is
    # never inferred from a missing field; the notice version is recorded so a
    # later change to the notice can be detected and re-consent requested.
    consent_to_processing = Column(
        Boolean, nullable=False, default=False, server_default=sa_false()
    )
    consent_granted_at = Column(DateTime, nullable=True)
    privacy_notice_version = Column(String, nullable=True)
    consent_withdrawn_at = Column(DateTime, nullable=True)
    # Set when the subject has asked that their data stop being processed.
    # Indexed because secondary-purpose queries filter on it on every call.
    processing_restricted = Column(
        Boolean, nullable=False, default=False, server_default=sa_false(), index=True
    )
    processing_restricted_at = Column(DateTime, nullable=True)
    processing_restriction_reason = Column(String, nullable=True)

    orders = relationship("Order", back_populates="user")


class MenuItem(Base):
    __tablename__ = "menu_items"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, index=True)
    description = Column(String)
    price = Column(Float)
    category = Column(String)
    image_base64 = Column(Text)  # Base64-encoded images

    order_items = relationship("OrderItem", back_populates="menu_item")


class Order(Base):
    __tablename__ = "orders"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    date_ordered = Column(DateTime, default=datetime.datetime.utcnow)
    status = Column(Enum(OrderStatus), default=OrderStatus.PENDING)
    delivery_address = Column(EncryptedString)
    phone_number = Column(EncryptedString)
    final_price = Column(Float, default=0.0)

    user = relationship("User", back_populates="orders")
    items = relationship("OrderItem", back_populates="order")


class OrderItem(Base):
    __tablename__ = "order_items"

    order_id = Column(Integer, ForeignKey("orders.id"), primary_key=True)
    menu_item_id = Column(Integer, ForeignKey("menu_items.id"), primary_key=True)
    quantity = Column(Integer)

    order = relationship("Order", back_populates="items")
    menu_item = relationship("MenuItem", back_populates="order_items")


class DiscountCoupon(Base):
    __tablename__ = "discount_coupons"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    referrer_user_id = Column(
        Integer, ForeignKey("users.id"), nullable=True, index=True
    )
    discount_percentage = Column(Integer)
    used = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    used_at = Column(DateTime, nullable=True)

    user = relationship("User", foreign_keys=[user_id])
    referrer = relationship("User", foreign_keys=[referrer_user_id])



class RevokedToken(Base):
    """Access tokens withdrawn before their expiry.

    Durable rather than per-process: an in-memory list would leave a revoked
    token working on every other worker and forget the revocation entirely on
    restart.
    """

    __tablename__ = "revoked_tokens"

    jti = Column(String, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    # Rows are prunable once the token would have expired anyway.
    expires_at = Column(DateTime, nullable=False, index=True)
    revoked_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)


@event.listens_for(User.phone_number, "set")
def _keep_phone_number_index_in_sync(target, value, oldvalue, initiator):
    """Derive the lookup index from every write, not just at creation.

    Maintaining it here rather than at each call site means a profile
    update, a bulk import or a future endpoint cannot leave the index
    pointing at a stale number.
    """
    target.phone_number_index = blind_index(value) if value is not None else None
