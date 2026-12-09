import pytest
from db.models import MenuItem, Order, OrderStatus

REJECTED_STATUSES = [
    "Delivered; DROP TABLE orders",
    "Refunded",
    "",
    None,
    "../../etc/passwd",
    "<script>alert(1)</script>",
]

OUTSIDE_THE_SECRETS_ROOT = [
    "/etc/passwd",
    "/run/secrets/../../etc/passwd",
    "/app/config.py",
    "relative/path",
]


def _order_for(test_db, user_id=3):
    item = MenuItem(
        name="Pasta", price=12.99, category="Main", description="d", image_base64=""
    )
    test_db.add(item)
    order = Order(delivery_address="1 Main St", phone_number="5551111", user_id=user_id)
    test_db.add(order)
    test_db.commit()
    return order


@pytest.mark.parametrize("reported", REJECTED_STATUSES)
def test_unknown_delivery_status_is_rejected(
    test_db, customer_client, mocker, reported
):
    """A third party does not get to invent a status we store and echo back."""
    order = _order_for(test_db)
    mocker.patch(
        "apis.orders.services.get_order_status."
        "fetch_order_status_from_delivery_service",
        return_value={"order_id": order.id, "status": reported},
    )

    response = customer_client.get(f"/orders/status/{order.id}")

    assert response.status_code == 502
    test_db.expire_all()
    assert test_db.get(Order, order.id).status is OrderStatus.PENDING


@pytest.mark.parametrize("reported", ["OnTheWay", "ON_THE_WAY"])
def test_known_delivery_status_is_accepted_in_either_form(
    test_db, customer_client, mocker, reported
):
    """The wire format is the third party's choice; the set of values is not."""
    order = _order_for(test_db)
    mocker.patch(
        "apis.orders.services.get_order_status."
        "fetch_order_status_from_delivery_service",
        return_value={"order_id": order.id, "status": reported},
    )

    response = customer_client.get(f"/orders/status/{order.id}")

    assert response.status_code == 200
    assert response.json()["status"] == OrderStatus.ON_THE_WAY.value


def test_response_order_id_comes_from_our_record_not_the_third_party(
    test_db, customer_client, mocker
):
    order = _order_for(test_db)
    mocker.patch(
        "apis.orders.services.get_order_status."
        "fetch_order_status_from_delivery_service",
        return_value={"order_id": 99999, "status": "Delivered"},
    )

    response = customer_client.get(f"/orders/status/{order.id}")

    assert response.json()["order_id"] == order.id


@pytest.mark.parametrize("path", OUTSIDE_THE_SECRETS_ROOT)
def test_secret_path_outside_the_root_is_refused(path):
    """The environment names which secret to read, not which file."""
    import config

    with pytest.raises(RuntimeError, match="outside"):
        config._secret_path(path)


def test_secret_path_inside_the_root_is_accepted():
    import config

    resolved = config._secret_path(str(config.SECRETS_ROOT / "jwt_secret_key"))

    assert resolved.parent == config.SECRETS_ROOT
