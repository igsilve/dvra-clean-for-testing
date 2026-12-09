from db.models import Order, User, UserRole


def _other_customers_order(test_db):
    other = User(
        username="other_customer",
        password="correct-horse-battery",
        first_name="Other",
        last_name="Customer",
        phone_number="5550123",
        role=UserRole.CUSTOMER,
    )
    test_db.add(other)
    test_db.commit()

    order = Order(
        user_id=other.id,
        delivery_address="12 Somewhere Lane",
        phone_number="5550123",
    )
    test_db.add(order)
    test_db.commit()
    return order


def test_customer_cannot_read_another_customers_order(test_db, customer_client):
    """A valid order id belonging to someone else must not be readable."""
    order = _other_customers_order(test_db)

    response = customer_client.get(f"/orders/{order.id}")

    assert response.status_code == 404


def test_missing_and_not_yours_are_indistinguishable(test_db, customer_client):
    """Existence of another user's order must not leak through the response."""
    order = _other_customers_order(test_db)

    not_yours = customer_client.get(f"/orders/{order.id}")
    never_existed = customer_client.get(f"/orders/{order.id + 10_000}")

    assert not_yours.status_code == never_existed.status_code == 404
    assert not_yours.json() == never_existed.json()


def test_customer_cannot_read_another_customers_order_status(
    test_db, customer_client
):
    order = _other_customers_order(test_db)

    response = customer_client.get(f"/orders/status/{order.id}")

    assert response.status_code == 404
