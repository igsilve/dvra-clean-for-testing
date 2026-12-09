from datetime import datetime, timedelta

from db.models import User, UserRole

from apis.auth.services.reset_password_new_password_service import (
    GENERIC_RESET_FAILURE,
)
from apis.auth.utils.text_code_utils import generate_and_send_code_to_user
from apis.auth.utils.utils import get_password_hash

from conftest import FORM_CONTENT_TYPE

VALID_CODE = "a-strong-single-use-reset-token"


def _customer(test_db, code=None, **kwargs):
    user = User(
        username="resetme",
        password=get_password_hash("correct-horse-battery"),
        first_name="Reset",
        last_name="Me",
        phone_number="5550001",
        role=UserRole.CUSTOMER,
        **kwargs,
    )
    test_db.add(user)
    test_db.commit()
    return user


def test_reset_code_is_not_stored_in_plaintext(test_db):
    user = _customer(test_db)
    generate_and_send_code_to_user(user, test_db)

    stored = test_db.query(User).filter(User.username == "resetme").first()
    assert stored.reset_password_code is not None
    # A SHA-256 digest, not anything that could be replayed as a code.
    assert len(stored.reset_password_code) == 64
    assert int(stored.reset_password_code, 16) is not None


def test_every_confirm_failure_returns_the_same_generic_error(test_db, anon_client):
    from apis.auth.utils.text_code_utils import hash_reset_code

    _customer(
        test_db,
        reset_password_code=hash_reset_code(VALID_CODE),
        reset_password_code_expiry_date=datetime.now() - timedelta(minutes=1),
    )

    cases = [
        {"username": "nobody", "reset_password_code": VALID_CODE},
        {"username": "resetme", "reset_password_code": "wrong-code-entirely"},
        {"username": "resetme", "reset_password_code": VALID_CODE},  # expired
    ]
    for case in cases:
        response = anon_client.post(
            "/reset-password/new-password",
            json={**case, "new_password": "another-long-password"},
        )
        assert response.status_code == 400, case
        assert response.json()["detail"] == GENERIC_RESET_FAILURE, case


def test_reset_code_is_single_use(test_db, anon_client):
    from apis.auth.utils.text_code_utils import hash_reset_code

    _customer(
        test_db,
        reset_password_code=hash_reset_code(VALID_CODE),
        reset_password_code_expiry_date=datetime.now() + timedelta(minutes=15),
    )
    payload = {
        "username": "resetme",
        "reset_password_code": VALID_CODE,
        "new_password": "another-long-password",
    }

    assert (
        anon_client.post("/reset-password/new-password", json=payload).status_code
        == 200
    )

    replay = anon_client.post("/reset-password/new-password", json=payload)
    assert replay.status_code == 400
    assert replay.json()["detail"] == GENERIC_RESET_FAILURE


def test_reset_revokes_tokens_issued_before_it(test_db, anon_client):
    from apis.auth.utils.text_code_utils import hash_reset_code

    _customer(
        test_db,
        reset_password_code=hash_reset_code(VALID_CODE),
        reset_password_code_expiry_date=datetime.now() + timedelta(minutes=15),
    )

    token = anon_client.post(
        "/token",
        headers=FORM_CONTENT_TYPE,
        data={
            "grant_type": "password",
            "username": "resetme",
            "password": "correct-horse-battery",
        },
    ).json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}

    assert anon_client.get("/profile", headers=auth).status_code == 200

    anon_client.post(
        "/reset-password/new-password",
        json={
            "username": "resetme",
            "reset_password_code": VALID_CODE,
            "new_password": "another-long-password",
        },
    )

    # The pre-reset token carries the old version and must no longer work.
    assert anon_client.get("/profile", headers=auth).status_code == 401
