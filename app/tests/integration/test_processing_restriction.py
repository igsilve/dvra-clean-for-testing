from db.models import Order, User, UserRole


def _order_for(test_db, user_id, address="1 Main St"):
    order = Order(user_id=user_id, delivery_address=address, phone_number="5551111")
    test_db.add(order)
    test_db.commit()
    return order


def test_restriction_defaults_to_false(test_db):
    user = User(
        username="fresh",
        password="x",
        first_name="F",
        last_name="",
        phone_number="5550001111",
    )
    test_db.add(user)
    test_db.commit()

    assert user.processing_restricted is False
    assert user.processing_restricted_at is None


def test_user_can_request_restriction(test_db, customer_client):
    response = customer_client.post(
        "/profile/restrict-processing", json={"reason": "disputing an order"}
    )

    assert response.status_code == 200

    caller = test_db.get(User, 3)
    assert caller.processing_restricted is True
    assert caller.processing_restricted_at is not None
    assert caller.processing_restriction_reason == "disputing an order"


def test_restriction_requires_authentication(anon_client):
    assert anon_client.post("/profile/restrict-processing").status_code == 401


def test_record_and_history_are_retained_not_deleted(test_db, customer_client):
    order = _order_for(test_db, 3)

    customer_client.post("/profile/restrict-processing")

    assert test_db.get(User, 3) is not None
    assert test_db.get(Order, order.id) is not None


def _customer(test_db, username, phone):
    user = User(
        username=username,
        password="x",
        first_name=username,
        last_name="",
        phone_number=phone,
        role=UserRole.CUSTOMER,
    )
    test_db.add(user)
    test_db.commit()
    return user


def test_delivery_feed_excludes_restricted_subjects(test_db, employee_client):
    """Delivery is a secondary purpose and must honour the restriction."""
    restricted = _customer(test_db, "restricted_subject", "5554440000")
    unrestricted = _customer(test_db, "unrestricted_subject", "5552223333")

    hidden_order = _order_for(test_db, restricted.id, address="Restricted Lane")
    visible_order = _order_for(test_db, unrestricted.id, address="Visible Road")

    before = {o["id"] for o in employee_client.get("/delivery/orders").json()["items"]}
    assert {hidden_order.id, visible_order.id} <= before

    restricted.processing_restricted = True
    test_db.add(restricted)
    test_db.commit()

    after = {o["id"] for o in employee_client.get("/delivery/orders").json()["items"]}
    assert hidden_order.id not in after
    assert visible_order.id in after
