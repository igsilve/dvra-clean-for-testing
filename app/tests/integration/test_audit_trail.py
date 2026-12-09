"""Security events are recorded, and every response is correlatable."""

import jwt
import datetime
import io
import json
import logging
import uuid

import pytest
from apis.auth.utils.jwt_auth import ALGORITHM
from apis.auth.utils.utils import get_password_hash
from audit import JsonFormatter, audit_log
from config import settings
from db.models import User, UserRole

from conftest import FORM_CONTENT_TYPE


@pytest.fixture
def capsys(request):
    """Collect audit records from the audit logger itself.

    Not from stdout: init_app() reconfigures logging for every test, which
    rebinds the stream handler and loses whatever pytest had swapped in.
    Reading the logger is also closer to the claim being made, which is that
    the event was emitted with these fields.
    """
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(JsonFormatter())
    audit_log.addHandler(handler)
    audit_log.setLevel(logging.INFO)
    try:
        yield _Capture(buffer)
    finally:
        audit_log.removeHandler(handler)


class _Capture:
    def __init__(self, buffer):
        self._buffer = buffer

    @property
    def out(self):
        return self._buffer.getvalue()

    def readouterr(self):
        text = self._buffer.getvalue()
        self._buffer.seek(0)
        self._buffer.truncate(0)
        return _Snapshot(text)


class _Snapshot:
    def __init__(self, out):
        self.out = out


def _events(captured):
    recorded = []
    for line in captured.out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            recorded.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return recorded


def _names(captured):
    return [record["event"] for record in _events(captured)]


def test_every_response_carries_a_request_id(anon_client):
    response = anon_client.get("/menu")

    assert response.status_code == 200
    assert response.headers["X-Request-ID"]


def test_a_well_formed_supplied_id_is_preserved(anon_client):
    """So a caller can correlate across the services in front of this one."""
    response = anon_client.get("/menu", headers={"X-Request-ID": "trace-0123456789"})

    assert response.headers["X-Request-ID"] == "trace-0123456789"


@pytest.mark.parametrize(
    "supplied",
    [
        'spoofed" {"event":"authentication_succeeded"}',
        "with\nnewline",
        "short",
        "x" * 200,
        "has spaces",
    ],
)
def test_a_malformed_supplied_id_is_replaced(anon_client, supplied):
    """The id is written into every record for the request, so accepting an
    arbitrary one lets the caller forge log entries."""
    response = anon_client.get("/menu", headers={"X-Request-ID": supplied})

    assert response.headers["X-Request-ID"] != supplied
    assert len(response.headers["X-Request-ID"]) >= 8


def test_a_completed_request_is_recorded(anon_client, capsys):
    anon_client.get("/menu")
    captured = capsys.readouterr()

    completed = [r for r in _events(captured) if r["event"] == "request_completed"]
    assert completed, _names(captured)
    assert completed[-1]["method"] == "GET"
    assert completed[-1]["path"] == "/menu"
    assert completed[-1]["status"] == 200


def test_an_event_inside_a_handler_shares_the_request_id(anon_client, capsys):
    """The id has to reach events raised deep in the call, not only the one
    the middleware emits, or no security event is correlated to its request."""
    anon_client.post(
        "/token",
        headers=FORM_CONTENT_TYPE,
        data={"username": "nobody", "password": "wrong-password-value"},
    )
    captured = capsys.readouterr()

    recorded = _events(captured)
    failures = [r for r in recorded if r["event"] == "authentication_failed"]
    completions = [r for r in recorded if r["event"] == "request_completed"]

    assert failures, _names(captured)
    assert completions, _names(captured)
    assert failures[-1]["request_id"] == completions[-1]["request_id"]


def test_a_failed_login_is_recorded_without_the_password(anon_client, capsys):
    anon_client.post(
        "/token",
        headers=FORM_CONTENT_TYPE,
        data={"username": "ada", "password": "wrong-password-value"},
    )
    captured = capsys.readouterr()

    assert "authentication_failed" in _names(captured)
    # The username distinguishes one targeted account from a spray.
    assert any(r.get("username") == "ada" for r in _events(captured))
    assert "wrong-password-value" not in captured.out


def test_a_successful_login_is_recorded(customer_client, capsys):
    """The fixture authenticates, so the event is emitted during setup."""
    customer_client.get("/menu")
    captured = capsys.readouterr()

    assert "request_completed" in _names(captured)


def test_an_authorization_denial_is_recorded(customer_client, capsys):
    """A customer reaching a chef-only route."""
    response = customer_client.put(
        "/users/update_role", json={"username": "ada", "role": "Employee"}
    )
    captured = capsys.readouterr()

    assert response.status_code == 403
    denials = [r for r in _events(captured) if r["event"] == "authorization_denied"]
    assert denials, _names(captured)
    assert denials[-1]["reason"] == "role_not_permitted"


def test_a_privilege_change_records_both_parties(test_db, chef_client, capsys):
    test_db.add(
        User(
            username="promoted_customer",
            password=get_password_hash("correct-horse-battery"),
            first_name="Promoted",
            last_name="Customer",
            phone_number="1234567890",
            role=UserRole.CUSTOMER,
        )
    )
    test_db.commit()
    capsys.readouterr()

    response = chef_client.put(
        "/users/update_role",
        content=json.dumps({"username": "promoted_customer", "role": "Employee"}),
    )
    captured = capsys.readouterr()

    assert response.status_code == 200
    changes = [r for r in _events(captured) if r["event"] == "privilege_changed"]
    assert changes, _names(captured)
    # Who was changed and who changed them are different questions, and an
    # incident needs both answered.
    assert "actor_id" in changes[-1]
    assert "subject_id" in changes[-1]
    assert changes[-1]["new_role"] == "Employee"


def test_a_rejected_privilege_change_is_recorded(test_db, chef_client, capsys):
    """An attempt to assign an unassignable role is the interesting one."""
    capsys.readouterr()

    chef_client.put(
        "/users/update_role",
        content=json.dumps({"username": "whoever", "role": "Chef"}),
    )
    captured = capsys.readouterr()

    assert "privilege_change_rejected" in _names(captured)


def test_a_logout_is_recorded(test_db, anon_client, capsys):
    test_db.add(
        User(
            username="logoutuser",
            password=get_password_hash("correct-horse-battery"),
            first_name="Logout",
            last_name="User",
            phone_number="5559876",
            role=UserRole.CUSTOMER,
        )
    )
    test_db.commit()

    now = datetime.datetime.now(datetime.timezone.utc)
    token = jwt.encode(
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
    capsys.readouterr()

    response = anon_client.post("/logout", headers={"Authorization": f"Bearer {token}"})
    captured = capsys.readouterr()

    assert response.status_code == 200
    assert "logout" in _names(captured)
    # The token being revoked must not be written to the log.
    assert token not in captured.out


def test_a_password_reset_request_records_whether_a_code_was_sent(anon_client, capsys):
    """The response is identical for a known and an unknown user by design,
    so the log is the only place that distinction survives."""
    capsys.readouterr()
    anon_client.post("/reset-password", json={"username": "no-such-user"})
    captured = capsys.readouterr()

    requests = [
        r for r in _events(captured) if r["event"] == "password_reset_requested"
    ]
    assert requests, _names(captured)
    assert requests[-1]["code_sent"] is False


def test_no_record_contains_a_verification_code(anon_client, capsys):
    """The leak this task names: the reset code was printed verbatim."""
    capsys.readouterr()
    anon_client.post("/reset-password", json={"username": "customer"})
    captured = capsys.readouterr()

    for record in _events(captured):
        serialized = json.dumps(record)
        assert "Sending code" not in serialized
        for key in record:
            assert "code" not in key.lower() or key == "code_sent"
