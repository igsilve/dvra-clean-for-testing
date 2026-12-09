from apis.auth.utils import get_current_user
from apis.auth.utils.roles_based_auth_checker import require_staff
from apis.menu import utils
from db.models import User, UserRole
from db.session import get_db
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session
from typing_extensions import Annotated

router = APIRouter()


@router.delete(
    "/menu/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    # Deleting a menu item is a staff operation. Editing the same resource
    # (PUT /menu/{item_id}) already required this; the DELETE verb on that
    # route was left to any authenticated caller, so a customer could remove
    # menu items. Permission belongs to the route *and* verb, not the route.
    dependencies=[Depends(require_staff)],
)
def delete_menu_item(
    item_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Session = Depends(get_db),
):
    utils.delete_menu_item(db, item_id, caller=current_user)
