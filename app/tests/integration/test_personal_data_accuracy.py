import json

import pytest
from db.models import User

MALFORMED_NUMBERS = [
    "123",
    "not-a-number",
    "+0123456789",
    "555 555 5555",
    "15551230001; DROP TABLE users",
    "1" * 20,
]


def _caller(test_db):
    return test_db.query(User).filter(User.username == "customer").one()


@pytest.mark.parametrize("verb", ["patch", "put"])
@pytest.mark.parametrize("number", MALFORMED_NUMBERS)
def test_malformed_phone_number_is_rejected(test_db, customer_client, verb, number):
    """Both verbs write the same column, so both must validate it."""
    response = getattr(customer_client, verb)(
        "/profile", content=json.dumps({"phone_number": number})
    )

    assert response.status_code == 422
    assert _caller(test_db).phone_number == "1234"


@pytest.mark.parametrize("verb", ["patch", "put"])
def test_unknown_fields_are_rejected(test_db, customer_client, verb):
    response = getattr(customer_client, verb)(
        "/profile", content=json.dumps({"nickname": "smile"})
    )

    assert response.status_code == 422


@pytest.mark.parametrize("verb", ["patch", "put"])
def test_blank_name_is_rejected(test_db, customer_client, verb):
    """Whitespace is stripped first, so ' ' is not a one-character name."""
    response = getattr(customer_client, verb)(
        "/profile", content=json.dumps({"first_name": "   "})
    )

    assert response.status_code == 422
    assert _caller(test_db).first_name == "Customer"


def test_control_characters_in_a_name_are_rejected(test_db, customer_client):
    response = customer_client.patch(
        "/profile", content=json.dumps({"first_name": "smi\x00le"})
    )

    assert response.status_code == 422
    assert _caller(test_db).first_name == "Customer"


def test_overlong_name_is_rejected(test_db, customer_client):
    response = customer_client.patch(
        "/profile", content=json.dumps({"first_name": "a" * 101})
    )

    assert response.status_code == 422


def test_explicit_null_does_not_erase_a_stored_value(test_db, customer_client):
    response = customer_client.patch(
        "/profile", content=json.dumps({"first_name": None})
    )

    assert response.status_code == 200
    assert _caller(test_db).first_name == "Customer"


def test_names_are_stripped_before_storage(test_db, customer_client):
    response = customer_client.patch(
        "/profile", content=json.dumps({"first_name": "  Smile  "})
    )

    assert response.status_code == 200
    assert _caller(test_db).first_name == "Smile"


def test_changed_phone_number_is_marked_unverified(test_db, customer_client):
    caller = _caller(test_db)
    caller.phone_number_verified = True
    test_db.add(caller)
    test_db.commit()

    response = customer_client.patch(
        "/profile", content=json.dumps({"phone_number": "15557778888"})
    )

    assert response.status_code == 200
    assert response.json()["phone_number_verified"] is False

    test_db.expire_all()
    caller = _caller(test_db)
    assert caller.phone_number == "15557778888"
    assert caller.phone_number_verified is False
    # A confirmation code was issued against the new number.
    assert caller.reset_password_code is not None


def test_unchanged_phone_number_keeps_its_verification(test_db, customer_client):
    caller = _caller(test_db)
    caller.phone_number_verified = True
    test_db.add(caller)
    test_db.commit()

    response = customer_client.patch(
        "/profile", content=json.dumps({"first_name": "Smile"})
    )

    assert response.status_code == 200
    assert response.json()["phone_number_verified"] is True
