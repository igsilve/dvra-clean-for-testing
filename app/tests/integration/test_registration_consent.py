import pytest
from db.models import User

BASE_PAYLOAD = {
    "username": "consenting_user",
    "password": "correct-horse-battery",
    "phone_number": "5551234567",
    "first_name": "Con",
    "last_name": "Senting",
    "privacy_notice_version": "2026-01",
    "consent_to_processing": True,
}


def _payload(**overrides):
    payload = dict(BASE_PAYLOAD)
    payload.update(overrides)
    return payload


def test_registration_records_consent_evidence(test_db, anon_client):
    response = anon_client.post("/register", json=_payload())

    assert response.status_code == 201

    user = test_db.query(User).filter(User.username == "consenting_user").one()
    assert user.consent_to_processing is True
    assert user.consent_granted_at is not None
    assert user.privacy_notice_version == "2026-01"


def test_registration_without_consent_is_rejected(test_db, anon_client):
    response = anon_client.post(
        "/register", json=_payload(consent_to_processing=False)
    )

    assert response.status_code == 422
    assert test_db.query(User).filter(User.username == "consenting_user").first() is None


def test_consent_is_not_inferred_from_an_absent_field(test_db, anon_client):
    payload = _payload()
    del payload["consent_to_processing"]

    response = anon_client.post("/register", json=payload)

    assert response.status_code == 422


def test_privacy_notice_version_is_required(test_db, anon_client):
    payload = _payload()
    del payload["privacy_notice_version"]

    assert anon_client.post("/register", json=payload).status_code == 422


def test_consent_defaults_to_false_on_the_record(test_db):
    """A user created outside the registration flow has not consented."""
    user = User(
        username="seeded",
        password="x",
        first_name="S",
        last_name="",
        phone_number="5559998888",
    )
    test_db.add(user)
    test_db.commit()

    assert user.consent_to_processing is False
    assert user.consent_granted_at is None


@pytest.mark.parametrize("phone", ["not-a-number", "123", "+" + "9" * 20])
def test_phone_number_format_is_constrained(test_db, anon_client, phone):
    assert anon_client.post(
        "/register", json=_payload(phone_number=phone)
    ).status_code == 422
