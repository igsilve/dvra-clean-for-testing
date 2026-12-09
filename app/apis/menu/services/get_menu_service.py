from apis.envelope import ItemsEnvelope
from apis.menu import schemas
from db.models import MenuItem
from db.session import get_db
from fastapi import APIRouter, Depends, Query
from rate_limiting import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from sqlalchemy.orm import Session

router = APIRouter()


@router.get("/menu", response_model=ItemsEnvelope[schemas.MenuItem])
def get_menu(
    skip: int = Query(0, ge=0),
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
):
    items = (
        db.query(MenuItem)
        # Deterministic order so pages do not overlap or skip rows.
        .order_by(MenuItem.id)
        .offset(skip)
        .limit(limit)
        .all()
    )
    return {"items": items}
