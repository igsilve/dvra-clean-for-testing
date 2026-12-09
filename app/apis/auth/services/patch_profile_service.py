from apis.auth.personal_data import PersonalDataUpdate, ProfileRead, apply_updates
from apis.auth.utils import get_current_user, get_user_by_username
from apis.auth.utils.text_code_utils import generate_and_send_code_to_user
from db.models import User
from db.session import get_db
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()


class UserUpdate(PersonalDataUpdate):
    """Validated in apis/auth/personal_data.py, shared with PUT /profile."""


@router.patch("/profile", response_model=ProfileRead, status_code=status.HTTP_200_OK)
def patch_profile(
    user: UserUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Session = Depends(get_db),
):
    db_user = get_user_by_username(db, current_user.username)

    phone_changed = apply_updates(db_user, user)
    if phone_changed:
        # The new number is unconfirmed until the subject answers on it.
        db_user.phone_number_verified = False

    db.add(db_user)
    db.commit()
    db.refresh(db_user)

    if phone_changed:
        generate_and_send_code_to_user(db_user, db)

    return db_user
