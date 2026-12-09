"""The application must not be able to read back or rewrite its own records."""

import ast
import logging
import pathlib

import pytest
import yaml
from audit import JsonFormatter, configure_logging

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
APP_DIR = REPO_ROOT / "app"

with (REPO_ROOT / "docker-compose.yml").open() as handle:
    COMPOSE = yaml.safe_load(handle)

SERVICES = sorted(COMPOSE["services"])


def test_logging_is_configured_to_a_stream_not_a_file():
    """A file the process can open, it can also truncate; stdout leaves the
    record with the runtime the moment it is written."""
    configure_logging()

    handlers = logging.getLogger().handlers
    assert len(handlers) == 1
    assert isinstance(handlers[0], logging.StreamHandler)
    assert not isinstance(handlers[0], logging.FileHandler)
    assert isinstance(handlers[0].formatter, JsonFormatter)


def test_no_module_installs_a_file_handler():
    offenders = []
    forbidden = {
        "FileHandler",
        "RotatingFileHandler",
        "TimedRotatingFileHandler",
        "WatchedFileHandler",
        "SysLogHandler",
    }
    for path in APP_DIR.rglob("*.py"):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call):
                name = ast.unparse(node.func).rsplit(".", 1)[-1]
                if name in forbidden:
                    offenders.append(f"{path.name}:{node.lineno}")

    assert offenders == [], f"{offenders} write records the process can rewrite"


def test_the_handler_scan_examined_the_application():
    scanned = [
        path
        for path in APP_DIR.rglob("*.py")
        if "__pycache__" not in path.parts and "tests" not in path.parts
    ]

    assert len(scanned) > 20
    assert any(path.name == "audit.py" for path in scanned)


def test_the_handler_scan_catches_a_planted_offender(tmp_path):
    planted = tmp_path / "planted.py"
    planted.write_text(
        "import logging\n"
        "logging.getLogger().addHandler(logging.FileHandler('/tmp/app.log'))\n"
    )

    found = []
    for node in ast.walk(ast.parse(planted.read_text())):
        if isinstance(node, ast.Call):
            if ast.unparse(node.func).rsplit(".", 1)[-1] == "FileHandler":
                found.append(node.lineno)

    assert found, "the scan would not have caught a planted FileHandler"


@pytest.mark.parametrize("service", SERVICES)
def test_every_service_bounds_its_log(service):
    """An unbounded log is a way to fill the host's disk, which takes the
    database down with it."""
    logging_config = COMPOSE["services"][service].get("logging")

    assert logging_config is not None, f"{service} has no logging configuration"
    assert logging_config["driver"] == "json-file"
    assert logging_config["options"]["max-size"]
    assert int(logging_config["options"]["max-file"]) >= 2


@pytest.mark.parametrize("service", ["proxy", "web", "migrate"])
def test_the_application_filesystem_is_read_only(service):
    """This is what makes "cannot rewrite its own records" true rather than
    merely intended: there is nowhere for the process to write one."""
    assert COMPOSE["services"][service]["read_only"] is True


@pytest.mark.parametrize("service", SERVICES)
def test_no_service_mounts_a_host_log_directory(service):
    """A bind mount would hand the container a writable copy of the logs and
    undo the read-only root."""
    for volume in COMPOSE["services"][service].get("volumes", []) or []:
        target = volume if isinstance(volume, str) else volume.get("target", "")
        assert "log" not in str(target).lower()


def test_no_secret_reaches_a_record_through_the_configured_handler(capsys):
    """End to end through the real handler, not the formatter in isolation."""
    from audit import audit_event

    configure_logging()
    audit_event(
        "probe",
        password="p4ssword-value",
        reset_password_code="123456",
        access_token="tok-value",
        phone_number="+15551234567",
    )

    captured = capsys.readouterr().out
    for secret in ("p4ssword-value", "123456", "tok-value", "+15551234567"):
        assert secret not in captured
