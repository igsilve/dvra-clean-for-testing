import base64
import io
import logging
import os

import requests
from apis.menu import schemas
from authz import MANAGEMENT_ROLES, require_roles
from config import settings
from db.models import MenuItem, OrderItem, User
from fastapi import HTTPException
from outbound import (
    assert_allowed_target,
    assert_content_type,
    assert_expected_status,
    read_capped,
)
from PIL import Image
from tls_policy import TLSPolicyAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_DIMENSION = 4096
ALLOWED_IMAGE_FORMATS = {"JPEG", "PNG", "WEBP"}

# Pillow's own decompression-bomb ceiling. A 10KB file can declare a
# 50000x50000 canvas, and the allocation happens during decode, before any
# dimension check of ours could run.
Image.MAX_IMAGE_PIXELS = MAX_DIMENSION * MAX_DIMENSION

# Explicit, auditable TLS policy for every outbound call.
_OUTBOUND_TIMEOUT = (3.05, 10)
# A managed bundle when one is configured, otherwise the system trust store.
# Stated explicitly so it cannot be silently disabled at the call site.
_CA_BUNDLE = os.getenv("REQUESTS_CA_BUNDLE") or True

_session = requests.Session()
# Only https is mounted, so a plaintext URL has no transport adapter and the
# request fails rather than silently going out in the clear. The adapter pins
# TLS 1.2 as the floor and a curated ephemeral-exchange cipher list instead of
# accepting whatever the platform defaults to.
_session.mount(
    "https://",
    TLSPolicyAdapter(
        max_retries=Retry(total=2, backoff_factor=0.2),
        ca_bundle=os.getenv("REQUESTS_CA_BUNDLE"),
    ),
)


def _validated_image_base64(raw: bytes) -> str:
    """Return re-encoded image bytes, or refuse.

    The whole decode is confined to this one function: it is the only place
    in the application that hands untrusted bytes to a parser, so the format
    allowlist and the pixel ceiling above are the entire exposed surface.

    Re-encoding rather than validating-and-keeping is deliberate. A file can
    be a valid JPEG and a valid HTML document at once, and this value is
    served back to clients, so only bytes this process produced are stored.
    """
    if len(raw) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image too large")

    try:
        with Image.open(io.BytesIO(raw)) as probe:
            # Structural check first, before anything is decoded.
            probe.verify()

        # verify() leaves the file unusable, so reopen for the real read.
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in ALLOWED_IMAGE_FORMATS:
                raise HTTPException(
                    status_code=400, detail="Unsupported image format"
                )
            if max(image.size) > MAX_DIMENSION:
                raise HTTPException(
                    status_code=400, detail="Image dimensions too large"
                )

            encoded = io.BytesIO()
            image.convert("RGB").save(encoded, format="JPEG", quality=85)
    except HTTPException:
        raise
    except Image.DecompressionBombError:
        logger.warning("image declared an oversized canvas")
        raise HTTPException(status_code=400, detail="Image dimensions too large")
    except Exception:
        # Anything the decoder could not make sense of, including an HTML or
        # script body served with an image content type.
        logger.warning("fetched content is not a usable image")
        raise HTTPException(status_code=400, detail="Invalid image")

    return base64.b64encode(encoded.getvalue()).decode()


def _image_url_to_base64(image_url: str) -> str:
    assert_allowed_target(image_url, settings.ALLOWED_IMAGE_HOSTS)

    try:
        response = _session.get(
            image_url,
            stream=True,
            timeout=_OUTBOUND_TIMEOUT,
            verify=_CA_BUNDLE,
            # A redirect could move the request to a host whose certificate was
            # never part of this decision.
            allow_redirects=False,
        )
        response.raise_for_status()
    except requests.exceptions.SSLError:
        # Surfaced as an error rather than falling through to store empty
        # content, so a failure to verify is never mistaken for a success.
        logger.exception("image host failed certificate validation: %s", image_url)
        raise HTTPException(status_code=502, detail="Could not fetch image")
    except requests.RequestException:
        logger.exception("image fetch failed: %s", image_url)
        raise HTTPException(status_code=502, detail="Could not fetch image")

    assert_expected_status(response, image_url)
    assert_content_type(response, ("image/",))

    body = read_capped(response, MAX_IMAGE_BYTES)

    return _validated_image_base64(body)


def create_menu_item(
    db,
    menu_item: schemas.MenuItemCreate,
    *,
    caller: User,
):
    """Create a menu item on behalf of an authorized caller."""
    require_roles(caller, MANAGEMENT_ROLES)
    return _create_menu_item_unchecked(db, menu_item)


def _create_menu_item_unchecked(db, menu_item: schemas.MenuItemCreate):
    """Bootstrap-only path. Never reachable from a request."""
    menu_item_dict = menu_item.dict()
    image_url = menu_item_dict.pop("image_url", None)
    db_item = MenuItem(**menu_item_dict)

    if image_url:
        db_item.image_base64 = _image_url_to_base64(image_url)

    db.add(db_item)
    db.commit()
    db.refresh(db_item)

    return db_item


def update_menu_item(
    db,
    item_id: int,
    menu_item: schemas.MenuItemCreate,
    *,
    caller: User,
):
    require_roles(caller, MANAGEMENT_ROLES)

    db_item = db.query(MenuItem).filter(MenuItem.id == item_id).first()
    if db_item is None:
        raise HTTPException(status_code=404, detail="Menu item not found")

    menu_item_dict = menu_item.dict()
    image_url = menu_item_dict.pop("image_url", None)

    for key, value in menu_item_dict.items():
        setattr(db_item, key, value)

    if image_url:
        db_item.image_base64 = _image_url_to_base64(image_url)

    db.add(db_item)
    db.commit()
    db.refresh(db_item)
    return db_item


def delete_menu_item(db, item_id: int, *, caller: User):
    require_roles(caller, MANAGEMENT_ROLES)

    existing_order_item = (
        db.query(OrderItem).filter(OrderItem.menu_item_id == item_id).first()
    )
    if existing_order_item is not None:
        raise HTTPException(
            status_code=409,
            detail="You can not delete this menu item, it is associated with existing orders.",
        )

    db_item = db.query(MenuItem).filter(MenuItem.id == item_id).first()
    if db_item is None:
        raise HTTPException(status_code=404, detail="Menu item not found")

    db.delete(db_item)
    db.commit()
