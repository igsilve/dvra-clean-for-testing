import pytest
from config import settings

UNEXPECTED_HOSTS = [
    "attacker.test",
    "api.restaurant.com.attacker.test",
    "evil",
]


@pytest.mark.parametrize("host", UNEXPECTED_HOSTS)
def test_unexpected_host_is_rejected(anon_client, host):
    """A Host we do not serve must not reach a handler that echoes it back."""
    response = anon_client.get("/healthcheck", headers={"Host": host})

    assert response.status_code == 400


def test_expected_host_is_served(anon_client):
    response = anon_client.get(
        "/healthcheck", headers={"Host": "api.restaurant.com"}
    )

    assert response.status_code == 200


def test_allowed_hosts_are_configuration_driven():
    """Not hard-coded per environment."""
    assert "api.restaurant.com" in settings.ALLOWED_HOSTS
    assert "*" not in settings.ALLOWED_HOSTS


def test_production_responses_carry_hsts(anon_client):
    response = anon_client.get("/healthcheck")

    header = response.headers["strict-transport-security"]
    assert "max-age=" in header
    assert "includeSubDomains" in header


def test_no_response_advertises_the_server_or_framework(anon_client):
    """A version banner tells an attacker which exploits to try first."""
    response = anon_client.get("/healthcheck")

    assert "server" not in {key.lower() for key in response.headers}
    assert "x-powered-by" not in {key.lower() for key in response.headers}
