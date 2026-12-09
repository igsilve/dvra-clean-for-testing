from typing import List

from apis.auth.schemas import User
from apis.auth.utils import get_current_user
from apis.envelope import ItemsEnvelope
from apis.referrals.schemas import DiscountCouponRead
from apis.referrals.utils import get_referral_code
from apis.strict import StrictModel
from db.models import DiscountCoupon
from db.models import User as UserModel
from db.session import get_db
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, constr
from rate_limiting import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()

# 20% discount on the first order
# for user applying the referral code
REFERRAL_DISCOUNT_PERCENTAGE = 20


class ReferralCodeResponse(BaseModel):
    code: str


class ApplyReferralRequest(StrictModel):
    referral_code: constr(min_length=1, max_length=64)


class ApplyReferralResponse(BaseModel):
    message: str
    discount: float


@router.get("/referral-code", response_model=ReferralCodeResponse)
def get_referral_code_endpoint(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Session = Depends(get_db),
):
    """Obtains or creates a referral code for the current user."""
    db_user = db.query(UserModel).filter(UserModel.id == current_user.id).first()
    code = get_referral_code(db, db_user)

    return ReferralCodeResponse(code=code)


@router.post("/apply-referral", response_model=ApplyReferralResponse)
def apply_referral_code(
    request: ApplyReferralRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Session = Depends(get_db),
):
    """Referrals can be applied by users to receive discounts."""
    referrer = (
        db.query(UserModel)
        .filter(UserModel.referral_code == request.referral_code)
        .first()
    )

    if referrer is None:
        return ApplyReferralResponse(message="Invalid referral code", discount=0.0)

    discount_coupon = DiscountCoupon(
        user_id=current_user.id,
        referrer_user_id=referrer.id,
        discount_percentage=REFERRAL_DISCOUNT_PERCENTAGE,
    )
    db.add(discount_coupon)
    db.commit()

    return ApplyReferralResponse(
        message=f"Referral code {request.referral_code} applied successfully",
        discount=REFERRAL_DISCOUNT_PERCENTAGE,
    )


@router.get("/discount-coupons", response_model=ItemsEnvelope[DiscountCouponRead])
def get_discount_coupons(
    current_user: Annotated[User, Depends(get_current_user)],
    skip: int = Query(0, ge=0),
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
):
    """Retrieve a bounded page of discount coupons for the current user."""
    coupons = (
        db.query(DiscountCoupon)
        .filter(DiscountCoupon.user_id == current_user.id)
        # Deterministic order so pages do not overlap or skip rows.
        .order_by(DiscountCoupon.id)
        .offset(skip)
        .limit(limit)
        .all()
    )
    return {"items": coupons}
