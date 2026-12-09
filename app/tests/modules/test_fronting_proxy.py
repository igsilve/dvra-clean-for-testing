"""The fronting proxy's configuration, asserted against the files that define it.

The topology cannot be started here, but what the proxy enforces is decided in
nginx.conf and docker-compose.yml either way.
"""

import pathlib
import re

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
NGINX_CONF = (REPO_ROOT / "proxy" / "nginx.conf").read_text()
COMPOSE = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text())


def test_the_application_is_not_reachable_without_the_proxy():
    """Only the proxy publishes a port; uvicorn is expose-only."""
    assert "ports" not in COMPOSE["services"]["web"]
    assert COMPOSE["services"]["web"]["expose"] == [8091]
    assert COMPOSE["services"]["proxy"]["ports"] == ["80:80", "443:443"]


def test_proxy_terminates_tls():
    assert "listen 443 ssl" in NGINX_CONF
    assert "ssl_certificate /run/secrets/tls_certificate" in re.sub(
        r" +", " ", NGINX_CONF
    )
    assert "ssl_protocols TLSv1.2 TLSv1.3" in re.sub(r" +", " ", NGINX_CONF)


@pytest.mark.parametrize(
    "directive",
    [
        "client_header_buffer_size",
        "large_client_header_buffers",
        "client_max_body_size",
    ],
)
def test_request_line_and_header_ceilings_are_set(directive):
    assert directive in NGINX_CONF


@pytest.mark.parametrize(
    "directive",
    [
        "client_header_timeout",
        "client_body_timeout",
        "send_timeout",
        "keepalive_timeout",
    ],
)
def test_slow_client_timeouts_are_set(directive):
    """Without these a client holds a connection by trickling one byte."""
    assert directive in NGINX_CONF


def test_connection_and_request_limits_are_set():
    assert "limit_conn_zone" in NGINX_CONF
    assert "limit_req_zone" in NGINX_CONF
    assert "limit_conn perip" in NGINX_CONF


def test_requests_are_buffered_before_reaching_the_application():
    assert "proxy_request_buffering on" in NGINX_CONF


def test_forwarded_headers_are_set_not_appended():
    """A client-supplied value must not survive into what the app reads."""
    assert "proxy_set_header X-Forwarded-For   $remote_addr;" in NGINX_CONF
    assert "proxy_set_header X-Forwarded-Proto $scheme;" in NGINX_CONF


def test_only_the_proxy_network_is_trusted_to_assert_the_scheme():
    env = COMPOSE["services"]["web"]["environment"]
    trusted = [line for line in env if line.startswith("TRUSTED_PROXIES=")]

    assert len(trusted) == 1
    subnet = COMPOSE["networks"]["default"]["ipam"]["config"][0]["subnet"]
    assert subnet in trusted[0]


def test_proxy_withholds_its_version_banner():
    assert "server_tokens off" in NGINX_CONF


def test_proxy_runs_without_standing_privilege():
    proxy = COMPOSE["services"]["proxy"]

    assert proxy["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in proxy["security_opt"]
    assert proxy["read_only"] is True


def test_every_image_is_pinned_by_digest():
    """A tag can be repointed at a different image."""
    images = [
        service["image"]
        for service in COMPOSE["services"].values()
        if "image" in service
    ]
    dockerfile = (REPO_ROOT / "Dockerfile").read_text()
    images += re.findall(r"^FROM (\S+)", dockerfile, flags=re.MULTILINE)

    assert images
    for image in images:
        assert "@sha256:" in image, image
