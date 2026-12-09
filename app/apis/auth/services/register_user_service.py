from apis.auth.exceptions import UserAlreadyExistsException
from apis.auth.schemas import UserCreate, UserRead
from apis.auth.utils import create_user
from db.session import get_db
from fastapi import APIRouter, Depends, HTTPException, Request, status
from rate_limiting import REGISTER_LIMIT, limiter
from sqlalchemy.orm import Session

ACCESS_TOKEN_EXPIRE_MINUTES = 7 * 24 * 60  # 1 week

router = APIRouter()


def reject_if_authenticated(request: Request) -> None:
    """Refuse registration from an already-authenticated caller.

    Checked as a dependency so the request is rejected before the body is
    parsed, rather than after.
    """
    if request.headers.get("Authorization"):
        raise HTTPException(
            status_code=400,
            detail="You're already logged in. You can not register an account.",
        )


@router.post(
    "/register",
    response_model=UserRead,
    response_model_exclude_unset=True,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(reject_if_authenticated)],
)
@limiter.limit(REGISTER_LIMIT)
async def register_user(
    user: UserCreate,
    request: Request,
    db: Session = Depends(get_db),
):
    try:
        db_user = create_user(
            db,
            user.username,
            user.password,
            user.first_name,
            user.last_name,
            user.phone_number,
            consent_to_processing=user.consent_to_processing,
            privacy_notice_version=user.privacy_notice_version,
        )
    except UserAlreadyExistsException:
        raise HTTPException(
            status_code=403,
            detail="Username or phone number already registered.",
        )
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Something went wrong.",
        )

    return db_user
