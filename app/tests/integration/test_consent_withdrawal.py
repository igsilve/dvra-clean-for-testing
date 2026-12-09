from apis.auth.utils import authenticate_user, get_user_by_phone_number
from db.models import Order, User, UserRole


def _other_user(test_db):
    user = User(
        username="bystander",
        password="x",
        first_name="By",
        last_name="Stander",
        phone_number="5557776666",
        role=UserRole.CUSTOMER,
        consent_to_processing=True,
    )
    test_db.add(user)
    test_db.commit()
    return user


def test_withdrawal_erases_the_callers_personal_data(test_db, customer_client):
    response = customer_client.post("/profile/withdraw-consent")

    assert response.status_code == 200

    caller = test_db.get(User, 3)
    assert caller.consent_to_processing is False
    assert caller.consent_withdrawn_at is not None
    assert caller.processing_restricted is True
    assert caller.first_name is None
    assert caller.last_name is None
    assert caller.username == f"erased-{caller.id}"
    assert caller.phone_number == f"erased-{caller.id}"
    assert caller.referral_code is None


def test_previous_credentials_no_longer_authenticate(test_db, customer_client):
    customer_client.post("/profile/withdraw-consent")

    assert authenticate_user(test_db, "customer", "correct-horse-battery") is False


def test_the_old_phone_number_no_longer_resolves(test_db, customer_client):
    """Erasure must reach the lookup index, not just the stored value."""
    assert get_user_by_phone_number(test_db, "1234") is not None

    customer_client.post("/profile/withdraw-consent")

    assert get_user_by_phone_number(test_db, "1234") is None


def test_withdrawal_only_affects_the_caller(test_db, customer_client):
    other = _other_user(test_db)

    customer_client.post("/profile/withdraw-consent")

    test_db.refresh(other)
    assert other.username == "bystander"
    assert other.consent_to_processing is True
    assert other.processing_restricted is False


def test_order_history_is_retained_but_de_identified(test_db, customer_client):
    order = Order(user_id=3, delivery_address="1 Main St", phone_number="1234")
    test_db.add(order)
    test_db.commit()

    customer_client.post("/profile/withdraw-consent")

    # The row survives for the legal record; the account behind it no longer
    # carries identifying data.
    assert test_db.get(Order, order.id) is not None
    assert test_db.get(User, 3).first_name is None


def test_withdrawal_requires_authentication(anon_client):
    assert anon_client.post("/profile/withdraw-consent").status_code == 401
