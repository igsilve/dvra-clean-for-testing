import base64
import ipaddress
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import tls_policy
from apis.auth.utils.roles_based_auth_checker import enforce_role
from apis.menu import schemas
from audit import audit
from config import settings
from db.models import MenuItem, OrderItem, UserRole
from fastapi import HTTPException

ALLOWED_IMAGE_SCHEMES = {"https"}
MAX_IMAGE_BYTES = 2 * 1024 * 1024

# Decoding happens in this script, as a child process with no secrets in its
# environment. Resolved from this file rather than the working directory so the
# path cannot change with however the application was launched.
IMAGE_DECODER = Path(__file__).resolve().parents[2] / "image_decoder.py"
DECODE_TIMEOUT_SECONDS = 15

# A deliberately minimal environment. Built by listing what the child needs
# rather than by removing what it must not see, so a secret added to this
# service's configuration later is excluded by default.
DECODER_ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}


def _assert_public_host(hostname: str) -> None:
    """Reject hosts that resolve into a non-public range.

    Checked after the allowlist so that a permitted name which resolves to
    loopback, link-local or private space (DNS rebinding) is still refused.
    """
    try:
        resolved = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        raise HTTPException(status_code=400, detail="Image host not allowed")

    for *_, sockaddr in resolved:
        ip = ipaddress.ip_address(sockaddr[0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            raise HTTPException(status_code=400, detail="Image host not allowed")


def _validated_image_base64(raw: bytes) -> str:
    """Return re-encoded image bytes, or reject the content.

    The decode runs in a separate process (T7412) rather than in this worker.
    Pillow is a large C extension parsing attacker-controlled bytes, and this
    worker holds the database password and the JWT signing key; the child
    holds neither, cannot create files and cannot outlive its CPU and memory
    ceilings.

    The stored value is always the child's own JPEG output rather than the
    bytes the remote host returned, so an HTML or script payload served from
    an allowlisted host cannot survive into the database and back out to
    clients.
    """
    if len(raw) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image too large")

    try:
        result = subprocess.run(
            # -I isolates the child: PYTHONPATH, PYTHONHOME and the user site
            # directory are all ignored, so the environment cannot be used to
            # inject code into the process doing the parsing. No shell.
            [sys.executable, "-I", str(IMAGE_DECODER)],
            input=raw,
            capture_output=True,
            # Nothing from this process's environment is passed on, so a flaw
            # in a format parser cannot read the secrets this worker was
            # started with.
            env=DECODER_ENV,
            timeout=DECODE_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        audit("image_decode_timeout", bytes=len(raw))
        raise HTTPException(status_code=400, detail="Invalid image")

    if result.returncode != 0:
        # The child's reason is a fixed token, never decoder output quoting the
        # input, so it is safe to record.
        audit(
            "image_decode_rejected",
            reason=result.stderr.decode("ascii", "replace")[:64],
            returncode=result.returncode,
        )
        if result.stderr.startswith(b"too_large"):
            raise HTTPException(status_code=413, detail="Image too large")
        raise HTTPException(status_code=400, detail="Invalid image")

    if not result.stdout:
        raise HTTPException(status_code=400, detail="Invalid image")

    return base64.b64encode(result.stdout).decode()


def _fetch_image_bytes(image_url: str) -> bytes:
    parsed = urlparse(image_url)

    if parsed.scheme not in ALLOWED_IMAGE_SCHEMES:
        raise HTTPException(status_code=400, detail="Image URL scheme not allowed")
    if not parsed.hostname or parsed.hostname not in settings.ALLOWED_IMAGE_HOSTS:
        raise HTTPException(status_code=400, detail="Image host not allowed")
    _assert_public_host(parsed.hostname)

    # TLS 1.2 floor, AEAD suites with ephemeral key exchange, no compression
    # (T21). The session has no http:// transport at all, so the scheme check
    # above is backed by the transport itself rather than being the only thing
    # standing between an image URL and a cleartext fetch.
    response = tls_policy.session().get(
        image_url,
        stream=True,
        timeout=(3.05, 10),
        allow_redirects=False,  # a redirect could point back at an internal host
        verify=True,
    )
    response.raise_for_status()

    if int(response.headers.get("Content-Length") or 0) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image too large")

    body = response.raw.read(MAX_IMAGE_BYTES + 1, decode_content=True)
    if len(body) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image too large")

    return body


def _image_url_to_base64(image_url: str) -> str:
    """Fetch an allowlisted URL (T7360) and store only re-encoded bytes (T7366)."""
    return _validated_image_base64(_fetch_image_bytes(image_url))


def create_menu_item(
    db,
    menu_item: schemas.MenuItemCreate,
):
    menu_item_dict = menu_item.model_dump()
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
):
    db_item = db.query(MenuItem).filter(MenuItem.id == item_id).first()
    if db_item is None:
        raise HTTPException(status_code=404, detail="Menu item not found")

    menu_item_dict = menu_item.model_dump()
    image_url = menu_item_dict.pop("image_url", None)

    for key, value in menu_item_dict.items():
        setattr(db_item, key, value)

    if image_url:
        db_item.image_base64 = _image_url_to_base64(image_url)

    db.add(db_item)
    db.commit()
    db.refresh(db_item)
    return db_item


def delete_menu_item(db, item_id: int, caller=None):
    # Enforced again here, not only at the route: this function is the one
    # place a menu item is destroyed, so a future route, job or CLI entry
    # point cannot reach it without presenting a staff caller.
    enforce_role(caller, UserRole.EMPLOYEE, UserRole.CHEF)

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
