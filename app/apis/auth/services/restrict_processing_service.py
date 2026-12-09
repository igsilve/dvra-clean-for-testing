from datetime import datetime, timezone
from typing import Union

from apis.auth.utils import get_current_user, get_user_by_username
from audit import audit_event
from db.models import User
from db.session import get_db
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, constr
from sqlalchemy.orm import Session
from typing_extensions import Annotated


router = APIRouter()


class RestrictProcessingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Union[constr(max_length=500), None] = None


class RestrictProcessingResponse(BaseModel):
    detail: str


@router.post(
    "/profile/restrict-processing",
    response_model=RestrictProcessingResponse,
    status_code=status.HTTP_200_OK,
)
def restrict_processing(
    current_user: Annotated[User, Depends(get_current_user)],
    data: RestrictProcessingRequest = RestrictProcessingRequest(),
    db: Session = Depends(get_db),
):
    """Suppress the caller's data from active use without deleting it.

    Distinct from withdrawing consent: the record and its order history are
    retained, which a legal or accounting obligation may require, but they
    stop being used for any secondary purpose such as the delivery feed.
    """
    db_user = get_user_by_username(db, current_user.username)

    db_user.processing_restricted = True
    db_user.processing_restricted_at = datetime.now(timezone.utc)
    db_user.processing_restriction_reason = data.reason

    db.add(db_user)
    db.commit()

    audit_event("processing_restricted", user_id=db_user.id)
    return RestrictProcessingResponse(detail="Processing restricted")
