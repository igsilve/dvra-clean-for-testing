import jwt
import datetime
import re
import uuid

import token_revocation
from config import settings
from db.models import RevokedToken, User, UserRole

from apis.auth.utils.jwt_auth import ALGORITHM
from apis.auth.utils.utils import get_password_hash


def _seed(test_db):
    user = User(
        username="logoutuser",
        password=get_password_hash("correct-horse-battery"),
        first_name="Logout",
        last_name="User",
        phone_number="5559876",
        role=UserRole.CUSTOMER,
    )
    test_db.add(user)
    test_db.commit()
    return user


def _token():
    now = datetime.datetime.now(datetime.timezone.utc)
    return jwt.encode(
        {
            "sub": "logoutuser",
            "ver": 0,
            "iat": now,
            "nbf": now,
            "exp": now + datetime.timedelta(minutes=5),
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
            "jti": str(uuid.uuid4()),
        },
        settings.JWT_SECRET_KEY,
        algorithm=ALGORITHM,
    )


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_logout_requires_authentication(anon_client):
    assert anon_client.post("/logout").status_code == 401


def test_logout_revokes_the_presented_token(test_db, anon_client):
    _seed(test_db)
    token = _token()

    assert anon_client.post("/logout", headers=_auth(token)).status_code == 200

    assert test_db.query(RevokedToken).count() == 1


def test_token_issued_before_logout_is_rejected(test_db, anon_client):
    _seed(test_db)
    token = _token()

    assert anon_client.get("/profile", headers=_auth(token)).status_code == 200

    anon_client.post("/logout", headers=_auth(token))

    # Same token, still well inside its lifetime.
    assert anon_client.get("/profile", headers=_auth(token)).status_code == 401


def test_logout_response_tells_the_client_to_clear_data(test_db, anon_client):
    _seed(test_db)

    response = anon_client.post("/logout", headers=_auth(_token()))

    assert response.headers["clear-site-data"] == '"cache", "cookies", "storage"'
    assert response.headers["cache-control"] == "no-store"


def test_logout_deletes_cookies_with_matching_attributes(test_db, anon_client):
    _seed(test_db)

    response = anon_client.post("/logout", headers=_auth(_token()))

    raw = response.headers["set-cookie"]

    for name in ("session_id", "csrf_token"):
        match = re.search(rf'{name}="";(.*?Secure)', raw)
        assert match is not None, f"{name} was not cleared"

        attributes = match.group(1)
        assert "Max-Age=0" in attributes
        # Attributes must match those used when the cookie was written, or the
        # browser keeps the original alongside this one.
        assert "Path=/" in attributes
        assert "SameSite=strict" in attributes


def test_logging_out_twice_rejects_the_second_attempt(test_db, anon_client):
    _seed(test_db)
    token = _token()

    assert anon_client.post("/logout", headers=_auth(token)).status_code == 200
    # Second call presents an already-revoked token.
    assert anon_client.post("/logout", headers=_auth(token)).status_code == 401


def test_expired_entries_are_pruned(test_db):
    stale = datetime.datetime.utcnow() - datetime.timedelta(hours=1)
    live = datetime.datetime.utcnow() + datetime.timedelta(hours=1)
    test_db.add(RevokedToken(jti="stale", expires_at=stale))
    test_db.add(RevokedToken(jti="live", expires_at=live))
    test_db.commit()

    assert token_revocation.purge_expired(test_db) == 1

    assert {row.jti for row in test_db.query(RevokedToken).all()} == {"live"}


def test_revocation_is_durable_not_per_process(test_db, anon_client):
    """A per-process list would forget this; the table does not."""
    _seed(test_db)
    anon_client.post("/logout", headers=_auth(_token()))

    test_db.expire_all()
    jti = test_db.query(RevokedToken).one().jti
    assert token_revocation.is_revoked(test_db, jti) is True
