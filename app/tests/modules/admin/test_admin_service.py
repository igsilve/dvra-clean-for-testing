import pytest
from authz import BREAK_GLASS_HEADER
from config import settings
from db.models import User, UserRole

RECOVERY_TOKEN = "operator-held-recovery-secret-value"


@pytest.fixture(name="chef_user")
def chef_user_fixture(test_db):
    chef_user = User(
        username="chef",
        password="correct-horse-battery",
        first_name="",
        last_name="",
        phone_number="",
        role=UserRole.CHEF,
    )
    test_db.add(chef_user)
    test_db.commit()
    return chef_user


@pytest.fixture(name="from_trusted_network")
def from_trusted_network_fixture(mocker):
    mock_client = mocker.patch("fastapi.Request.client")
    mock_client.host = "127.0.0.1"
    return mock_client


@pytest.fixture(name="recovery_enabled")
def recovery_enabled_fixture(monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_BREAK_GLASS_TOKEN", RECOVERY_TOKEN)


def test_reset_chef_password_from_untrusted_network_returns_403(
    chef_user, anon_client, recovery_enabled, mocker
):
    mock_client = mocker.patch("fastapi.Request.client")
    mock_client.host = "192.168.0.5"

    response = anon_client.post(
        "/admin/reset-chef-password",
        json={"new_password": "a-sufficiently-long-password"},
        headers={BREAK_GLASS_HEADER: RECOVERY_TOKEN},
    )

    assert response.status_code == 403


def test_reset_chef_password_without_the_recovery_secret_returns_403(
    chef_user, anon_client, from_trusted_network, recovery_enabled
):
    """Coming from the trusted network is not on its own sufficient."""
    response = anon_client.post(
        "/admin/reset-chef-password",
        json={"new_password": "a-sufficiently-long-password"},
    )

    assert response.status_code == 403


def test_reset_chef_password_with_a_wrong_recovery_secret_returns_403(
    chef_user, anon_client, from_trusted_network, recovery_enabled
):
    response = anon_client.post(
        "/admin/reset-chef-password",
        json={"new_password": "a-sufficiently-long-password"},
        headers={BREAK_GLASS_HEADER: "not-the-recovery-secret-value"},
    )

    assert response.status_code == 403


def test_reset_chef_password_is_closed_when_recovery_is_unconfigured(
    chef_user, anon_client, from_trusted_network, monkeypatch
):
    """With no secret configured the path fails closed, not open."""
    monkeypatch.setattr(settings, "ADMIN_BREAK_GLASS_TOKEN", "")

    response = anon_client.post(
        "/admin/reset-chef-password",
        json={"new_password": "a-sufficiently-long-password"},
        headers={BREAK_GLASS_HEADER: ""},
    )

    assert response.status_code == 403
    assert response.json().get("detail") == "Administrative recovery is not enabled"


def test_reset_chef_password_with_both_controls_returns_200(
    chef_user, anon_client, from_trusted_network, recovery_enabled
):
    response = anon_client.post(
        "/admin/reset-chef-password",
        json={"new_password": "a-sufficiently-long-password"},
        headers={BREAK_GLASS_HEADER: RECOVERY_TOKEN},
    )

    assert response.status_code == 200
    # The new password must not be echoed back in the response body.
    assert response.json() == {"detail": "Chef password updated."}


def test_stats_disk_returns_structured_figures_with_200(
    chef_client, from_trusted_network
):
    response = chef_client.get("/admin/stats/disk")

    assert response.status_code == 200
    body = response.json()
    assert body["mount"] == "root"
    assert body["total_bytes"] > 0
    assert body["used_bytes"] + body["free_bytes"] <= body["total_bytes"]


def test_stats_disk_from_untrusted_network_returns_403(chef_client, mocker):
    """A chef is still refused from outside the operator network."""
    mock_client = mocker.patch("fastapi.Request.client")
    mock_client.host = "203.0.113.9"

    response = chef_client.get("/admin/stats/disk")

    assert response.status_code == 403


def test_stats_disk_unauthenticated_returns_401(anon_client, from_trusted_network):
    response = anon_client.get("/admin/stats/disk")

    assert response.status_code == 401


def test_stats_disk_for_non_chef_roles_returns_403(
    employee_client, customer_client, from_trusted_network
):
    assert employee_client.get("/admin/stats/disk").status_code == 403
    assert customer_client.get("/admin/stats/disk").status_code == 403
