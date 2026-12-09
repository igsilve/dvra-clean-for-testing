"""T7376 - the critical controls, asserted as attacks rather than as behaviour.

Every test here performs the thing the control exists to stop and asserts it
is refused, so removing the control makes the test fail rather than merely
changing a response shape. Each names the countermeasure it protects, so a
failure says which control broke rather than only which endpoint did.

The functional suite covers these endpoints working. This module covers them
refusing.
"""

import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from apis.auth.utils.jwt_auth import ALGORITHM
from apis.auth.utils.utils import get_password_hash
from config import settings
from conftest import FORM_CONTENT_TYPE
from db.models import MenuItem, Order, User, UserRole
from sqlalchemy import text


def _claims(username="victim", **overrides):
    now = datetime.now(timezone.utc)
    claims = {
        "sub": username,
        "exp": now + timedelta(minutes=5),
        "iat": now,
        "nbf": now,
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "jti": str(uuid.uuid4()),
        "ver": 0,
    }
    claims.update(overrides)
    return claims


def _seed_victim(test_db, username="victim"):
    user = User(
        username=username,
        password=get_password_hash("correct-horse-battery"),
        first_name="Victim",
        last_name="User",
        phone_number="5550199",
        role=UserRole.CUSTOMER,
    )
    test_db.add(user)
    test_db.commit()
    return user


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


# --- authentication (T7353, T1919, T281) ---


def test_a_token_signed_with_the_wrong_key_is_refused(test_db, anon_client):
    """T7353 - a signature that does not verify must not authenticate, or the
    key establishes nothing."""
    _seed_victim(test_db)
    forged = jwt.encode(_claims(), "attacker-chosen-key", algorithm=ALGORITHM)

    response = anon_client.get("/profile", headers=_bearer(forged))

    assert response.status_code == 401


def test_an_unsigned_token_is_refused(test_db, anon_client):
    """T7353 - `alg: none` carries no signature at all; pinning the accepted
    algorithm is what makes it unacceptable rather than merely unverified."""
    _seed_victim(test_db)
    unsigned = jwt.encode(_claims(), key="", algorithm="none")

    response = anon_client.get("/profile", headers=_bearer(unsigned))

    assert response.status_code == 401


def test_a_token_for_another_audience_is_refused(test_db, anon_client):
    """T1919 - a token minted for a different service must not be replayable
    against this one."""
    _seed_victim(test_db)
    foreign = jwt.encode(
        _claims(aud="some-other-service"), settings.JWT_SECRET_KEY, algorithm=ALGORITHM
    )

    response = anon_client.get("/profile", headers=_bearer(foreign))

    assert response.status_code == 401


def test_an_expired_token_is_refused(test_db, anon_client):
    """T281 - expiry is only a control if it is enforced at verification."""
    _seed_victim(test_db)
    now = datetime.now(timezone.utc)
    stale = jwt.encode(
        _claims(exp=now - timedelta(minutes=1), iat=now - timedelta(minutes=10)),
        settings.JWT_SECRET_KEY,
        algorithm=ALGORITHM,
    )

    response = anon_client.get("/profile", headers=_bearer(stale))

    assert response.status_code == 401


def test_a_token_missing_required_claims_is_refused(test_db, anon_client):
    """T7353 - an absent claim must be rejected rather than treated as an
    absent-but-acceptable one."""
    _seed_victim(test_db)
    thin = jwt.encode({"sub": "victim"}, settings.JWT_SECRET_KEY, algorithm=ALGORITHM)

    response = anon_client.get("/profile", headers=_bearer(thin))

    assert response.status_code == 401


# --- default-deny authorization (T7355, T184) ---


@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/profile"),
        ("get", "/orders"),
        ("get", "/delivery/orders"),
        ("get", "/admin/stats/disk"),
    ],
)
def test_an_unauthenticated_request_is_refused(anon_client, method, path):
    """T7355 - every protected route denies by default; a route that answers
    without credentials never consults an authorization rule at all."""
    response = getattr(anon_client, method)(path)

    assert response.status_code == 401


def test_a_customer_cannot_reach_an_employee_only_feed(customer_client):
    """T184 - authentication is not authorization."""
    response = customer_client.get("/delivery/orders")

    assert response.status_code == 403


def test_a_customer_cannot_change_roles(customer_client):
    """T7355 - privilege assignment is the most valuable route to reach."""
    response = customer_client.put(
        "/users/update_role", json={"username": "customer", "role": "Chef"}
    )

    assert response.status_code == 403


# --- object-level authorization (T378, T7356) ---


def _order_belonging_to_someone_else(test_db):
    other = _seed_victim(test_db, username="someone_else")
    order = Order(
        user_id=other.id,
        delivery_address="12 Somewhere Lane",
        phone_number="5550123",
    )
    test_db.add(order)
    test_db.commit()
    return order


def test_a_valid_id_belonging_to_another_user_is_refused(test_db, customer_client):
    """T7356 - the id is real and the caller is authenticated; only ownership
    separates this from a legitimate read."""
    order = _order_belonging_to_someone_else(test_db)

    response = customer_client.get(f"/orders/{order.id}")

    assert response.status_code == 404


def test_refusal_does_not_reveal_that_the_record_exists(test_db, customer_client):
    """T378 - distinguishable responses for "not yours" and "never existed"
    turn the id space into an enumeration oracle."""
    order = _order_belonging_to_someone_else(test_db)

    not_yours = customer_client.get(f"/orders/{order.id}")
    never_existed = customer_client.get(f"/orders/{order.id + 10_000}")

    assert not_yours.status_code == never_existed.status_code == 404
    assert not_yours.json() == never_existed.json()


# --- mass assignment (T7357) ---


def test_a_privilege_field_cannot_be_smuggled_into_a_profile_update(
    test_db, customer_client
):
    """T7357 - the request model forbids unknown fields, so a field the
    handler never reads cannot be bound by a model that accepts extras."""
    response = customer_client.patch(
        "/profile", json={"first_name": "Mallory", "role": "Chef"}
    )

    assert response.status_code == 422
    stored = test_db.query(User).filter(User.username == "customer").one()
    assert stored.role is UserRole.CUSTOMER


def test_an_unknown_field_is_refused_rather_than_ignored(customer_client):
    """T7357 - silently dropping an unknown field hides both typos and
    probing; neither should look like success."""
    response = customer_client.patch(
        "/profile", json={"first_name": "Mallory", "is_admin": True}
    )

    assert response.status_code == 422


# --- injection (T38, T7359, T7380) ---


@pytest.mark.parametrize(
    "payload",
    [
        "'; DROP TABLE orders; --",
        "' OR '1'='1",
        "admin'--",
        '" OR 1=1 --',
    ],
)
def test_sql_control_characters_are_data_not_syntax(test_db, anon_client, payload):
    """T38, T7359 - the payload is carried as a bound parameter, so it can
    only ever be compared against, never executed."""
    _seed_victim(test_db)

    response = anon_client.post(
        "/token",
        headers=FORM_CONTENT_TYPE,
        data={"username": payload, "password": "anything"},
    )

    assert response.status_code in (400, 401, 422)
    # The table the payload tried to drop is still there and still queryable.
    assert test_db.execute(text("SELECT COUNT(*) FROM orders")).scalar() is not None


@pytest.mark.parametrize(
    "payload",
    [
        "; echo dvra_probe_ok",
        "| echo dvra_probe_ok",
        "$(echo dvra_probe_ok)",
        "`echo dvra_probe_ok`",
        "&& echo dvra_probe_ok",
    ],
)
def test_shell_metacharacters_cannot_reach_a_command(
    test_db, chef_client, payload, mocker
):
    """T7380 - refused at the boundary rather than escaped later, because an
    escaping bug and a missing escape are indistinguishable from outside. The
    caller here is authorized and on the trusted network, so a refusal is the
    input check rather than one of the surrounding guards."""
    mocker.patch("fastapi.Request.client").host = "127.0.0.1"

    response = chef_client.get("/admin/stats/disk", params={"mount": payload})

    assert response.status_code == 400
    assert "dvra_probe_ok" not in response.text


@pytest.mark.parametrize("payload", ["{{ 7 * 7 }}", "${7 * 7}", "<%= 7 * 7 %>"])
def test_template_syntax_is_stored_as_text(test_db, customer_client, payload):
    """T1144 - a template expression must come back as itself. "49" in the
    response would mean the server evaluated it."""
    response = customer_client.patch("/profile", json={"first_name": payload})

    assert response.status_code == 200
    assert "49" not in response.text


def test_markup_in_stored_content_comes_back_escaped(test_db, chef_client):
    """T36 - the response must not carry a live tag, whatever a client does
    with it afterwards."""
    chef_client.put(
        "/menu",
        json={
            "name": "<script>alert(1)</script>",
            "price": 1.0,
            "category": "Dessert",
        },
    )

    response = chef_client.get("/menu")

    assert response.status_code == 200
    assert "<script>" not in response.text


# --- debug and information exposure (T7370, T49, T2139) ---


def test_the_debug_surface_is_not_mounted(anon_client):
    """T7370 - unmounted rather than guarded; an unmounted route cannot be
    reached by a later change to a role check."""
    assert anon_client.get("/debug").status_code == 404


def test_an_error_body_carries_no_internal_detail(test_db, anon_client):
    """T2139 - a rejected request must not describe the stack that rejected
    it."""
    _seed_victim(test_db)

    response = anon_client.get("/profile", headers=_bearer("not-a-token-at-all"))

    assert response.status_code == 401
    for leak in ("Traceback", "sqlalchemy", "jwt.", 'File "', "line "):
        assert leak not in response.text


def test_no_response_advertises_the_server(anon_client):
    """T49 - the banner names the stack and often its version, which is the
    first thing an attack needs."""
    response = anon_client.get("/menu")

    assert "server" not in {header.lower() for header in response.headers}


# --- transport and host (T21, T7362) ---


def test_a_plaintext_request_is_refused(app, test_db):
    """T21 - credentials and personal data must not cross the network in the
    clear, so the refusal has to come before the handler."""
    from fastapi.testclient import TestClient

    with TestClient(app, base_url="http://testserver") as insecure:
        response = insecure.get("/menu")

    assert response.status_code in (400, 403, 426)


def test_an_unexpected_host_is_refused(app, test_db):
    """T7362 - a Host this service does not serve must not be read back into
    a link, a redirect or a password-reset URL."""
    from fastapi.testclient import TestClient

    with TestClient(app, base_url="https://attacker.test") as foreign:
        response = foreign.get("/menu")

    assert response.status_code == 400


# --- rate limiting (T7365) ---


def test_repeated_failed_logins_are_throttled(test_db, anon_client):
    """T7365 - without a limit, an offline-quality guessing rate is available
    online."""
    _seed_victim(test_db)

    statuses = [
        anon_client.post(
            "/token",
            headers=FORM_CONTENT_TYPE,
            data={"username": "victim", "password": f"wrong-{attempt}"},
        ).status_code
        for attempt in range(25)
    ]

    assert 429 in statuses, statuses
