import json

from db.models import User, UserRole


def _customer(test_db):
    user = User(
        username="regular_customer",
        password="correct-horse-battery",
        first_name="customer",
        last_name="",
        phone_number="1234567890",
        role=UserRole.CUSTOMER,
    )
    test_db.add(user)
    test_db.commit()
    return user


def test_customer_cannot_change_a_role(test_db, customer_client):
    """
    PUT "/users/update_role" is an administrative action.

    The caller's privilege comes from their verified identity, so a username
    and role in the request body must not be enough to grant a promotion.
    """

    user = _customer(test_db)

    response = customer_client.put(
        "/users/update_role",
        content=json.dumps({"username": "regular_customer", "role": "Employee"}),
    )

    assert response.status_code == 403
    test_db.refresh(user)
    assert user.role == UserRole.CUSTOMER


def test_chef_can_change_a_role(test_db, chef_client):
    user = _customer(test_db)

    response = chef_client.put(
        "/users/update_role",
        content=json.dumps({"username": "regular_customer", "role": "Employee"}),
    )

    assert response.status_code == 200
    test_db.refresh(user)
    assert user.role == "Employee"


def test_chef_cannot_assign_an_unlisted_role(test_db, chef_client):
    user = _customer(test_db)

    response = chef_client.put(
        "/users/update_role",
        content=json.dumps({"username": "regular_customer", "role": "Chef"}),
    )

    assert response.status_code == 400
    test_db.refresh(user)
    assert user.role == UserRole.CUSTOMER
