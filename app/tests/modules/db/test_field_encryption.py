import pytest
from db.models import Order, User, UserRole
from field_encryption import FieldEncryptionUnavailable, blind_index
from sqlalchemy import text


def _user(test_db, phone="(505) 555-0101"):
    user = User(
        username="encrypted-user",
        password="x",
        first_name="Enc",
        last_name="User",
        phone_number=phone,
        role=UserRole.CUSTOMER,
    )
    test_db.add(user)
    test_db.commit()
    return user


def test_phone_number_is_ciphertext_on_disk(test_db):
    """The raw column must not contain the number the application stored."""
    user = _user(test_db)

    stored = test_db.execute(
        text("SELECT phone_number FROM users WHERE id = :id"), {"id": user.id}
    ).scalar_one()

    assert stored != "(505) 555-0101"
    assert "505" not in stored
    assert stored.startswith("gAAAAA")  # Fernet token prefix


def test_value_round_trips_through_the_orm(test_db):
    user = _user(test_db)
    test_db.expire_all()

    assert test_db.get(User, user.id).phone_number == "(505) 555-0101"


def test_order_personal_data_is_encrypted(test_db):
    user = _user(test_db)
    order = Order(
        user_id=user.id,
        delivery_address="308 Negra Arroyo Lane",
        phone_number="(505) 555-0199",
    )
    test_db.add(order)
    test_db.commit()

    row = test_db.execute(
        text("SELECT delivery_address, phone_number FROM orders WHERE id = :id"),
        {"id": order.id},
    ).one()

    assert "Negra Arroyo" not in row[0]
    assert "555-0199" not in row[1]


def test_lookup_by_phone_number_still_works(test_db):
    from apis.auth.utils.utils import get_user_by_phone_number

    user = _user(test_db)

    assert get_user_by_phone_number(test_db, "(505) 555-0101").id == user.id
    assert get_user_by_phone_number(test_db, "(505) 555-9999") is None


def test_blind_index_tracks_an_update(test_db):
    from apis.auth.utils.utils import get_user_by_phone_number

    user = _user(test_db)
    user.phone_number = "(505) 555-0202"
    test_db.add(user)
    test_db.commit()

    assert get_user_by_phone_number(test_db, "(505) 555-0101") is None
    assert get_user_by_phone_number(test_db, "(505) 555-0202").id == user.id


def test_names_are_encrypted_at_rest(test_db):
    """A name identifies a person as surely as the number beside it."""
    user = _user(test_db)

    row = test_db.execute(
        text("SELECT first_name, last_name FROM users WHERE id = :id"),
        {"id": user.id},
    ).one()

    assert "Enc" not in row[0]
    assert row[0].startswith("gAAAAA")
    test_db.expire_all()
    assert test_db.get(User, user.id).first_name == "Enc"


def test_blind_index_normalises_formatting(test_db):
    """The same number written differently must resolve to one account."""
    assert blind_index("(505) 555-0101") == blind_index("(505)555-0101")


def test_referral_codes_are_not_enumerable():
    from apis.referrals.utils import REFERRAL_CODE_BYTES, _generate_code

    assert REFERRAL_CODE_BYTES >= 20

    codes = {_generate_code() for _ in range(200)}
    assert len(codes) == 200
    # Long enough that enumeration is not a way to find another account.
    assert all(len(code) >= 26 for code in codes)


def test_blind_index_is_keyed_not_a_bare_digest():
    import hashlib

    value = "(505) 555-0101"
    assert blind_index(value) != hashlib.sha256(value.encode()).hexdigest()


def test_tampered_ciphertext_is_rejected_rather_than_returned(test_db):
    user = _user(test_db)
    test_db.execute(
        text("UPDATE users SET phone_number = :v WHERE id = :id"),
        {"v": "gAAAAAtampered", "id": user.id},
    )
    test_db.commit()
    test_db.expire_all()

    with pytest.raises(FieldEncryptionUnavailable):
        _ = test_db.get(User, user.id).phone_number


def test_missing_key_fails_closed(monkeypatch):
    from config import settings
    from field_encryption import EncryptedString

    monkeypatch.setattr(settings, "FIELD_ENCRYPTION_KEY", "")

    with pytest.raises(FieldEncryptionUnavailable):
        EncryptedString().process_bind_param("(505) 555-0101", None)
