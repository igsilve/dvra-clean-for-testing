from apis.auth.utils import RolesBasedAuthChecker, get_current_user
from apis.menu import schemas, utils
from db.models import User, UserRole
from db.session import get_db
from fastapi import APIRouter, Depends, Request, status
from rate_limiting import limiter
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()


@router.put(
    "/menu", response_model=schemas.MenuItem, status_code=status.HTTP_201_CREATED
)
@limiter.limit("20/minute")
def create_menu_item(
    request: Request,
    menu_item: schemas.MenuItemCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Session = Depends(get_db),
    auth=Depends(RolesBasedAuthChecker([UserRole.EMPLOYEE, UserRole.CHEF])),
):
    db_item = utils.create_menu_item(db, menu_item, caller=current_user)
    return db_item
