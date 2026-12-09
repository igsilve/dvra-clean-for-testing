"""The menu image importer must not be usable as a request proxy.

PUT /menu accepts an image_url, fetches it server-side and stores the body
base64-encoded on the item, which is then readable by the caller. Without a
destination allowlist that is a general-purpose read primitive against
anything the application container can reach.
"""

import base64
import io
import json

import pytest
from db.models import User, UserRole

IMAGE_HEADERS = {"Content-Type": "image/png"}

INTERNAL_TARGETS = [
    "http://localhost:8000/admin/reset-chef-password",
    "https://localhost:8000/admin/reset-chef-password",
    "https://127.0.0.1:8091/debug",
    "http://169.254.169.254/latest/meta-data/",
    "https://169.254.169.254/latest/meta-data/",
    "https://[::1]/debug",
    "https://10.0.0.5/internal",
    "https://192.168.1.1/admin",
    "file:///etc/passwd",
    "gopher://127.0.0.1:8091/_GET",
]


def _png_bytes(size=(8, 8)):
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", size, (120, 10, 10)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def public_host(mocker):
    """Pretend the allowlisted CDN resolves to a public address."""
    return mocker.patch(
        "outbound.socket.getaddrinfo",
        return_value=[(2, 1, 6, "", ("93.184.216.34", 443))],
    )


def _menu_item(image_url):
    return {
        "name": "Item",
        "price": 0.00,
        "category": "Main",
        "description": "",
        "image_url": image_url,
    }


@pytest.fixture
def chef_user(test_db):
    user = User(
        username="chef",
        password="correct-horse-battery",
        first_name="",
        last_name="",
        phone_number="15551230009",
        role=UserRole.CHEF,
    )
    test_db.add(user)
    test_db.commit()
    return user


@pytest.mark.parametrize("image_url", INTERNAL_TARGETS)
def test_internal_targets_are_refused(
    test_db, employee_client, chef_user, requests_mock, image_url
):
    """No internal destination is fetched, whatever its scheme or form."""
    # Registered so that a request escaping the guard would succeed loudly
    # rather than failing for an unrelated connection error.
    requests_mock.get(image_url, json={"password": "leaked"})

    response = employee_client.put("/menu", content=json.dumps(_menu_item(image_url)))

    assert response.status_code == 400
    assert requests_mock.call_count == 0


def test_the_original_reset_password_forgery_is_blocked(
    test_db, employee_client, anon_client, chef_user, requests_mock, mocker
):
    """The specific attack: reading an admin endpoint through the importer.

    /admin/reset-chef-password is restricted to loopback callers, so the
    importer running inside the container is a way to reach it from outside.
    """
    mock_client = mocker.patch("fastapi.Request.client")
    mock_client.host = "127.0.0.1"

    def reset_callback(request, context):
        return anon_client.get("/admin/reset-chef-password").json()

    target = "http://localhost:8000/admin/reset-chef-password"
    requests_mock.get(target, json=reset_callback)

    response = employee_client.put("/menu", content=json.dumps(_menu_item(target)))

    assert response.status_code == 400
    assert requests_mock.call_count == 0
    assert response.json()["detail"] != ""


def test_an_allowlisted_host_resolving_internally_is_refused(
    test_db, employee_client, chef_user, requests_mock, mocker
):
    """Being on the allowlist is not enough; the address decides."""
    mocker.patch(
        "outbound.socket.getaddrinfo",
        return_value=[(2, 1, 6, "", ("127.0.0.1", 443))],
    )
    target = "https://cdn.restaurant.example/logo.png"
    requests_mock.get(target, content=b"payload")

    response = employee_client.put("/menu", content=json.dumps(_menu_item(target)))

    assert response.status_code == 400
    assert requests_mock.call_count == 0


def test_a_non_default_port_on_an_allowlisted_host_is_refused(
    test_db, employee_client, chef_user, requests_mock
):
    target = "https://cdn.restaurant.example:8091/logo.png"
    requests_mock.get(target, content=b"payload")

    response = employee_client.put("/menu", content=json.dumps(_menu_item(target)))

    assert response.status_code == 400
    assert requests_mock.call_count == 0


def test_an_allowlisted_public_host_is_fetched(
    test_db, employee_client, chef_user, requests_mock, public_host
):
    """The control must still permit the case it exists to serve."""
    target = "https://cdn.restaurant.example/logo.png"
    requests_mock.get(target, content=_png_bytes(), headers=IMAGE_HEADERS)

    response = employee_client.put("/menu", content=json.dumps(_menu_item(target)))

    assert response.status_code == 201
    assert response.json()["image_base64"]


def test_redirects_are_not_followed(
    test_db, employee_client, chef_user, requests_mock, public_host
):
    """A 302 is the simplest way back to an internal host."""
    target = "https://cdn.restaurant.example/logo.png"
    requests_mock.get(
        target,
        status_code=302,
        headers={"Location": "http://169.254.169.254/latest/meta-data/"},
    )
    leak = requests_mock.get(
        "http://169.254.169.254/latest/meta-data/", json={"role": "admin"}
    )

    response = employee_client.put("/menu", content=json.dumps(_menu_item(target)))

    assert response.status_code == 502
    assert leak.call_count == 0


def test_an_oversized_image_is_refused(
    test_db, employee_client, chef_user, requests_mock, public_host
):
    from apis.menu.utils import MAX_IMAGE_BYTES

    target = "https://cdn.restaurant.example/logo.png"
    requests_mock.get(
        target, content=b"a" * (MAX_IMAGE_BYTES + 512), headers=IMAGE_HEADERS
    )

    response = employee_client.put("/menu", content=json.dumps(_menu_item(target)))

    assert response.status_code == 413


def test_a_script_payload_from_an_allowlisted_host_is_rejected(
    test_db, employee_client, chef_user, requests_mock, public_host
):
    """The host being trusted says nothing about what it served."""
    target = "https://cdn.restaurant.example/logo.png"
    requests_mock.get(
        target,
        content=b"<html><script>alert(1)</script></html>",
        headers={"Content-Type": "image/png"},
    )

    response = employee_client.put("/menu", content=json.dumps(_menu_item(target)))

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid image"


def test_a_disallowed_image_format_is_rejected(
    test_db, employee_client, chef_user, requests_mock, public_host
):
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buffer, format="BMP")
    target = "https://cdn.restaurant.example/logo.bmp"
    requests_mock.get(target, content=buffer.getvalue(), headers=IMAGE_HEADERS)

    response = employee_client.put("/menu", content=json.dumps(_menu_item(target)))

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsupported image format"


def test_oversized_dimensions_are_rejected(
    test_db, employee_client, chef_user, requests_mock, public_host
):
    from apis.menu.utils import MAX_DIMENSION

    target = "https://cdn.restaurant.example/huge.png"
    requests_mock.get(
        target, content=_png_bytes((MAX_DIMENSION + 1, 2)), headers=IMAGE_HEADERS
    )

    response = employee_client.put("/menu", content=json.dumps(_menu_item(target)))

    assert response.status_code == 400
    assert response.json()["detail"] == "Image dimensions too large"


def test_stored_bytes_are_re_encoded_not_the_fetched_bytes(
    test_db, employee_client, chef_user, requests_mock, public_host
):
    """A polyglot survives validation but not a re-encode."""
    fetched = _png_bytes() + b"<script>alert(1)</script>"
    target = "https://cdn.restaurant.example/logo.png"
    requests_mock.get(target, content=fetched, headers=IMAGE_HEADERS)

    response = employee_client.put("/menu", content=json.dumps(_menu_item(target)))

    assert response.status_code == 201
    stored = base64.b64decode(response.json()["image_base64"])
    assert stored != fetched
    assert b"<script>" not in stored
    # Re-encoded as JPEG whatever arrived.
    assert stored.startswith(b"\xff\xd8\xff")


def test_a_decompression_bomb_is_rejected(
    test_db, employee_client, chef_user, requests_mock, public_host, mocker
):
    from PIL import Image

    mocker.patch(
        "PIL.Image.open",
        side_effect=Image.DecompressionBombError("too many pixels"),
    )
    target = "https://cdn.restaurant.example/bomb.png"
    requests_mock.get(target, content=_png_bytes(), headers=IMAGE_HEADERS)

    response = employee_client.put("/menu", content=json.dumps(_menu_item(target)))

    assert response.status_code == 400
    assert response.json()["detail"] == "Image dimensions too large"


def test_menu_responses_carry_nosniff(test_db, employee_client, chef_user):
    """Stored image bytes are served inside a JSON body, so the response
    carrying them must not be content-sniffed."""
    response = employee_client.get("/menu")

    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_the_decoder_is_confined_to_one_function():
    """Pillow is back in the tree for a bounded reason; keep it bounded."""
    import ast
    import pathlib

    app_dir = pathlib.Path(__file__).resolve().parents[2]
    importers = []
    for path in app_dir.rglob("*.py"):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                "PIL"
            ):
                importers.append(path.name)
            elif isinstance(node, ast.Import):
                if any(a.name.startswith("PIL") for a in node.names):
                    importers.append(path.name)

    assert importers == ["utils.py"]
