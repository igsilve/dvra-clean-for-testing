"""Security regression tests.

Each test asserts a security control and is named with the countermeasure it
protects, so removing a control fails a test that says why it mattered. These
are deliberately separate from the functional suite: a functional test asserts
that the happy path works, which is exactly what an attacker is not doing.
"""

import ast
import asyncio
import base64
import io
import json
import logging
import os
import ssl
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from jose import jwt
from PIL import Image

from apis.auth.utils import verify_password
from apis.auth.utils.jwt_auth import ALGORITHM
from audit import JsonFormatter, audit
from config import settings
from db.models import User, UserRole

APP_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# --------------------------------------------------------------------------
# Authentication: token verification (T7353, T1919, T7369)
# --------------------------------------------------------------------------


@pytest.fixture
def victim(test_db):
    """A real account for a forged token to impersonate.

    Without this the token's subject would not resolve to any user and the
    request would be refused for that reason instead, so the test would pass
    even with signature verification switched off.
    """
    from apis.auth.utils import get_password_hash

    user = User(
        username="victim-chef",
        password=get_password_hash("a-long-enough-password"),
        first_name="Victim",
        last_name="Chef",
        phone_number="5559999",
        role=UserRole.CHEF,
    )
    test_db.add(user)
    test_db.commit()
    return user


def session_claims(user, **overrides):
    """The claim set a genuine login produces, so forgery tests vary one thing.

    Each test below overrides exactly the claim or the key it is about; every
    other claim stays valid. That is what makes a 401 attributable to the
    control under test rather than to an incidentally malformed token.
    """
    now = datetime.now(timezone.utc)
    claims = {
        "sub": user.username,
        "ver": user.token_version,
        "aud": settings.JWT_AUDIENCE,
        "iss": settings.JWT_ISSUER,
        "iat": now,
        "exp": now + timedelta(minutes=5),
    }
    for key, value in overrides.items():
        if value is _ABSENT:
            claims.pop(key, None)
        else:
            claims[key] = value
    return claims


_ABSENT = object()


def test_a_correctly_signed_token_does_authenticate(test_db, anon_client, victim):
    """Control case: the forged-token tests below must fail for the right reason."""
    valid = jwt.encode(
        session_claims(victim), settings.JWT_SECRET_KEY, algorithm=ALGORITHM
    )
    r = anon_client.get("/profile", headers={"Authorization": f"Bearer {valid}"})
    assert r.status_code == 200


def test_forged_token_is_rejected(test_db, anon_client, victim):
    """A token signed with the wrong key must not authenticate (T7353)."""
    forged = jwt.encode(
        session_claims(victim),
        "wrong-key-wrong-key-wrong-key-wrong",
        algorithm=ALGORITHM,
    )
    r = anon_client.get("/profile", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


def test_unsigned_token_is_rejected(test_db, anon_client, victim):
    """alg=none must not authenticate (T7353)."""
    claims = session_claims(victim)
    claims["exp"] = int(claims["exp"].timestamp())
    claims["iat"] = int(claims["iat"].timestamp())

    header = base64.urlsafe_b64encode(
        json.dumps({"alg": "none", "typ": "JWT"}).encode()
    ).rstrip(b"=")
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=")
    unsigned = f"{header.decode()}.{payload.decode()}."

    r = anon_client.get("/profile", headers={"Authorization": f"Bearer {unsigned}"})
    assert r.status_code == 401


def test_token_without_expiry_is_rejected(test_db, anon_client, victim):
    """A token that never expires must not authenticate (T7353)."""
    no_exp = jwt.encode(
        session_claims(victim, exp=_ABSENT),
        settings.JWT_SECRET_KEY,
        algorithm=ALGORITHM,
    )
    r = anon_client.get("/profile", headers={"Authorization": f"Bearer {no_exp}"})
    assert r.status_code == 401


def test_expired_token_is_rejected(test_db, anon_client, victim):
    """An expired token must not authenticate (T7353)."""
    expired = jwt.encode(
        session_claims(
            victim, exp=datetime.now(timezone.utc) - timedelta(minutes=1)
        ),
        settings.JWT_SECRET_KEY,
        algorithm=ALGORITHM,
    )
    r = anon_client.get("/profile", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401


@pytest.mark.parametrize("claim", ["aud", "iss", "sub", "iat"])
def test_token_missing_a_required_claim_is_rejected(
    test_db, anon_client, victim, claim
):
    """A missing claim must fail closed, not skip its check (T7353, T1919)."""
    token = jwt.encode(
        session_claims(victim, **{claim: _ABSENT}),
        settings.JWT_SECRET_KEY,
        algorithm=ALGORITHM,
    )
    r = anon_client.get("/profile", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


@pytest.mark.parametrize(
    "claim,value",
    [("aud", "some-other-api"), ("iss", "some-other-issuer")],
)
def test_token_for_another_audience_or_issuer_is_rejected(
    test_db, anon_client, victim, claim, value
):
    """A correctly signed token still must be addressed to us (T7353, T1919)."""
    token = jwt.encode(
        session_claims(victim, **{claim: value}),
        settings.JWT_SECRET_KEY,
        algorithm=ALGORITHM,
    )
    r = anon_client.get("/profile", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_tampered_payload_is_rejected(test_db, anon_client, victim):
    """Editing a claim in a signed token must invalidate it (T7353)."""
    token = jwt.encode(
        session_claims(victim), settings.JWT_SECRET_KEY, algorithm=ALGORITHM
    )
    header, payload, signature = token.split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
    claims["sub"] = "someone-else"
    swapped = (
        base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    )

    r = anon_client.get(
        "/profile",
        headers={"Authorization": f"Bearer {header}.{swapped}.{signature}"},
    )
    assert r.status_code == 401


def test_missing_credentials_are_rejected(test_db, anon_client):
    """No credential means no access (T7355)."""
    assert anon_client.get("/profile").status_code == 401


# --------------------------------------------------------------------------
# Authorization (T7355)
# --------------------------------------------------------------------------


def test_unauthenticated_delivery_feed_is_refused(test_db, anon_client):
    """The delivery feed exposes every customer's address (T7355)."""
    assert anon_client.get("/delivery/orders").status_code == 401


def test_customer_cannot_read_delivery_feed(test_db, customer_client):
    """include_in_schema=False is not an access control (T7355)."""
    assert customer_client.get("/delivery/orders").status_code == 403


def test_debug_endpoint_requires_credentials(test_db, anon_client):
    """The debug surface discloses the process environment (T7355)."""
    assert anon_client.get("/debug").status_code == 401


def test_debug_router_absent_in_production():
    """The debug router must not be mounted in production at all (T7355).

    ENVIRONMENT is resolved at import time, so this is checked in a fresh
    interpreter rather than by patching the already-imported module.
    """
    env = {
        **os.environ,
        "ENV": "production",
        "DB_BACKEND": "memory",
        "ALLOWED_HOSTS": "api.restaurant.com",
        "JWT_SECRET_KEY": "p" * 48,
        "POSTGRES_PASSWORD": "q" * 24,
        # Production refuses to advertise a cleartext base URL (T21), so the
        # app will not construct at all without this.
        "SERVER_URL": "https://api.restaurant.com/",
    }
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.path.insert(0, '.');"
            "from init_app import init_app;"
            "print('/debug' in [getattr(r, 'path', '') for r in init_app().routes])",
        ],
        cwd=APP_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == "False"


def test_chef_password_reset_requires_a_credential(test_db, anon_client, mocker):
    """A source IP is not a credential (T7355)."""
    mock_client = mocker.patch("fastapi.Request.client")
    mock_client.host = "127.0.0.1"

    # No ADMIN_RESET_TOKEN is configured, so the route fails closed.
    r = anon_client.get("/admin/reset-chef-password")
    assert r.status_code in (401, 404)
    assert "password" not in r.json()


# --------------------------------------------------------------------------
# Mass assignment (T7357)
# --------------------------------------------------------------------------


@pytest.mark.parametrize("field,value", [("role", "Chef"), ("id", 1), ("password", "x")])
def test_cannot_escalate_via_profile_patch(test_db, customer_client, field, value):
    """Unknown fields must be refused, not silently assigned (T7357)."""
    r = customer_client.patch("/profile", json={field: value})
    assert r.status_code == 422

    user = test_db.query(User).filter(User.username == "customer").first()
    assert user.role == UserRole.CUSTOMER


# --------------------------------------------------------------------------
# Injection (T7359, T7380, T43)
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "payload", ["; id", "$(id)", "&& whoami", "| cat /etc/passwd", "`id`"]
)
def test_command_injection_is_blocked(payload):
    """No shell is involved, so metacharacters cannot execute (T7380)."""
    from apis.admin.utils import get_disk_usage

    with pytest.raises(HTTPException) as exc:
        get_disk_usage(payload)
    assert exc.value.status_code == 400


def _grep_app_code(pattern: str) -> str:
    """Search the application tree, excluding this test module's own patterns."""
    hits = subprocess.run(
        [
            "grep",
            "-rnE",
            "--include=*.py",
            "--exclude-dir=tests",
            "--exclude-dir=__pycache__",
            pattern,
            ".",
        ],
        cwd=APP_DIR,
        capture_output=True,
        text=True,
    )
    return hits.stdout


def test_no_shell_true_in_application_code():
    """A shell invocation is never needed here (T7380)."""
    assert _grep_app_code("shell=True") == ""


def test_no_unsafe_deserialization_in_application_code():
    """Untrusted bytes must never be deserialized into objects (T7381)."""
    assert _grep_app_code(r"pickle|marshal|yaml\.load\(") == ""


def test_no_dynamic_code_execution_in_application_code():
    """Request data must never reach eval/exec/os.system (T7380)."""
    assert _grep_app_code(r"\beval\(|\bexec\(|os\.system\(|os\.popen\(") == ""


@pytest.mark.parametrize(
    "payload", ["'; DROP TABLE orders; --", "' OR '1'='1", "OnTheWay'; DELETE FROM users"]
)
def test_delivery_status_injection_is_rejected(payload):
    """The delivery status reaches a query, so it is validated first (T7359)."""
    from apis.orders.services.get_order_status import _resolve_delivery_status

    with pytest.raises(HTTPException) as exc:
        _resolve_delivery_status(payload)
    assert exc.value.status_code == 502


# --------------------------------------------------------------------------
# SSRF and file handling (T7360, T7366, T7381)
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8091/admin/reset-chef-password",
        "https://localhost/admin/reset-chef-password",
        "https://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "https://10.0.0.1/internal",
        "gopher://evil/x",
    ],
)
def test_image_fetch_refuses_non_allowlisted_targets(url):
    """An image URL must not reach internal hosts (T7360)."""
    from apis.menu.utils import _fetch_image_bytes

    with pytest.raises(HTTPException) as exc:
        _fetch_image_bytes(url)
    assert exc.value.status_code in (400, 413)


@pytest.mark.parametrize(
    "raw",
    [
        b"<html><script>alert(1)</script></html>",
        b"\x7fELF" + b"\x00" * 300,
        b"PK\x03\x04" + b"\x00" * 300,
        b"\x89PNG\r\n\x1a\n",
    ],
)
def test_non_image_content_is_rejected(raw):
    """Only real images may be stored (T7366, T7381)."""
    from apis.menu.utils import _validated_image_base64

    with pytest.raises(HTTPException) as exc:
        _validated_image_base64(raw)
    assert exc.value.status_code in (400, 413)


def test_stored_image_is_always_re_encoded():
    """A trailing payload must not survive into storage (T7366, T7381)."""
    from apis.menu.utils import _validated_image_base64

    buf = io.BytesIO()
    Image.new("RGB", (16, 16), "blue").save(buf, format="PNG")
    polyglot = buf.getvalue() + b"<?php system($_GET[0]); ?>"

    stored = base64.b64decode(_validated_image_base64(polyglot))

    assert b"php" not in stored
    assert stored != polyglot
    assert Image.open(io.BytesIO(stored)).format == "JPEG"


def test_oversized_image_is_rejected():
    """A byte ceiling bounds memory use (T7364, T7366)."""
    from apis.menu.utils import MAX_IMAGE_BYTES, _validated_image_base64

    with pytest.raises(HTTPException) as exc:
        _validated_image_base64(b"\x00" * (MAX_IMAGE_BYTES + 1))
    assert exc.value.status_code == 413


# --------------------------------------------------------------------------
# Transport and headers (T7362)
# --------------------------------------------------------------------------


def test_unexpected_host_header_is_refused(test_db, anon_client):
    """A poisoned Host must not be reflected into generated links (T7362)."""
    r = anon_client.get("/healthcheck", headers={"Host": "evil.attacker.com"})
    assert r.status_code == 400


def test_security_headers_are_present(test_db, anon_client):
    """Sniffing and referrer leakage are closed off by default (T7362)."""
    r = anon_client.get("/healthcheck")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"


def test_static_mount_does_not_escape_its_root(test_db, anon_client):
    """The static tree must not serve source or configuration (T7379)."""
    for path in ["/static/../config.py", "/static/%2e%2e/config.py"]:
        assert anon_client.get(path).status_code == 404


# --------------------------------------------------------------------------
# Logging (T7371)
# --------------------------------------------------------------------------


def test_request_id_is_returned_for_correlation(test_db, anon_client):
    """Every response must be correlatable to a log record (T7371)."""
    r = anon_client.get("/healthcheck")
    assert r.headers.get("x-request-id")


def test_audit_log_never_records_secrets(caplog):
    """A log is a lower-trust store than the database (T7371)."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())

    root = logging.getLogger()
    previous = root.handlers
    root.handlers = [handler]
    try:
        audit(
            "login_failed",
            username="hhm",
            password="hunter2",
            token="eyJhbGciOi.secret",
            reset_password_code="1234",
            phone_number="+15051460190",
        )
    finally:
        root.handlers = previous

    line = stream.getvalue().strip()
    record = json.loads(line)  # must be structured, not free text

    assert record["event"] == "login_failed"
    assert record["username"] == "hhm"
    for secret in ("hunter2", "eyJhbGciOi.secret", "1234", "15051460190"):
        assert secret not in line


def test_reset_code_is_not_logged():
    """The reset code is a live credential (T7371)."""
    from apis.auth.utils.utils import send_code_to_phone_number

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    previous = root.handlers
    root.handlers = [handler]
    try:
        send_code_to_phone_number("+15051460190", "7391")
    finally:
        root.handlers = previous

    assert "7391" not in stream.getvalue()
    assert "15051460190" not in stream.getvalue()


# --------------------------------------------------------------------------
# Account enumeration and rate limiting (T7365)
# --------------------------------------------------------------------------


def test_password_reset_does_not_reveal_whether_an_account_exists(
    test_db, anon_client
):
    """The reset endpoint must not be an enumeration oracle (T7365)."""
    from apis.auth.utils import get_password_hash

    test_db.add(
        User(
            username="realcustomer",
            password=get_password_hash("password"),
            first_name="Real",
            last_name="Customer",
            phone_number="5550001",
            role=UserRole.CUSTOMER,
        )
    )
    test_db.add(
        User(
            username="realemployee",
            password=get_password_hash("password"),
            first_name="Real",
            last_name="Employee",
            phone_number="5550002",
            role=UserRole.EMPLOYEE,
        )
    )
    test_db.commit()

    responses = [
        anon_client.post("/reset-password", json={"username": name})
        for name in ("realcustomer", "realemployee", "doesnotexist")
    ]

    assert len({r.status_code for r in responses}) == 1
    assert len({r.text for r in responses}) == 1


def test_credential_routes_declare_a_rate_limit():
    """An unthrottled login permits credential stuffing (T7365)."""
    hits = subprocess.run(
        ["grep", "-rln", "@limiter.limit", "apis/auth/services"],
        cwd=APP_DIR,
        capture_output=True,
        text=True,
    )
    limited = set(hits.stdout.split())
    for route_module in (
        "apis/auth/services/get_token_service.py",
        "apis/auth/services/register_user_service.py",
        "apis/auth/services/reset_password_service.py",
        "apis/auth/services/reset_password_new_password_service.py",
    ):
        assert route_module in limited, f"{route_module} has no rate limit"


# --------------------------------------------------------------------------
# Consent (T178, T604)
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {},  # consent fields absent entirely
        {"consent_to_processing": False, "privacy_notice_version": "v1"},
        {"consent_to_processing": True},  # no notice version
    ],
)
def test_registration_requires_explicit_versioned_consent(test_db, anon_client, body):
    """Consent is never inferred from a missing field (T178)."""
    payload = {
        "username": "newperson",
        "password": "a-long-enough-password",
        "phone_number": "5551234",
        "first_name": "New",
        "last_name": "Person",
        **body,
    }
    assert anon_client.post("/register", json=payload).status_code == 422


def test_consent_withdrawal_erases_personal_data(test_db, customer_client):
    """Withdrawal must actually remove the personal data (T604)."""
    r = customer_client.post("/profile/withdraw-consent")
    assert r.status_code == 200

    test_db.expire_all()
    user = test_db.query(User).filter(User.id == 3).first()

    assert user.consent_to_processing is False
    assert user.consent_withdrawn_at is not None
    assert user.processing_restricted is True
    assert user.first_name is None
    assert user.last_name is None
    assert "customer" not in user.username
    assert user.phone_number == f"erased-{user.id}"


def test_consent_withdrawal_requires_authentication(test_db, anon_client):
    """Withdrawal must only ever affect the caller's own record (T604)."""
    assert anon_client.post("/profile/withdraw-consent").status_code == 401


# --------------------------------------------------------------------------
# Secrets and dependencies (T7369, T186)
# --------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["", "changeme", "secret", "short"])
def test_production_refuses_weak_or_missing_jwt_secret(value):
    """A guessable signing key makes every token forgeable (T7369, T186)."""
    env = {**os.environ, "ENV": "production", "JWT_SECRET_KEY": value}
    env.pop("JWT_SECRET_KEY_FILE", None)

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.path.insert(0, '.');"
            "from config import settings; settings.JWT_SECRET_KEY",
        ],
        cwd=APP_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode != 0
    assert "RuntimeError" in result.stderr


def test_startup_blocks_unpatched_dependencies():
    """A known-vulnerable dependency must stop startup, not be discovered later (T186)."""
    import dependency_guard

    original = dependency_guard.MINIMUM_PATCHED_VERSIONS
    try:
        dependency_guard.MINIMUM_PATCHED_VERSIONS = {"requests": "999.0.0"}
        with pytest.raises(RuntimeError):
            dependency_guard.assert_patched_dependencies()
    finally:
        dependency_guard.MINIMUM_PATCHED_VERSIONS = original

    # And the real set must currently be clean.
    assert dependency_guard.get_unpatched_packages() == []


# ---------------------------------------------------------------------------
# Password reset lifecycle (T2)
# ---------------------------------------------------------------------------


@pytest.fixture
def reset_candidate(test_db):
    """A customer with a live reset code, and the plaintext code to submit."""
    from apis.auth.utils import get_password_hash
    from apis.auth.utils.text_code_utils import hash_reset_code

    code = "246813"
    user = User(
        username="reset-customer",
        password=get_password_hash("original-password"),
        first_name="Reset",
        last_name="Customer",
        phone_number="5551234",
        role=UserRole.CUSTOMER,
        reset_password_code=hash_reset_code(code),
        reset_password_code_expiry_date=datetime.now() + timedelta(minutes=15),
    )
    test_db.add(user)
    test_db.commit()
    return user, code


def test_reset_code_is_not_stored_in_plaintext(test_db, anon_client):
    """A database dump must not yield usable reset codes (T2)."""
    from apis.auth.utils import get_password_hash

    user = User(
        username="plaintext-check",
        password=get_password_hash("original-password"),
        first_name="P",
        last_name="C",
        phone_number="5557777",
        role=UserRole.CUSTOMER,
    )
    test_db.add(user)
    test_db.commit()

    anon_client.post("/reset-password", json={"username": "plaintext-check"})
    test_db.refresh(user)

    stored = user.reset_password_code
    assert stored
    # A digest, not the six digits that were sent to the phone.
    assert not stored.isdigit()
    assert len(stored) == 64


def test_reset_code_is_single_use(test_db, anon_client, reset_candidate):
    """Replaying a consumed code must not change the password again (T2)."""
    user, code = reset_candidate
    body = {
        "username": user.username,
        "reset_password_code": code,
        "new_password": "first-new-password",
    }
    assert anon_client.post("/reset-password/new-password", json=body).status_code == 200

    replay = dict(body, new_password="second-new-password")
    assert anon_client.post("/reset-password/new-password", json=replay).status_code == 400

    test_db.refresh(user)
    assert verify_password("first-new-password", user.password)
    assert not verify_password("second-new-password", user.password)


def test_reset_code_guessing_is_capped(test_db, anon_client, reset_candidate):
    """A six-digit code needs a server-side attempt budget (T2)."""
    from apis.auth.utils.text_code_utils import MAX_ATTEMPTS

    user, code = reset_candidate
    for _ in range(MAX_ATTEMPTS):
        r = anon_client.post(
            "/reset-password/new-password",
            json={
                "username": user.username,
                "reset_password_code": "000000",
                "new_password": "attacker-password",
            },
        )
        assert r.status_code == 400

    # The budget is spent, so even the real code is now refused.
    r = anon_client.post(
        "/reset-password/new-password",
        json={
            "username": user.username,
            "reset_password_code": code,
            "new_password": "attacker-password",
        },
    )
    assert r.status_code == 400
    test_db.refresh(user)
    assert verify_password("original-password", user.password)


def test_reset_failures_are_indistinguishable(test_db, anon_client, reset_candidate):
    """Failure reasons must not reveal account or reset state (T2)."""
    user, _ = reset_candidate
    responses = [
        anon_client.post(
            "/reset-password/new-password",
            json={
                "username": username,
                "reset_password_code": "000000",
                "new_password": "irrelevant-password",
            },
        )
        for username in ("no-such-account", user.username, "plaintext-check")
    ]
    assert {r.status_code for r in responses} == {400}
    assert len({r.json()["detail"] for r in responses}) == 1


def test_reset_revokes_existing_sessions(test_db, anon_client, reset_candidate):
    """A reset must end sessions that predate it (T2, T20)."""
    user, code = reset_candidate
    old_token = jwt.encode(
        session_claims(user), settings.JWT_SECRET_KEY, algorithm=ALGORITHM
    )
    auth = {"Authorization": f"Bearer {old_token}"}
    assert anon_client.get("/profile", headers=auth).status_code == 200

    anon_client.post(
        "/reset-password/new-password",
        json={
            "username": user.username,
            "reset_password_code": code,
            "new_password": "brand-new-password",
        },
    )

    assert anon_client.get("/profile", headers=auth).status_code == 401


# ---------------------------------------------------------------------------
# Session identity and rotation (T20)
# ---------------------------------------------------------------------------


def test_each_login_issues_a_distinct_token(test_db, customer_client):
    """Two sessions must never share an identifier (T20)."""
    form = {"grant_type": "password", "username": "customer", "password": "password"}
    first = customer_client.post("/token", data=form).json()["access_token"]
    second = customer_client.post("/token", data=form).json()["access_token"]

    assert first != second
    claims = [
        jwt.decode(
            t,
            settings.JWT_SECRET_KEY,
            algorithms=[ALGORITHM],
            audience=settings.JWT_AUDIENCE,
            issuer=settings.JWT_ISSUER,
        )
        for t in (first, second)
    ]
    jtis = {c["jti"] for c in claims}
    assert len(jtis) == 2
    # Server-generated and long enough not to be guessable.
    assert all(len(j) >= 32 for j in jtis)


def test_client_cannot_choose_its_own_session_identifier(test_db, anon_client, victim):
    """A self-asserted jti must not create an authenticated session (T20)."""
    chosen = jwt.encode(
        session_claims(victim, jti="attacker-chosen-session-id"),
        "not-the-server-key-not-the-server-key",
        algorithm=ALGORITHM,
    )
    r = anon_client.get("/profile", headers={"Authorization": f"Bearer {chosen}"})
    assert r.status_code == 401


def test_role_change_retires_existing_sessions(test_db, anon_client, victim):
    """A privilege change must not be straddled by an older session (T20).

    The Chef acts here because only a Chef may change roles (T184), and the
    target is a separate customer because a Chef's own role is immutable
    through this endpoint.
    """
    from apis.auth.utils import get_password_hash

    target = User(
        username="role-target",
        password=get_password_hash("a-long-enough-password"),
        first_name="Role",
        last_name="Target",
        phone_number="5558888",
        role=UserRole.CUSTOMER,
    )
    test_db.add(target)
    test_db.commit()

    chef_auth = {
        "Authorization": "Bearer "
        + jwt.encode(session_claims(victim), settings.JWT_SECRET_KEY, algorithm=ALGORITHM)
    }
    target_auth = {
        "Authorization": "Bearer "
        + jwt.encode(session_claims(target), settings.JWT_SECRET_KEY, algorithm=ALGORITHM)
    }
    assert anon_client.get("/profile", headers=target_auth).status_code == 200

    r = anon_client.put(
        "/users/update_role",
        headers=chef_auth,
        json={"username": target.username, "role": UserRole.EMPLOYEE.value},
    )
    assert r.status_code == 200

    # The promoted user's pre-existing session no longer works.
    assert anon_client.get("/profile", headers=target_auth).status_code == 401


# ---------------------------------------------------------------------------
# JWT issuance hygiene (T1919)
# ---------------------------------------------------------------------------


def test_token_carries_no_sensitive_claims(test_db, customer_client):
    """A signed token is readable by anyone holding it (T1919).

    JWS gives integrity, not confidentiality, so nothing in here may be
    something the bearer should not already know. Authorization data in
    particular stays out: role is read from the database per request, so a
    token cannot carry a stale or elevated role.
    """
    form = {"grant_type": "password", "username": "customer", "password": "password"}
    token = customer_client.post("/token", data=form).json()["access_token"]
    claims = jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[ALGORITHM],
        audience=settings.JWT_AUDIENCE,
        issuer=settings.JWT_ISSUER,
    )

    assert set(claims) == {"sub", "ver", "aud", "iss", "iat", "exp", "jti"}
    for forbidden in ("role", "password", "phone_number", "first_name", "is_admin"):
        assert forbidden not in claims


def test_token_lifetime_is_bounded(test_db, customer_client):
    """A session must not be effectively permanent (T1919)."""
    form = {"grant_type": "password", "username": "customer", "password": "password"}
    token = customer_client.post("/token", data=form).json()["access_token"]
    claims = jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[ALGORITHM],
        audience=settings.JWT_AUDIENCE,
        issuer=settings.JWT_ISSUER,
    )
    lifetime = claims["exp"] - claims["iat"]
    assert 0 < lifetime <= 60 * 60, lifetime


def test_verification_never_trusts_the_token_header():
    """Algorithm and key selection must come from code, not the token (T1919)."""
    # No unverified header inspection, and no kid-driven key lookup.
    assert _grep_app_code(r"get_unverified_header|get_unverified_claims|\bkid\b") == ""
    # The pinned algorithm is a constant, not read from the token.
    jwt_auth = os.path.join(APP_DIR, "apis", "auth", "utils", "jwt_auth.py")
    with open(jwt_auth) as handle:
        assert "algorithms=[ALGORITHM]" in handle.read()


# ---------------------------------------------------------------------------
# HTTP server configuration (T35)
# ---------------------------------------------------------------------------


def test_no_response_discloses_the_stack(test_db, anon_client):
    """Version banners tell an attacker which advisories to try (T35)."""
    for path in ("/healthcheck", "/menu", "/does-not-exist"):
        headers = {k.lower(): v for k, v in anon_client.get(path).headers.items()}
        for banner in ("x-powered-by", "server", "x-aspnet-version", "x-runtime"):
            assert banner not in headers, (path, banner, headers.get(banner))


def test_healthcheck_body_discloses_nothing(test_db, anon_client):
    """A liveness probe must not become a version oracle (T35)."""
    assert anon_client.get("/healthcheck").json() == {"ok": True}


def test_server_is_configured_for_production():
    """Development server settings must not be the deployed ones (T35)."""
    import yaml

    compose = os.path.join(os.path.dirname(APP_DIR), "docker-compose.yml")
    with open(compose) as handle:
        spec = yaml.safe_load(handle)

    web = spec["services"]["web"]
    command = " ".join(web["command"].split())

    assert "--reload" not in command
    for required in (
        "--workers",
        "--limit-concurrency",
        "--limit-max-requests",
        "--timeout-keep-alive",
        "--no-server-header",
    ):
        assert required in command, required

    # Nothing proxies traffic here, so forwarded headers must not be trusted:
    # they would let a client choose the address the rate limits key on.
    assert "--no-proxy-headers" in command
    assert '--forwarded-allow-ips "*"' not in command

    # Source is mounted read-only, and the port is not exposed off-host.
    assert all(volume.endswith(":ro") for volume in web["volumes"])
    assert all(port.startswith("127.0.0.1:") for port in web["ports"])


# ---------------------------------------------------------------------------
# Deny-by-default route authorization (T184)
# ---------------------------------------------------------------------------

# Routes that answer unauthenticated callers on purpose. A route absent from
# this set must carry an authentication or role guard, so adding a new
# endpoint without one fails this suite rather than shipping open.
INTENTIONALLY_PUBLIC = {
    ("GET", "/healthcheck"),
    ("GET", "/menu"),
    ("POST", "/register"),
    ("POST", "/token"),
    ("POST", "/reset-password"),
    ("POST", "/reset-password/new-password"),
    # Break-glass chef recovery: refuses unless a loopback caller presents
    # ADMIN_RESET_TOKEN, and 404s when that token is unset (T7355).
    ("GET", "/admin/reset-chef-password"),
}


def _route_guards():
    """Map every (verb, path) to the guards reachable from its dependencies."""
    from fastapi.routing import APIRoute, _IncludedRouter

    from apis.auth.utils.jwt_auth import get_current_user
    from apis.auth.utils.roles_based_auth_checker import RolesBasedAuthChecker
    from init_app import init_app

    def collect(routes, inherited=()):
        for r in routes:
            if isinstance(r, _IncludedRouter):
                # Guards attached via include_router(dependencies=[...]) are
                # applied at match time, so they must be gathered here or a
                # router-level guard looks like no guard at all.
                extra = tuple(r.include_context.dependencies or ())
                yield from collect(r.original_router.routes, inherited + extra)
            elif isinstance(r, APIRoute):
                yield r, inherited
            elif getattr(r, "routes", None):
                yield from collect(r.routes, inherited)

    guards = {}
    for route, inherited in collect(init_app().routes):
        found = []
        stack = [d.dependency for d in inherited if d.dependency is not None]
        queue = [route.dependant]
        while queue:
            dependant = queue.pop()
            stack.append(dependant.call)
            queue.extend(dependant.dependencies)
        for call in stack:
            if call is get_current_user:
                found.append("auth")
            elif isinstance(call, RolesBasedAuthChecker):
                found.append(
                    "roles(%s)" % ",".join(r.value for r in call.required_roles)
                )
            elif getattr(call, "__name__", "") == "require_reset_token":
                found.append("reset-token")
        for verb in route.methods or []:
            if verb not in ("HEAD", "OPTIONS"):
                guards[(verb, route.path)] = sorted(set(found))
    return guards


def test_every_route_is_guarded_or_explicitly_public():
    """Authorization must be deny-by-default across the whole surface (T184)."""
    unguarded = [
        f"{verb} {path}"
        for (verb, path), guards in _route_guards().items()
        if not guards and (verb, path) not in INTENTIONALLY_PUBLIC
    ]
    assert unguarded == [], unguarded


def test_privileged_routes_name_a_role_not_merely_a_login():
    """Staff and admin operations need a role, not any valid token (T184)."""
    expected = {
        ("DELETE", "/menu/{item_id}"): {"Employee", "Chef"},
        ("PUT", "/menu/{item_id}"): {"Employee", "Chef"},
        ("PUT", "/menu"): {"Employee", "Chef"},
        ("GET", "/admin/stats/disk"): {"Chef"},
        ("PUT", "/users/update_role"): {"Chef"},
        ("GET", "/debug"): {"Chef"},
        ("GET", "/delivery/orders"): {"Employee"},
    }
    guards = _route_guards()
    for key, roles in expected.items():
        assert key in guards, key
        named = {
            role
            for guard in guards[key]
            if guard.startswith("roles(")
            for role in guard[len("roles(") : -1].split(",")
        }
        assert named == roles, (key, guards[key])


@pytest.mark.parametrize("verb,path", sorted(INTENTIONALLY_PUBLIC))
def test_public_routes_are_a_closed_list(verb, path):
    """The allowlist above must not drift from the real routes (T184)."""
    assert (verb, path) in _route_guards(), f"{verb} {path} no longer exists"


def test_customer_cannot_delete_a_menu_item(test_db, customer_client):
    """Same route, different verb, different permission (T184)."""
    from db.models import MenuItem

    item = MenuItem(
        name="Chicken Burrito", price=10.99, category="", description="", image_base64=""
    )
    test_db.add(item)
    test_db.commit()

    assert customer_client.delete(f"/menu/{item.id}").status_code == 403
    assert test_db.query(MenuItem).filter(MenuItem.id == item.id).first() is not None


def test_customer_cannot_change_roles(test_db, customer_client):
    """Role management is a Chef operation (T184)."""
    from apis.auth.utils import get_password_hash

    target = User(
        username="escalation-target",
        password=get_password_hash("a-long-enough-password"),
        first_name="E",
        last_name="T",
        phone_number="5556666",
        role=UserRole.CUSTOMER,
    )
    test_db.add(target)
    test_db.commit()

    r = customer_client.put(
        "/users/update_role",
        json={"username": target.username, "role": UserRole.EMPLOYEE.value},
    )
    assert r.status_code == 403
    test_db.refresh(target)
    assert target.role == UserRole.CUSTOMER


def test_unknown_role_name_is_rejected(test_db, chef_client):
    """A privilege name must be a known role, not free text (T184)."""
    r = chef_client.put(
        "/users/update_role",
        json={"username": "whoever", "role": "SuperAdmin"},
    )
    assert r.status_code == 422


def test_service_layer_refuses_an_unprivileged_caller(test_db):
    """The check travels with the operation, not the URL (T184).

    A new route, CLI command or background job reaching this function does not
    inherit the route guard, so the function enforces the role itself.
    """
    from apis.menu.utils import delete_menu_item
    from db.models import MenuItem

    item = MenuItem(
        name="Tacos", price=9.5, category="", description="", image_base64=""
    )
    test_db.add(item)
    test_db.commit()

    customer = User(
        username="service-caller",
        password="x",
        first_name="S",
        last_name="C",
        phone_number="5554444",
        role=UserRole.CUSTOMER,
    )

    for caller in (None, customer):
        with pytest.raises(HTTPException) as raised:
            delete_menu_item(test_db, item.id, caller=caller)
        assert raised.value.status_code == 403
    assert test_db.query(MenuItem).filter(MenuItem.id == item.id).first() is not None


# ---------------------------------------------------------------------------
# Confidential files on the server (T214)
# ---------------------------------------------------------------------------

REPO_ROOT = os.path.dirname(APP_DIR)


def _dockerfile() -> str:
    with open(os.path.join(REPO_ROOT, "Dockerfile")) as handle:
        return handle.read()


def _dockerfile_instructions() -> str:
    """The Dockerfile with comment lines removed.

    Asserting against the raw text gives false passes and false failures: a
    comment mentioning sudo reads as a sudoers rule.
    """
    return "\n".join(
        line
        for line in _dockerfile().splitlines()
        if not line.lstrip().startswith("#")
    )


def test_image_installs_no_sudoers_rule():
    """A passwordless sudo rule hands over the whole filesystem (T214)."""
    instructions = _dockerfile_instructions()
    for pattern in ("sudo", "sudoers", "NOPASSWD"):
        assert pattern not in instructions, pattern


def test_runtime_user_cannot_write_to_the_application_tree():
    """The process must not be able to rewrite its own code (T214)."""
    instructions = _dockerfile_instructions()

    assert "USER app" in instructions
    # Owned by root so the runtime user is not the owner, with group app so it
    # can still read. chown root:root would leave the process in "other".
    assert "chown -R root:app /app" in instructions
    # No write bit for anyone, and nothing at all for other users.
    assert "chmod -R u=rX,g=rX,o= /app" in instructions
    assert "chown app" not in instructions
    assert "useradd --create-home --shell /usr/sbin/nologin app" in instructions


def test_image_leaves_no_build_inputs_behind():
    """Build-time files are not runtime files (T214)."""
    assert "rm -rf /wheels /requirements.txt" in _dockerfile_instructions()


def test_build_context_excludes_secrets():
    """Secrets must not reach the image even by accident (T214)."""
    with open(os.path.join(REPO_ROOT, ".dockerignore")) as handle:
        ignored = {line.strip() for line in handle}
    for pattern in (".env", ".env.*", "*.key", "*.pem", "secrets/"):
        assert pattern in ignored, pattern


def _run_with_dotenv(probe: str, **env):
    """Run a probe in app/ with a .env present, and clean it up after.

    The .env deliberately supplies secrets that are absent from the process
    environment. python-dotenv does not override variables that already exist,
    so passing them both ways would let the environment satisfy the assertion
    and hide a .env that was in fact being read.
    """
    env_file = os.path.join(APP_DIR, ".env")
    with open(env_file, "w") as handle:
        handle.write(
            "ENV=development\n"
            "JWT_SECRET_KEY=secret-smuggled-in-from-the-source-tree-x\n"
            "POSTGRES_PASSWORD=smuggled-pg-password-from-the-tree\n"
        )
    try:
        return subprocess.run(
            [sys.executable, "-c", probe],
            cwd=APP_DIR,
            capture_output=True,
            text=True,
            env={**os.environ, "DB_BACKEND": "memory", **env},
        )
    finally:
        os.unlink(env_file)


def test_production_refuses_secrets_from_a_dotenv_in_the_source_tree():
    """Production secrets must not come from a file beside the code (T214).

    With the secret present only in .env, startup has to fail: succeeding
    would mean the file inside the deployed tree was read.
    """
    for var in ("JWT_SECRET_KEY", "POSTGRES_PASSWORD"):
        probe = f"from config import settings; settings.{var}"
        result = _run_with_dotenv(probe, ENV="production")
        assert result.returncode != 0, f"{var} was accepted from .env"
        assert "must be supplied; refusing to start" in result.stderr, result.stderr


def test_a_dotenv_cannot_decide_which_environment_this_is():
    """ENV is read before any file, so a dropped file cannot downgrade it (T214)."""
    result = _run_with_dotenv(
        "from config import ENVIRONMENT; print(ENVIRONMENT.value)",
        ENV="production",
        JWT_SECRET_KEY="a-real-environment-supplied-key-long-01",
        POSTGRES_PASSWORD="real-pg-password-16",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "production"


def test_dotenv_still_works_outside_production():
    """The control is scoped to production, not a blanket removal (T214)."""
    result = _run_with_dotenv(
        "from config import settings; print('smuggled' in settings.JWT_SECRET_KEY)",
        ENV="development",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "True"


def test_secrets_can_be_read_from_a_mount_outside_the_code_tree(tmp_path):
    """The supported production path is a read-only mounted file (T214)."""
    secret = tmp_path / "jwt"
    secret.write_text("mounted-secret-outside-the-source-tree-01")
    secret.chmod(0o400)

    probe = "from config import settings; print(settings.JWT_SECRET_KEY)"
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=APP_DIR,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "ENV": "production",
            "DB_BACKEND": "memory",
            "JWT_SECRET_KEY_FILE": str(secret),
            "POSTGRES_PASSWORD": "real-pg-password-16",
        },
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "mounted-secret-outside-the-source-tree-01"


def test_static_tree_holds_no_configuration_or_secrets():
    """Anything under the static mount is world-readable by design (T214)."""
    static_dir = os.path.join(APP_DIR, "static")
    served = [
        os.path.join(root, name)
        for root, _, files in os.walk(static_dir)
        for name in files
    ]
    assert served, "static directory is unexpectedly empty"
    allowed = {".png", ".jpg", ".jpeg", ".webp", ".svg", ".ico", ".css", ".js"}
    for path in served:
        assert os.path.splitext(path)[1].lower() in allowed, path
        assert os.path.basename(path) != ".env", path


# --------------------------------------------------------------------------
# T2599 - connection string parameter pollution
# --------------------------------------------------------------------------

# A password made entirely of the characters that carry structural meaning in
# a DSN. Interpolated into one, "@" ends the credential section and "/" ends
# the authority, so the host the driver connects to becomes attacker-chosen.
HOSTILE_PASSWORD = "p@ss/w?rd&sslmode=disable#x%y:z"


def _dsn_probe(expr, **env):
    """Evaluate an expression against a freshly imported settings module."""
    result = subprocess.run(
        [sys.executable, "-c", f"from config import settings; print({expr})"],
        cwd=APP_DIR,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "DB_BACKEND": "postgres",
            "JWT_SECRET_KEY": "a-real-environment-supplied-key-long-01",
            "POSTGRES_PASSWORD": HOSTILE_PASSWORD,
            "POSTGRES_SERVER": "db.internal",
            "POSTGRES_PORT": "5432",
            "POSTGRES_DB": "restaurant",
            **env,
        },
    )
    return result


def test_hostile_password_cannot_redirect_the_connection():
    """The DSN's host must come from configuration, not from the password."""
    result = _dsn_probe("settings.DATABASE_URL")
    assert result.returncode == 0, result.stderr
    from sqlalchemy.engine import make_url

    url = make_url(result.stdout.strip())
    assert url.host == "db.internal", url.host
    assert url.port == 5432
    assert url.database == "restaurant"
    # And the password still arrives at the driver intact, so escaping has not
    # been traded for a connection that cannot authenticate.
    assert url.password == HOSTILE_PASSWORD


def test_hostile_password_cannot_inject_connection_options():
    """sslmode is whatever the code set, never what a credential contained."""
    result = _dsn_probe("settings.DATABASE_URL")
    assert result.returncode == 0, result.stderr
    from sqlalchemy.engine import make_url

    url = make_url(result.stdout.strip())
    assert url.query.get("sslmode") == "prefer", url.query
    assert len(url.query) == 1, url.query


def test_production_authenticates_the_database_server():
    """Encryption is not enough: the peer must be identified too (T21).

    libpq's "require" encrypts and then accepts any certificate at all,
    including one an interceptor minted, so it defeats passive capture and not
    a man in the middle. Production therefore refuses every mode up to and
    including require, and the DSN it does build names the authority the
    server's certificate has to chain to.
    """
    result = _dsn_probe(
        "settings.DATABASE_URL",
        ENV="production",
        ALLOWED_HOSTS="x",
        POSTGRES_SSLROOTCERT="/run/secrets/postgres/ca.pem",
    )
    assert result.returncode == 0, result.stderr
    from sqlalchemy.engine import make_url

    query = make_url(result.stdout.strip()).query
    assert query.get("sslmode") == "verify-full", query
    assert query.get("sslrootcert") == "/run/secrets/postgres/ca.pem", query

    for weak in ("disable", "allow", "prefer", "require"):
        refused = _dsn_probe(
            "settings.DATABASE_URL",
            ENV="production",
            ALLOWED_HOSTS="x",
            POSTGRES_SSLROOTCERT="/run/secrets/postgres/ca.pem",
            POSTGRES_SSLMODE=weak,
        )
        assert refused.returncode != 0, weak
        assert "does not authenticate the database server" in refused.stderr, weak


def test_verification_without_a_root_certificate_is_refused():
    """verify-full with nowhere to verify against would be theatre (T21).

    libpq silently falls back to ~/.postgresql/root.crt, which does not exist
    in this image, so the connection would fail at runtime rather than at
    boot -- or worse, succeed against whatever a future base image ships.
    """
    refused = _dsn_probe("settings.DATABASE_URL", POSTGRES_SSLMODE="verify-full")
    assert refused.returncode != 0
    assert "needs POSTGRES_SSLROOTCERT" in refused.stderr, refused.stderr


def test_sslmode_is_checked_against_a_fixed_set():
    """An unrecognised value is refused rather than appended to the DSN."""
    result = _dsn_probe("settings.DATABASE_URL", POSTGRES_SSLMODE="require&foo=bar")
    assert result.returncode != 0
    assert "POSTGRES_SSLMODE must be one of" in result.stderr


def test_the_dsn_is_not_built_by_string_interpolation():
    """One escaped construction site, so there is nothing to keep in step."""
    interpolated = _grep_app_code(r'f"postgres(ql)?(\+[a-z0-9]+)?://')
    assert interpolated == "", interpolated


def test_migrations_do_not_assemble_their_own_dsn():
    """Alembic reuses settings.DATABASE_URL instead of re-interpolating it.

    It also must not write the DSN back with set_main_option: alembic keeps
    that in a ConfigParser, which reads "%" in a password as the start of an
    interpolation and would corrupt or reject the credential.
    """
    with open(os.path.join(APP_DIR, "migrations", "env.py")) as handle:
        source = handle.read()
    # Either DSN property is acceptable here -- both are built by URL.create.
    # Which one migrations must use is T19's concern, asserted separately.
    assert "settings.MIGRATION_DATABASE_URL" in source or (
        "settings.DATABASE_URL" in source
    )

    # Parsed rather than grepped, so the comment explaining why set_main_option
    # is avoided does not read as a use of it.
    tree = ast.parse(source)
    called = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "set_main_option" not in called
    named = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)} | {
        node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
    }
    assert "POSTGRES_PASSWORD" not in named


# --------------------------------------------------------------------------
# T7358 - every route constrains its response
# --------------------------------------------------------------------------

# Routes that legitimately declare no response model, each for a stated
# reason. A new route cannot be added here without saying why.
UNMODELLED_BY_DESIGN = {
    # Swagger and ReDoc, which return HTML rather than a JSON resource.
    ("GET", "/"),
    ("GET", "/docs"),
    ("GET", "/redoc"),
    # 204 No Content: there is no body to constrain.
    ("DELETE", "/menu/{item_id}"),
}


def _api_routes():
    """Every APIRoute in the mounted application.

    Walks through the included routers rather than reading app.routes, which
    under Starlette 1.10 holds wrapper objects, not the routes themselves.
    """
    from fastapi.routing import APIRoute, _IncludedRouter

    import main

    def walk(routes):
        for route in routes:
            if isinstance(route, _IncludedRouter):
                yield from walk(route.original_router.routes)
            elif isinstance(route, APIRoute):
                yield route
            elif getattr(route, "routes", None):
                yield from walk(route.routes)

    found = {}
    for route in walk(main.app.routes):
        for verb in route.methods - {"HEAD", "OPTIONS"}:
            found[(verb, route.path)] = route
    return found


def test_every_route_declares_a_response_model():
    """Unconstrained responses serialise whatever the handler built (T7358).

    Read off the live routes rather than grepped, because FastAPI also accepts
    the return annotation as the response model -- POST /token is constrained
    that way, and a textual search for "response_model" would wrongly flag it.
    """
    unconstrained = sorted(
        f"{verb} {path}"
        for (verb, path), route in _api_routes().items()
        if route.response_model is None and (verb, path) not in UNMODELLED_BY_DESIGN
    )
    assert unconstrained == [], unconstrained


def test_unmodelled_exceptions_are_all_still_real_routes():
    """Keeps the exception list from outliving the routes that justified it."""
    routes = _api_routes()
    assert [r for r in UNMODELLED_BY_DESIGN if r not in routes] == []


def test_debug_endpoint_returns_no_environment_or_paths(chef_client, test_db, monkeypatch):
    """The debug route used to return dict(os.environ) verbatim (T7358)."""
    monkeypatch.setenv("A_SMUGGLED_SECRET", "value-that-must-not-be-returned")
    response = chef_client.get("/debug")
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == {"os_info", "disk_usage_percent", "memory_usage_percent"}
    assert set(body["os_info"]) == {"system", "release"}

    serialised = json.dumps(body)
    assert "value-that-must-not-be-returned" not in serialised
    for leaked in ("JWT_SECRET", "POSTGRES_PASSWORD", "sys_path", "cwd_listing"):
        assert leaked not in serialised, leaked


def test_debug_response_cannot_be_widened_by_the_handler(chef_client, test_db):
    """A field the handler adds is dropped unless the model declares it.

    This is the property that makes the control durable: the next person to
    edit the handler cannot reintroduce the environment dump without also
    editing the model.
    """
    from apis.debug.services import get_debug_info_service as svc

    original = svc.get_debug_info_service
    called = []

    def leaky():
        called.append(True)
        payload = original()
        return {**payload.model_dump(), "env_vars": dict(os.environ)}

    svc.router.routes[0].endpoint = leaky
    svc.router.routes[0].dependant.call = leaky
    try:
        body = chef_client.get("/debug").json()
    finally:
        svc.router.routes[0].endpoint = original
        svc.router.routes[0].dependant.call = original

    # Without this the test would also pass if the patch never took effect,
    # which would prove nothing about the serialiser.
    assert called, "the widened handler was never reached"
    assert "env_vars" not in body, body


# --------------------------------------------------------------------------
# T7367 - WebSocket handshake: Origin validation and pre-accept auth
# --------------------------------------------------------------------------


class FakeWebSocket:
    """The handshake surface authenticate_websocket touches, and nothing more.

    A real connection is not needed to prove the ordering property that
    matters: that accept() is not reached unless the peer was identified.
    """

    def __init__(self, origin=None, token=None, subprotocol=None, path="/ws/orders"):
        headers = {}
        if origin is not None:
            headers["origin"] = origin
        if subprotocol is not None:
            headers["sec-websocket-protocol"] = subprotocol
        self.headers = headers
        self.query_params = {"token": token} if token is not None else {}
        self.url = type("Url", (), {"path": path})()
        self.accepted = False

    async def accept(self):
        self.accepted = True


def handshake(ws, db):
    """Run the handshake to completion.

    Driven with asyncio.run rather than an async test so these cases cannot
    be silently skipped when an asyncio pytest plugin is missing -- a skipped
    security test reads as a passing one in the summary.
    """
    from apis.ws_auth import authenticate_websocket

    return asyncio.run(authenticate_websocket(ws, db))


def _ws_origin(monkeypatch, *origins):
    monkeypatch.setattr(settings, "WS_ALLOWED_ORIGINS", frozenset(origins))


def _valid_token(user):
    from apis.auth.utils import create_access_token

    return create_access_token(data={"sub": user.username, "ver": user.token_version})


def test_websocket_handshake_accepts_an_authenticated_allowed_origin(
    test_db, victim, monkeypatch
):
    """The control test: a legitimate handshake must still succeed.

    Without this, every rejection test below would also pass if the helper
    refused unconditionally.
    """
    _ws_origin(monkeypatch, "https://app.restaurant.com")
    ws = FakeWebSocket(origin="https://app.restaurant.com", token=_valid_token(victim))

    user = handshake(ws, test_db)

    assert user.id == victim.id
    assert ws.accepted


@pytest.mark.parametrize(
    "origin",
    [
        None,
        "https://evil.example",
        # The failure mode a regex allowlist invites: a hostname that merely
        # ends with the permitted one.
        "https://evilrestaurant.com",
        "https://app.restaurant.com.evil.example",
        "http://app.restaurant.com",  # scheme is part of the origin
    ],
)
def test_websocket_handshake_refuses_disallowed_origins(
    test_db, victim, monkeypatch, origin
):
    """CORS middleware does not run on an upgrade, so this must be checked."""
    from fastapi import WebSocketException

    _ws_origin(monkeypatch, "https://app.restaurant.com")
    ws = FakeWebSocket(origin=origin, token=_valid_token(victim))

    with pytest.raises(WebSocketException) as raised:
        handshake(ws, test_db)
    assert raised.value.code == 1008
    assert not ws.accepted


@pytest.mark.parametrize("token", [None, "", "not-a-jwt", "a.b.c"])
def test_websocket_handshake_refuses_bad_tokens_before_accepting(
    test_db, victim, monkeypatch, token
):
    """Authentication must complete before accept(), not after."""
    from fastapi import WebSocketException

    _ws_origin(monkeypatch, "https://app.restaurant.com")
    ws = FakeWebSocket(origin="https://app.restaurant.com", token=token)

    with pytest.raises(WebSocketException) as raised:
        handshake(ws, test_db)
    assert raised.value.code == 1008
    assert not ws.accepted, "the socket was accepted before the peer was identified"


def test_websocket_handshake_refuses_a_forged_token(test_db, victim, monkeypatch):
    """Verification is the HTTP path's, so a wrong-key token is refused."""
    from fastapi import WebSocketException

    _ws_origin(monkeypatch, "https://app.restaurant.com")
    forged = jwt.encode(session_claims(victim), "a-different-key", algorithm=ALGORITHM)
    ws = FakeWebSocket(origin="https://app.restaurant.com", token=forged)

    with pytest.raises(WebSocketException):
        handshake(ws, test_db)
    assert not ws.accepted


def test_websocket_handshake_refuses_a_stale_token(test_db, victim, monkeypatch):
    """A token from before a password reset must not open a socket either."""
    from fastapi import WebSocketException

    _ws_origin(monkeypatch, "https://app.restaurant.com")
    stale = jwt.encode(
        session_claims(victim, ver=victim.token_version - 1),
        settings.JWT_SECRET_KEY,
        algorithm=ALGORITHM,
    )
    ws = FakeWebSocket(origin="https://app.restaurant.com", token=stale)

    with pytest.raises(WebSocketException):
        handshake(ws, test_db)
    assert not ws.accepted


def test_websocket_token_may_be_sent_as_a_subprotocol(test_db, victim, monkeypatch):
    """Offered via Sec-WebSocket-Protocol, which access logs do not record."""
    _ws_origin(monkeypatch, "https://app.restaurant.com")
    ws = FakeWebSocket(
        origin="https://app.restaurant.com",
        subprotocol=f"bearer.{_valid_token(victim)}",
    )

    user = handshake(ws, test_db)

    assert user.id == victim.id
    assert ws.accepted


def test_no_websocket_route_bypasses_the_handshake_checks():
    """Any WebSocket route added later must go through authenticate_websocket.

    This is the durable part of T7367. The application has no WebSocket route
    today, so the helper alone would be dead code that drifts; this test is
    what makes a future route inherit the control instead.
    """
    import inspect

    from fastapi.routing import APIWebSocketRoute, _IncludedRouter

    import main

    def walk(routes):
        for route in routes:
            if isinstance(route, _IncludedRouter):
                yield from walk(route.original_router.routes)
            elif isinstance(route, APIWebSocketRoute):
                yield route
            elif getattr(route, "routes", None):
                yield from walk(route.routes)

    offenders = []
    for route in walk(main.app.routes):
        try:
            source = inspect.getsource(route.endpoint)
        except OSError:  # pragma: no cover - endpoint without retrievable source
            offenders.append(f"{route.path} (source unavailable)")
            continue
        if "authenticate_websocket" not in source:
            offenders.append(route.path)

    assert offenders == [], offenders


def test_websocket_origins_are_exact_values_not_patterns():
    """An allowlist entry must be a whole origin, not something to match on."""
    for origin in settings.WS_ALLOWED_ORIGINS:
        assert origin.startswith(("http://", "https://")), origin
        assert not any(ch in origin for ch in "*?"), origin
        assert origin == origin.rstrip("/"), origin


# --------------------------------------------------------------------------
# T7412 - isolate the risky third-party component (image decoding)
# --------------------------------------------------------------------------

SECRET_ENV_KEYS = (
    "JWT_SECRET_KEY",
    "JWT_SECRET_KEY_FILE",
    "POSTGRES_PASSWORD",
    "POSTGRES_PASSWORD_FILE",
    "ADMIN_RESET_TOKEN",
    "DELIVERY_CLIENT_KEY",
)


def _png_bytes(size=(40, 30)):
    buf = io.BytesIO()
    Image.new("RGB", size, "red").save(buf, format="PNG")
    return buf.getvalue()


def test_image_decoding_happens_in_a_separate_process(monkeypatch):
    """Pillow must not parse untrusted bytes inside the request worker."""
    from apis.menu import utils as menu_utils

    seen = {}
    real_run = subprocess.run

    def spy(args, **kwargs):
        seen["args"] = args
        seen["kwargs"] = kwargs
        return real_run(args, **kwargs)

    monkeypatch.setattr(menu_utils.subprocess, "run", spy)
    menu_utils._validated_image_base64(_png_bytes())

    assert seen["args"][0] == sys.executable
    # Isolated mode, so PYTHONPATH and the user site directory cannot be used
    # to inject code into the process doing the parsing.
    assert "-I" in seen["args"]
    assert seen["args"][-1].endswith("image_decoder.py")
    # A list argv and no shell anywhere.
    assert isinstance(seen["args"], list)
    assert not seen["kwargs"].get("shell", False)
    assert seen["kwargs"]["timeout"] == menu_utils.DECODE_TIMEOUT_SECONDS


def test_the_decoder_is_handed_none_of_this_process_secrets(monkeypatch):
    """The child's environment is built up, not filtered down."""
    from apis.menu import utils as menu_utils

    seen = {}
    real_run = subprocess.run

    def spy(args, **kwargs):
        seen["env"] = kwargs.get("env")
        return real_run(args, **kwargs)

    monkeypatch.setenv("JWT_SECRET_KEY", "a-real-environment-supplied-key-long-01")
    monkeypatch.setenv("POSTGRES_PASSWORD", "real-pg-password-16")
    monkeypatch.setattr(menu_utils.subprocess, "run", spy)
    menu_utils._validated_image_base64(_png_bytes())

    env = seen["env"]
    assert env is not None, "the child inherited this process's environment"
    assert env is not os.environ
    for key in SECRET_ENV_KEYS:
        assert key not in env, key
    for value in env.values():
        assert "real-pg-password-16" not in value
        assert "a-real-environment-supplied-key-long-01" not in value


def test_a_child_started_that_way_genuinely_cannot_see_a_secret():
    """Behavioural check on DECODER_ENV, not just its contents.

    The sentinel is present in this process's environment, so a child that
    inherited it would print the value.
    """
    from apis.menu.utils import DECODER_ENV

    probe = "import os; print(os.environ.get('A_SENTINEL_SECRET', 'ABSENT'))"
    result = subprocess.run(
        [sys.executable, "-I", "-c", probe],
        capture_output=True,
        text=True,
        env=DECODER_ENV,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ABSENT"


def test_the_decoder_applies_resource_ceilings():
    """CPU, memory, file-size and process limits bound the decode."""
    result = subprocess.run(
        [sys.executable, "-I", os.path.join(APP_DIR, "image_decoder.py"),
         "--report-limits"],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)

    assert set(report) == {
        "RLIMIT_FSIZE",
        "RLIMIT_CPU",
        "RLIMIT_NPROC",
        "RLIMIT_AS",
    }
    # These hold everywhere the suite runs. RLIMIT_AS is accepted on Linux,
    # where this ships, but macOS advertises an infinite hard limit and then
    # refuses to set it, so it is reported rather than required.
    for required in ("RLIMIT_FSIZE", "RLIMIT_CPU", "RLIMIT_NPROC"):
        assert report[required] == "applied", report
    assert report["RLIMIT_AS"] in {"applied", "refused:ValueError"}, report


def test_the_sandboxed_process_cannot_write_file_contents(tmp_path):
    """RLIMIT_FSIZE of zero, proved by trying rather than by reading code.

    The limit refuses the write itself, not the creation of the inode, so an
    empty file may still appear; what cannot happen is any byte reaching it.
    The write is flushed explicitly because a buffered failure surfaces during
    interpreter shutdown, where the exception is discarded and the exit status
    stays zero -- which is exactly how this test passed for the wrong reason
    on its first run.
    """
    target = tmp_path / "payload"
    probe = (
        "import os, sys; sys.path.insert(0, %r);\n"
        "import image_decoder; image_decoder.apply_limits()\n"
        "try:\n"
        "    with open(%r, 'w') as handle:\n"
        "        handle.write('x' * 4096)\n"
        "        handle.flush()\n"
        "        os.fsync(handle.fileno())\n"
        "except OSError as exc:\n"
        "    print('REFUSED', exc.errno)\n"
        "else:\n"
        "    print('WROTE')\n" % (APP_DIR, str(target))
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", probe],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("REFUSED"), result.stdout
    assert not target.exists() or target.stat().st_size == 0


def test_a_hanging_decoder_is_killed_and_the_request_refused(monkeypatch, tmp_path):
    """A wall-clock ceiling that does not depend on any rlimit."""
    from apis.menu import utils as menu_utils

    hang = tmp_path / "hang.py"
    hang.write_text("import time\ntime.sleep(30)\n")
    monkeypatch.setattr(menu_utils, "IMAGE_DECODER", hang)
    monkeypatch.setattr(menu_utils, "DECODE_TIMEOUT_SECONDS", 1)

    with pytest.raises(HTTPException) as raised:
        menu_utils._validated_image_base64(_png_bytes())
    assert raised.value.status_code == 400


def test_the_decoder_imports_nothing_from_the_application():
    """Importing config would pull secrets back into the isolated process."""
    with open(os.path.join(APP_DIR, "image_decoder.py")) as handle:
        tree = ast.parse(handle.read())

    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])

    application_modules = {"config", "db", "apis", "audit", "main", "init", "init_app"}
    assert imported & application_modules == set(), imported


def test_request_handling_invokes_no_shell_and_no_df():
    """T7412's first criterion, re-asserted at the level of the whole tree."""
    assert _grep_app_code("shell=True") == ""
    assert _grep_app_code(r'"df |\'df |os\.system|os\.popen') == ""


def test_container_bounds_cpu_memory_and_processes():
    """A failure in the container must not consume the host (T7412)."""
    import yaml

    with open(os.path.join(os.path.dirname(APP_DIR), "docker-compose.yml")) as handle:
        compose = yaml.safe_load(handle)

    web = compose["services"]["web"]
    assert web["mem_limit"], web
    assert float(web["cpus"]) > 0
    assert int(web["pids_limit"]) > 0
    assert web["privileged"] is False
    assert web["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in web["security_opt"]
    assert web["read_only"] is True


# --------------------------------------------------------------------------
# T17 - authorization is decided server-side, never from client assertions
# --------------------------------------------------------------------------


def test_a_role_header_grants_nothing(test_db, customer_client):
    """A customer asserting a role in a header stays a customer (T17).

    Aimed at /delivery/orders, which is protected by the dependency guard
    alone. /admin/stats/disk also re-checks inside the service, so a guard
    that trusted headers would still be refused there and this test would
    pass without exercising the guard at all.
    """
    for header, value in (
        ("X-User-Role", "Employee"),
        ("X-Role", "Employee"),
        ("Role", "Employee"),
        ("X-Is-Admin", "true"),
    ):
        response = customer_client.get("/delivery/orders", headers={header: value})
        assert response.status_code == 403, (header, response.text)


def test_a_role_claim_inside_a_valid_token_is_ignored(test_db, anon_client):
    """The decisive CWE-602 case: a genuinely signed token asserting a role.

    The token is signed with the real key and passes every check, so it
    authenticates. What it must not do is decide authorization: the role comes
    from the database row, not from the claim.
    """
    from apis.auth.utils import get_password_hash

    customer = User(
        username="claims-customer",
        password=get_password_hash("a-long-enough-password"),
        first_name="Claims",
        last_name="Customer",
        phone_number="5551234",
        role=UserRole.CUSTOMER,
    )
    test_db.add(customer)
    test_db.commit()

    token = jwt.encode(
        session_claims(customer, role="Chef", is_admin=True, permissions=["*"]),
        settings.JWT_SECRET_KEY,
        algorithm=ALGORITHM,
    )
    headers = {"Authorization": f"Bearer {token}"}

    # It authenticates: the profile route answers.
    assert anon_client.get("/profile", headers=headers).status_code == 200
    # It does not authorise: the Chef-only route refuses.
    assert anon_client.get("/admin/stats/disk", headers=headers).status_code == 403


def test_a_role_field_in_a_request_body_cannot_change_a_role(
    test_db, customer_client
):
    """Authorization data must not be writable through a profile update."""
    account = test_db.query(User).filter(User.username == "customer").one()
    before = account.role

    response = customer_client.patch(
        "/profile",
        json={"username": account.username, "role": "Chef", "is_admin": True},
    )
    assert response.status_code in (200, 422), response.text

    test_db.refresh(account)
    assert account.role == before
    assert customer_client.get("/admin/stats/disk").status_code == 403


def test_no_authorization_decision_reads_client_supplied_role_data():
    """Role must be read from the database row, never off the request."""
    from_request = _grep_app_code(
        r"(headers|query_params|cookies|path_params)\[.?(role|is_admin|permissions)"
    )
    assert from_request == "", from_request

    # The guard itself must consult the user object, not the request.
    with open(
        os.path.join(APP_DIR, "apis", "auth", "utils", "roles_based_auth_checker.py")
    ) as handle:
        guard = handle.read()
    assert "user.role" in guard
    assert "request" not in guard


def test_the_server_side_guard_is_reusable_and_denies_by_default(test_db):
    """One helper, applied by dependency, refusing when identity is absent."""
    from apis.auth.utils.roles_based_auth_checker import (
        RolesBasedAuthChecker,
        enforce_role,
        require_chef,
        require_staff,
    )

    assert isinstance(require_chef, RolesBasedAuthChecker)
    assert isinstance(require_staff, RolesBasedAuthChecker)

    # No identity at all must be refused, not treated as unprivileged-but-ok.
    with pytest.raises(HTTPException) as raised:
        enforce_role(None, UserRole.CHEF)
    assert raised.value.status_code == 403


# --------------------------------------------------------------------------
# T19 - the application's database account is least-privilege
# --------------------------------------------------------------------------


class FakeResult:
    def __init__(self, value):
        self._value = value

    def scalar(self):
        return self._value


class FakeConnection:
    """Answers the three privilege probes, so the check can be driven.

    A real Postgres is not available in this suite, so the queries are
    stubbed; what is under test is the decision the application makes about
    the answers, which is the part that lives in this repository.
    """

    def __init__(self, user, superuser, may_create):
        self.answers = {
            "SELECT current_user": user,
            "usesuper": superuser,
            "has_schema_privilege": may_create,
        }

    def execute(self, statement):
        sql = str(statement)
        for marker, value in self.answers.items():
            if marker in sql:
                return FakeResult(value)
        raise AssertionError(f"unexpected probe: {sql}")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeBind:
    def __init__(self, connection):
        self._connection = connection

    def connect(self):
        return self._connection


def _privilege_findings(monkeypatch, user, superuser, may_create, env="development"):
    import db.session as session_module

    monkeypatch.setattr(session_module.settings, "DB_BACKEND", "postgres")
    monkeypatch.setattr(session_module.settings, "POSTGRES_USER", "restaurant_app")
    monkeypatch.setattr(
        session_module, "ENVIRONMENT", session_module.ENV(env), raising=False
    )
    bind = FakeBind(FakeConnection(user, superuser, may_create))
    return session_module.assert_runtime_least_privilege(bind=bind)


def test_a_least_privilege_account_is_accepted(monkeypatch):
    """The control case, so the rejections below mean something."""
    assert _privilege_findings(
        monkeypatch, "restaurant_app", superuser=False, may_create=False
    ) == []


@pytest.mark.parametrize(
    "user,superuser,may_create,expected",
    [
        ("restaurant_app", True, False, "is a superuser"),
        ("restaurant_app", False, True, "may create objects"),
        ("postgres", False, False, "expected 'restaurant_app'"),
    ],
)
def test_an_over_privileged_account_is_reported(
    monkeypatch, user, superuser, may_create, expected
):
    """Superuser rights, DDL rights, or the wrong identity entirely."""
    findings = _privilege_findings(monkeypatch, user, superuser, may_create)
    assert any(expected in f for f in findings), findings


def test_production_refuses_to_start_on_an_over_privileged_account(monkeypatch):
    """Outside production this is a warning; in production it is fatal."""
    from db.session import ExcessiveDatabasePrivilege

    with pytest.raises(ExcessiveDatabasePrivilege) as raised:
        _privilege_findings(
            monkeypatch, "restaurant_app", True, True, env="production"
        )
    assert "over-privileged" in str(raised.value)


def test_migrations_use_a_different_account_than_the_application():
    """Runtime and migration credentials must not be the same (T19)."""
    with open(os.path.join(APP_DIR, "migrations", "env.py")) as handle:
        env_source = handle.read()
    assert "settings.MIGRATION_DATABASE_URL" in env_source
    assert "settings.DATABASE_URL" not in env_source

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from config import settings;"
            "from sqlalchemy.engine import make_url;"
            "print(make_url(settings.MIGRATION_DATABASE_URL).username,"
            "make_url(settings.DATABASE_URL).username)",
        ],
        cwd=APP_DIR,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "DB_BACKEND": "postgres",
            "JWT_SECRET_KEY": "a-real-environment-supplied-key-long-01",
            "POSTGRES_USER": "restaurant_app",
            "POSTGRES_PASSWORD": "app-password-16chars",
            "POSTGRES_MIGRATION_USER": "restaurant_migrate",
            "POSTGRES_MIGRATION_PASSWORD": "migrate-password-16ch",
        },
    )
    assert result.returncode == 0, result.stderr
    migration_user, runtime_user = result.stdout.split()
    assert migration_user == "restaurant_migrate"
    assert runtime_user == "restaurant_app"
    assert migration_user != runtime_user


def test_production_refuses_to_migrate_as_the_runtime_account():
    """No silent fallback to the application's account (T19 gotcha)."""
    result = subprocess.run(
        [sys.executable, "-c", "from config import settings; settings.MIGRATION_DATABASE_URL"],
        cwd=APP_DIR,
        capture_output=True,
        text=True,
        env={
            "PATH": os.environ["PATH"],
            "ENV": "production",
            "ALLOWED_HOSTS": "x",
            "DB_BACKEND": "postgres",
            "JWT_SECRET_KEY": "a-real-environment-supplied-key-long-01",
            "POSTGRES_USER": "restaurant_app",
            "POSTGRES_PASSWORD": "app-password-16chars",
            "POSTGRES_DB": "restaurant",
        },
    )
    assert result.returncode != 0
    assert "must not run as the application's runtime account" in result.stderr


def test_the_application_performs_no_ddl_against_a_real_database():
    """create_all is reachable only with the throwaway in-memory backend."""
    with open(os.path.join(APP_DIR, "main.py")) as handle:
        main_source = handle.read()
    assert 'settings.DB_BACKEND == "memory"' in main_source

    ddl = _grep_app_code(r"create_all|drop_all|CREATE TABLE|DROP TABLE|ALTER TABLE")
    offenders = [
        line
        for line in ddl.splitlines()
        if "/migrations/" not in line and "./main.py" not in line
    ]
    assert offenders == [], offenders


def test_compose_gives_each_service_one_database_identity():
    """Superuser, migration and runtime accounts are three distinct roles."""
    import yaml

    with open(os.path.join(os.path.dirname(APP_DIR), "docker-compose.yml")) as handle:
        compose = yaml.safe_load(handle)

    def env_of(service):
        return dict(
            entry.split("=", 1) for entry in compose["services"][service]["environment"]
        )

    web, migrate, database = env_of("web"), env_of("migrate"), env_of("db")

    # The service connects as the app account, never as the superuser.
    assert "POSTGRES_APP_USER" in web["POSTGRES_USER"]
    assert "POSTGRES_APP_PASSWORD" in web["POSTGRES_PASSWORD"]
    # And holds no credential that could change the schema.
    assert "POSTGRES_MIGRATION_USER" not in web
    assert "POSTGRES_MIGRATION_PASSWORD" not in web

    # Migrations hold the DDL-capable account and not the runtime one.
    assert "POSTGRES_MIGRATION_USER" in migrate
    assert "POSTGRES_PASSWORD" not in migrate

    # The superuser exists only on the database service, to provision roles.
    assert "POSTGRES_APP_USER" not in database["POSTGRES_USER"]
    assert "POSTGRES_APP_USER" in database
    assert "POSTGRES_MIGRATION_USER" in database


def test_role_provisioning_runs_and_quotes_its_inputs_safely():
    """The grants are applied by an init script, not left as advice."""
    path = os.path.join(os.path.dirname(APP_DIR), "db-init", "10-least-privilege.sh")
    assert os.access(path, os.X_OK), "init script is not executable"

    with open(path) as handle:
        script = handle.read()

    # psql quotes identifiers and literals itself, so a password containing a
    # quote cannot terminate the statement and inject SQL here.
    assert ':"app_user"' in script and ":'app_password'" in script
    assert "ON_ERROR_STOP=1" in script
    # The runtime role must not be handed schema creation rights.
    assert 'GRANT CREATE ON SCHEMA public TO :"migration_user"' in script
    assert 'GRANT CREATE ON SCHEMA public TO :"app_user"' not in script
    assert "REVOKE CREATE ON SCHEMA public FROM PUBLIC" in script

    # Neither created role may be given elevated attributes. Checked on the
    # CREATE ROLE statements rather than the whole file, which discusses the
    # superuser in its comments.
    created = [line for line in script.splitlines() if "CREATE ROLE" in line]
    assert len(created) == 2, created
    for line in created:
        for attribute in ("SUPERUSER", "CREATEDB", "CREATEROLE", "BYPASSRLS"):
            assert attribute not in line.upper(), line


# ---------------------------------------------------------------------------
# Data in transit: one TLS policy, no cleartext, no compressed secrets (T21)
# ---------------------------------------------------------------------------
#
# The handshake behaviour -- that a TLS 1.1 or non-AEAD peer is actually
# refused -- is proved in test_outbound_authentication.py against a real
# server. What is asserted here is the shape of the policy and the places
# cleartext could reappear: the advertised base URL, compression, proxy
# headers, and the libraries the application is allowed to reach for.


def _policy_context():
    import tls_policy

    return tls_policy.create_context(ca_bundle="")


def test_the_tls_floor_is_stated_not_inherited():
    """Platform defaults change with the base image; the floor must not."""
    import tls_policy

    context = _policy_context()
    assert context.minimum_version is ssl.TLSVersion.TLSv1_2
    assert context.maximum_version is ssl.TLSVersion.TLSv1_3
    assert tls_policy.MINIMUM_VERSION is ssl.TLSVersion.TLSv1_2


def test_every_negotiable_suite_is_aead_with_ephemeral_key_exchange():
    """Walk what the policy actually resolves to, not the string (T21).

    A cipher spec is easy to write and easy to get wrong -- a stray term can
    widen it without any obvious change -- so the assertion is made against
    the suites OpenSSL ends up offering.
    """
    suites = _policy_context().get_ciphers()
    assert suites, "the cipher policy resolved to nothing at all"

    for suite in suites:
        name = suite["name"]
        if suite["protocol"] == "TLSv1.3":
            # Not selectable through set_ciphers, and all three are AEAD with
            # ephemeral key exchange by definition of the protocol.
            continue
        assert suite["kea"] in ("kx-ecdhe", "kx-dhe"), name
        assert "GCM" in name or "CHACHA20" in name, name
        for banned in ("NULL", "EXPORT", "DES", "RC4", "MD5", "ADH", "AECDH"):
            assert banned not in name.upper(), name
        # SHA-1 as a MAC. Matched as a suffix because SHA256 and SHA384 both
        # contain "SHA".
        assert not name.endswith("-SHA"), name


def test_the_policy_disables_tls_compression():
    """TLS-level compression is the CRIME side channel (T21).

    The effective flag is checked, but on its own that assertion is worthless
    here: OpenSSL 1.1 and later set OP_NO_COMPRESSION by default, so it holds
    whether or not this project asks for it, and deleting the line changes
    nothing on this machine. The source is therefore checked too, which is
    what keeps the guarantee on a build whose default differs.
    """
    assert _policy_context().options & ssl.OP_NO_COMPRESSION

    import tls_policy

    with open(tls_policy.__file__) as handle:
        source = handle.read()
    tree = ast.parse(source)
    disabled = any(
        isinstance(node, ast.Attribute) and node.attr == "OP_NO_COMPRESSION"
        for node in ast.walk(tree)
    )
    assert disabled, "tls_policy no longer disables compression explicitly"


def test_the_policy_always_authenticates_the_peer():
    """Encryption to an unauthenticated peer is encryption to the attacker."""
    context = _policy_context()
    assert context.verify_mode is ssl.CERT_REQUIRED
    assert context.check_hostname is True


def test_a_pinned_bundle_is_the_only_authority_loaded(tmp_path):
    """Pinning must replace the system trust store, not sit beside it."""
    import tls_policy

    system = len(tls_policy.create_context(ca_bundle="").get_ca_certs())
    bundle = tmp_path / "ca.pem"
    bundle.write_text(_self_signed_pem())
    pinned = tls_policy.create_context(ca_bundle=str(bundle)).get_ca_certs()
    assert len(pinned) == 1, pinned
    assert system > 1, "the system store should hold more than one authority"


def _self_signed_pem() -> str:
    """A throwaway CA certificate, generated rather than checked in."""
    import datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "probe-ca")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def test_the_policy_session_has_no_cleartext_transport():
    """A scheme check that cannot be forgotten at a call site (T21).

    requests picks a transport by URL prefix, so mounting nothing for http://
    means an attempt to fetch one raises instead of succeeding. This also
    catches a redirect to an http target, which a check on the original URL
    would not.
    """
    import requests
    import tls_policy

    client = tls_policy.session()
    assert "http://" not in client.adapters
    with pytest.raises(requests.exceptions.InvalidSchema):
        client.get("http://delivery.internal/orders/1", timeout=1)


def test_outbound_calls_go_through_the_shared_policy():
    """Both integrations, so neither can drift from the other (T21)."""
    for module in ("apis/orders/utils.py", "apis/menu/utils.py"):
        with open(os.path.join(APP_DIR, module)) as handle:
            source = handle.read()
        assert "tls_policy.session(" in source, module
        # And not a bare requests.get, which would inherit platform defaults.
        tree = ast.parse(source)
        bare = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("get", "post", "put", "patch", "delete")
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "requests"
        ]
        assert bare == [], f"{module} calls requests directly"


def test_production_refuses_to_advertise_a_cleartext_base_url():
    """The OpenAPI servers list tells clients where to send credentials."""
    probe = "from config import settings; print(settings.SERVER_URL)"
    refused = _run_with_dotenv(
        probe, ENV="production", SERVER_URL="http://api.restaurant.com/"
    )
    assert refused.returncode != 0
    assert "SERVER_URL must use https" in refused.stderr

    accepted = _run_with_dotenv(
        probe, ENV="production", SERVER_URL="https://api.restaurant.com/"
    )
    assert accepted.returncode == 0, accepted.stderr
    assert accepted.stdout.strip() == "https://api.restaurant.com/"


def test_no_response_compression_middleware_is_installed():
    """Compressing a secret-bearing response leaks it a byte at a time (T21).

    BREACH recovers a token from the length of a compressed response when the
    response mixes the secret with attacker-influenced text. Token, profile
    and order responses all qualify, so compression is simply not mounted --
    asserted here so adding GZipMiddleware for throughput has to be a
    deliberate decision that fails this test first.
    """
    import main

    names = {type(m.cls).__name__ for m in main.app.user_middleware}
    names |= {getattr(m.cls, "__name__", "") for m in main.app.user_middleware}
    for banned in ("GZipMiddleware", "BrotliMiddleware", "CompressionMiddleware"):
        assert banned not in names, names


def test_a_token_response_is_not_served_compressed(anon_client, victim):
    """The live check behind the middleware assertion above (T21)."""
    response = anon_client.post(
        "/token",
        data={"username": victim.username, "password": "a-long-enough-password"},
        headers={"Accept-Encoding": "gzip, br, deflate"},
    )
    assert response.status_code == 200, response.text
    assert "access_token" in response.json()
    assert "content-encoding" not in {k.lower() for k in response.headers}


def test_forwarded_protocol_headers_are_not_trusted():
    """Otherwise a client can claim its own cleartext request was https (T21).

    HTTPSRedirectMiddleware decides from request.url.scheme, which is where a
    trusted X-Forwarded-Proto lands. uvicorn is therefore started with
    --no-proxy-headers, and no proxy-header middleware is installed, so the
    scheme is the one the socket actually used.
    """
    import main

    with open(os.path.join(REPO_ROOT, "docker-compose.yml")) as handle:
        # Comments stripped: the file explains what to change when a real
        # proxy is introduced, and that prose mentions both flags.
        compose = "\n".join(
            line for line in handle if not line.lstrip().startswith("#")
        )
    assert "--no-proxy-headers" in compose
    assert "--proxy-headers" not in compose.replace("--no-proxy-headers", "")
    assert "--forwarded-allow-ips" not in compose

    names = {getattr(m.cls, "__name__", "") for m in main.app.user_middleware}
    assert "ProxyHeadersMiddleware" not in names, names


def test_production_enforces_tls_on_every_route():
    """Not just the login page: a non-TLS route leaks the session cookie.

    Asserted on init_app's source because the middleware stack is built at
    import time from the environment, and this suite runs outside production.
    """
    with open(os.path.join(APP_DIR, "init_app.py")) as handle:
        source = handle.read()
    tree = ast.parse(source)
    added = [
        node.args[0].id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "add_middleware"
        and node.args
        and isinstance(node.args[0], ast.Name)
    ]
    assert "HTTPSRedirectMiddleware" in added
    # Applied to the whole application, never mounted on a subset of routes.
    assert "Strict-Transport-Security" in source
    assert "includeSubDomains" in source


def test_hsts_is_sent_in_production_only():
    """HSTS on a development host would pin localhost to https (T21)."""
    probe = (
        "from fastapi.testclient import TestClient\n"
        "import main\n"
        "r = TestClient(main.app).get('/healthcheck')\n"
        "print(r.headers.get('strict-transport-security'))"
    )
    # Secrets come from the environment, not the .env the helper writes:
    # production refuses to read those, which is its own control (T214).
    secrets = {
        "JWT_SECRET_KEY": "a-real-environment-supplied-key-long-01",
        "POSTGRES_PASSWORD": "real-pg-password-16",
    }
    production = _run_with_dotenv(
        probe,
        ENV="production",
        SERVER_URL="https://api.restaurant.com/",
        ALLOWED_HOSTS="testserver",
        **secrets,
    )
    assert production.returncode == 0, production.stderr
    # Last line only: the probe also emits an audit record for the request.
    header = production.stdout.strip().splitlines()[-1]
    assert "max-age=63072000" in header, production.stdout
    assert "includeSubDomains" in header, production.stdout

    development = _run_with_dotenv(
        probe, ENV="development", ALLOWED_HOSTS="testserver", **secrets
    )
    assert development.returncode == 0, development.stderr
    assert development.stdout.strip().splitlines()[-1] == "None", development.stdout


def test_no_cleartext_transfer_or_remote_shell_clients_are_used():
    """FTP and Telnet have no encryption at all (T21).

    The project guidance calls for SFTP/FTPS over FTP and SSH over Telnet. The
    application performs no file transfer and opens no remote shell, so the
    control here is that it stays that way: these imports are the ones that
    would introduce a cleartext channel, and smtplib is included because
    SMTP without starttls sends a password in the clear.
    """
    for module in ("ftplib", "telnetlib", "smtplib", "poplib", "imaplib"):
        found = _grep_app_code(rf"^\s*(import|from)\s+{module}\b")
        assert found == "", found


# ---------------------------------------------------------------------------
# Output encoding: the only HTML this service emits (T36)
# ---------------------------------------------------------------------------
#
# This is a JSON API with no template engine, so there is no auto-escaping to
# rely on and nowhere for user content to be interpolated into markup. The
# exceptions are the three documentation pages, which build HTML with f-string
# interpolation -- so those are where the encoding has to be correct, and the
# rest of these tests are about keeping the surface that small.

HOSTILE_TITLE = "</title><script>alert(1)</script>"
HOSTILE_ROOT_PATH = '/x" onload="alert(2)'


def _docs_page(path, title, root_path):
    """Render a documentation page with hostile values interpolated into it."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import main

    previous = settings.TITLE
    settings.TITLE = title
    try:
        app = FastAPI(docs_url=None, redoc_url=None)
        app.root_path = root_path
        main.setup_static_files_and_docs(app)
        return TestClient(app).get(path).text
    finally:
        settings.TITLE = previous


@pytest.mark.parametrize("path", ["/", "/docs", "/redoc"])
def test_documentation_pages_escape_interpolated_values(path):
    """The title and both URLs are escaped for the context they land in (T36).

    FastAPI escapes the JSON it embeds in the page's <script>, but the title
    goes into element content and the URLs into attributes through plain
    f-string interpolation. Nothing here is attacker-controlled today, which
    is precisely why it would go unnoticed: root_path is what gets wired to an
    environment variable the day this service runs behind a proxy at a
    sub-path.
    """
    body = _docs_page(path, HOSTILE_TITLE, HOSTILE_ROOT_PATH)

    # No breakout of element content, and no new attribute on the <link> or
    # <redoc> tags: a raw quote is what ends an attribute and lets the next
    # word become an event handler.
    assert HOSTILE_TITLE not in body
    assert HOSTILE_ROOT_PATH not in body
    assert "<script>alert(1)</script>" not in body
    assert 'onload="alert(2)"' not in body

    # And the values are still present, escaped, rather than dropped -- which
    # would make this test pass without any encoding at all.
    assert "&lt;/title&gt;" in body
    assert "&quot;" in body


def test_the_single_quote_is_escaped_for_the_inline_script_context():
    """The openapi URL is interpolated into a quoted JS string (T36).

    get_swagger_ui_html writes `url: '{openapi_url}'` inside <script>. HTML
    entities are not decoded there, so escaping the quote is what keeps a
    value from closing the string -- and html.escape(quote=True) covers the
    single quote as &#x27;, not just the double.
    """
    body = _docs_page("/docs", settings.TITLE, "/a'+alert(1)+'b")
    assert "'+alert(1)+'" not in body
    assert "&#x27;" in body


def test_production_emits_no_html_at_all():
    """The documentation pages were re-added after being disabled (T36).

    init_app passes docs_url=None and redoc_url=None, but
    setup_static_files_and_docs declared /, /docs and /redoc itself, which put
    them straight back. Only /openapi.json stayed gone, so production served
    three HTML pages that rendered against a 404. They are now mounted outside
    production only, which also means production emits no HTML and so has no
    output-encoding context at all.
    """
    probe = (
        "from fastapi.testclient import TestClient\n"
        "import main\n"
        "c = TestClient(main.app)\n"
        "for p in ('/', '/docs', '/redoc', '/openapi.json'):\n"
        "    r = c.get(p)\n"
        "    print(p, r.status_code, r.headers.get('content-type'))"
    )
    result = _run_with_dotenv(
        probe,
        ENV="production",
        ALLOWED_HOSTS="testserver",
        SERVER_URL="https://api.restaurant.com/",
        JWT_SECRET_KEY="a-real-environment-supplied-key-long-01",
        POSTGRES_PASSWORD="real-pg-password-16",
    )
    assert result.returncode == 0, result.stderr
    reported = [
        line.split() for line in result.stdout.strip().splitlines() if line.startswith("/")
    ]
    assert len(reported) == 4, result.stdout
    for path, status, content_type in reported:
        assert status == "404", (path, status)
        assert "text/html" not in content_type, (path, content_type)


def test_development_still_serves_the_documentation():
    """Positive control: the test above must not pass by breaking the pages."""
    body = _docs_page("/docs", settings.TITLE, "")
    assert "swagger-ui" in body
    assert "/openapi.json" in body


def test_no_api_route_declares_an_html_response(anon_client):
    """A reflected payload needs an HTML context to execute in (T36).

    Swept across the whole mounted surface rather than a hand-written list,
    so a route added later is covered without anyone remembering to come back
    here. The documentation pages are declared with app.get directly and are
    not APIRoutes, so they are deliberately outside this sweep -- they have
    their own tests above.
    """
    from starlette.responses import HTMLResponse

    routes = _api_routes()
    assert len(routes) > 20, f"the route walker found only {len(routes)}"
    for (verb, path), route in routes.items():
        assert route.response_class is not HTMLResponse, (verb, path)
        media_type = getattr(route, "media_type", None)
        assert media_type in (None, "application/json"), (verb, path, media_type)

    # And live, on routes reachable without a credential, with the status
    # asserted so a 404 cannot stand in for a JSON content type.
    for path, expected in (("/healthcheck", 200), ("/menu", 200)):
        response = anon_client.get(path)
        assert response.status_code == expected, (path, response.status_code)
        assert response.headers["content-type"].startswith("application/json")


def test_json_responses_cannot_be_sniffed_into_html(anon_client):
    """nosniff is the control that keeps JSON from being rendered as HTML.

    Without it a browser asked to navigate to a JSON response containing a
    reflected payload can decide the body looks like markup and execute it,
    which turns an unescaped value in a JSON field into stored XSS without any
    HTML context on the server at all.
    """
    for path, expected in (("/healthcheck", 200), ("/menu", 200), ("/nope", 404)):
        response = anon_client.get(path)
        assert response.status_code == expected, (path, response.status_code)
        assert response.headers.get("x-content-type-options") == "nosniff", path


def test_error_messages_do_not_reflect_caller_supplied_markup(customer_client):
    """The one error message built from request data is built from an int.

    create_order reports "Menu item with ID {id} not found", which is the
    Decision Table's row about error pages containing user-controlled data.
    The id is typed int on the request model, so markup is refused by
    validation before the message exists -- that typing is what makes the
    interpolation safe, not the message's wording, so both halves are
    asserted: the markup is rejected, and the message that does get built
    reaches the caller carrying only a number.
    """
    order = {"delivery_address": "1 Test St", "phone_number": "5551234"}

    markup = customer_client.post(
        "/orders",
        json={**order, "items": [{"menu_item_id": "<img src=x onerror=alert(1)>", "quantity": 1}]},
    )
    assert markup.status_code == 422, markup.text
    # Pydantic's default body carries an `input` field holding the rejected
    # value verbatim, which reflected the markup straight back. The handler in
    # init_app drops it, keeping loc/msg/type.
    assert "<img" not in markup.text, markup.text
    assert "onerror" not in markup.text, markup.text
    reported = markup.json()["detail"][0]
    assert set(reported) == {"loc", "msg", "type"}, reported
    assert reported["loc"][-1] == "menu_item_id", reported

    # The branch that does interpolate, reached with a well-formed id that
    # matches no menu item.
    missing = customer_client.post(
        "/orders", json={**order, "items": [{"menu_item_id": 999999, "quantity": 1}]}
    )
    assert missing.status_code == 404, missing.text
    assert missing.json()["detail"] == "Menu item with ID 999999 not found"
    assert missing.headers["content-type"].startswith("application/json")


def test_no_template_engine_or_html_response_is_used_outside_the_docs():
    """Keep the HTML surface to the three pages above (T36).

    A template engine without auto-escaping, or a hand-built HTMLResponse, is
    how user content reaches a markup context in a service that otherwise has
    none. Neither is present; this fails if one is introduced.
    """
    for pattern in (
        r"Jinja2Templates",
        r"TemplateResponse",
        r"HTMLResponse",
        r"\|\s*safe",
    ):
        found = _grep_app_code(pattern)
        assert found == "", found
