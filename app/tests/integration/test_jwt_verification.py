import base64
import json
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from config import settings
from db.models import User, UserRole

from apis.auth.utils.jwt_auth import ALGORITHM
from apis.auth.utils.utils import get_password_hash

from conftest import FORM_CONTENT_TYPE


def _claims_without_verifying(token):
    """Read the payload without checking it; these tests inspect what the
    issuer put in the token, which is a separate question from whether the
    verifier would accept it."""
    return jwt.decode(
        token,
        options={"verify_signature": False},
        algorithms=[ALGORITHM],
    )


def _claims(**overrides):
    now = datetime.now(timezone.utc)
    claims = {
        "sub": "tokenuser",
        "ver": 0,
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(minutes=5),
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "jti": str(uuid.uuid4()),
    }
    claims.update(overrides)
    return claims


def _seed(test_db):
    user = User(
        username="tokenuser",
        password=get_password_hash("correct-horse-battery"),
        first_name="Token",
        last_name="User",
        phone_number="5551234",
        role=UserRole.CUSTOMER,
    )
    test_db.add(user)
    test_db.commit()
    return user


def _get_profile(client, token):
    return client.get("/profile", headers={"Authorization": f"Bearer {token}"})


def test_correctly_signed_token_is_accepted(anon_client, test_db):
    _seed(test_db)
    token = jwt.encode(_claims(), settings.JWT_SECRET_KEY, algorithm=ALGORITHM)

    assert _get_profile(anon_client, token).status_code == 200


def test_token_signed_with_wrong_key_returns_401(anon_client, test_db):
    _seed(test_db)
    token = jwt.encode(_claims(), "attacker-chosen-key", algorithm=ALGORITHM)

    assert _get_profile(anon_client, token).status_code == 401


def test_tampered_payload_returns_401(anon_client, test_db):
    _seed(test_db)
    token = jwt.encode(_claims(), settings.JWT_SECRET_KEY, algorithm=ALGORITHM)

    header, payload, signature = token.split(".")
    decoded = json.loads(base64.urlsafe_b64decode(payload + "=="))
    decoded["sub"] = "chef"
    tampered = (
        base64.urlsafe_b64encode(json.dumps(decoded).encode()).rstrip(b"=").decode()
    )

    assert (
        _get_profile(anon_client, f"{header}.{tampered}.{signature}").status_code == 401
    )


def test_alg_none_token_returns_401(anon_client, test_db):
    _seed(test_db)

    def segment(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    claims = _claims()
    for time_claim in ("iat", "nbf", "exp"):
        claims[time_claim] = int(claims[time_claim].timestamp())
    unsigned = f"{segment({'alg': 'none', 'typ': 'JWT'})}.{segment(claims)}."

    assert _get_profile(anon_client, unsigned).status_code == 401


def test_expired_token_returns_401(anon_client, test_db):
    _seed(test_db)
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    token = jwt.encode(
        _claims(iat=past, exp=past + timedelta(minutes=5)),
        settings.JWT_SECRET_KEY,
        algorithm=ALGORITHM,
    )

    assert _get_profile(anon_client, token).status_code == 401


def test_issued_token_carries_all_required_claims(anon_client, test_db):
    _seed(test_db)

    token = anon_client.post(
        "/token",
        headers=FORM_CONTENT_TYPE,
        data={
            "grant_type": "password",
            "username": "tokenuser",
            "password": "correct-horse-battery",
        },
    ).json()["access_token"]

    claims = _claims_without_verifying(token)
    for required in ("iss", "aud", "iat", "nbf", "exp", "sub", "jti"):
        assert required in claims, required

    # Lifetime must be 15 minutes or less.
    assert claims["exp"] - claims["iat"] <= 15 * 60


def test_two_tokens_get_distinct_jti(anon_client, test_db):
    _seed(test_db)
    creds = {
        "grant_type": "password",
        "username": "tokenuser",
        "password": "correct-horse-battery",
    }

    first = anon_client.post("/token", headers=FORM_CONTENT_TYPE, data=creds).json()[
        "access_token"
    ]
    second = anon_client.post("/token", headers=FORM_CONTENT_TYPE, data=creds).json()[
        "access_token"
    ]

    assert (
        _claims_without_verifying(first)["jti"]
        != _claims_without_verifying(second)["jti"]
    )


def test_revoked_jti_is_rejected_before_expiry(anon_client, test_db):
    import token_revocation

    _seed(test_db)
    token = jwt.encode(_claims(), settings.JWT_SECRET_KEY, algorithm=ALGORITHM)
    claims = _claims_without_verifying(token)

    assert _get_profile(anon_client, token).status_code == 200

    token_revocation.revoke(test_db, claims["jti"], claims["exp"])

    # Still well within its lifetime, but withdrawn.
    assert _get_profile(anon_client, token).status_code == 401


def test_a_public_key_cannot_be_used_as_an_hmac_secret():
    """The verification library was changed for this: the previous one
    accepted a DER-encoded public key as an HMAC secret, so anyone holding the
    service's public key could mint tokens it would accept. Holding a public
    key is not a secret, so this has to be refused outright."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    public_key = (
        rsa.generate_private_key(public_exponent=65537, key_size=2048)
        .public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )

    with pytest.raises(jwt.exceptions.InvalidKeyError):
        jwt.encode(_claims(), public_key, algorithm=ALGORITHM)


def test_an_unsigned_token_is_rejected(anon_client, test_db):
    """`alg: none` carries no signature at all; pinning the algorithm list is
    what makes it unacceptable rather than merely unverified."""
    _seed(test_db)
    unsigned = jwt.encode(_claims(), key="", algorithm="none")

    assert _get_profile(anon_client, unsigned).status_code == 401
