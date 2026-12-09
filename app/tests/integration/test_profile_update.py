import json

from db.models import User, UserRole


def _other_user(test_db):
    user = User(
        username="someuser",
        password="correct-horse-battery",
        first_name="someuser",
        last_name="",
        phone_number="1234567890",
        role=UserRole.CUSTOMER,
    )
    test_db.add(user)
    test_db.commit()
    return user


def test_profile_update_cannot_target_another_user(test_db, customer_client):
    """
    PUT "/profile" updates the authenticated account and nothing else.

    A username in the body is an unknown field, so naming another account
    is rejected outright rather than silently redirecting the write.
    """

    other = _other_user(test_db)

    response = customer_client.put(
        "/profile",
        content=json.dumps(
            {
                "username": "someuser",
                "first_name": "smile",
                "last_name": "chef",
                "phone_number": "123",
            }
        ),
    )

    assert response.status_code == 422
    test_db.refresh(other)
    assert other.first_name == "someuser"
    assert other.phone_number == "1234567890"


def test_profile_update_applies_to_the_authenticated_user(test_db, customer_client):
    other = _other_user(test_db)

    response = customer_client.put(
        "/profile",
        content=json.dumps({"first_name": "smile", "phone_number": "15551230001"}),
    )

    assert response.status_code == 200

    caller = test_db.query(User).filter(User.username == "customer").one()
    assert caller.first_name == "smile"
    assert caller.phone_number == "15551230001"

    # The other account is untouched.
    test_db.refresh(other)
    assert other.first_name == "someuser"


def test_patch_profile_rejects_unknown_fields(test_db, customer_client):
    """An extra key must not become a column write, least of all `role`."""

    response = customer_client.patch(
        "/profile",
        content=json.dumps({"first_name": "smile", "role": "Chef"}),
    )

    assert response.status_code == 422

    caller = test_db.query(User).filter(User.username == "customer").one()
    assert caller.role == UserRole.CUSTOMER
