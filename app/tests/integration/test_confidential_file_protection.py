"""The image's filesystem posture, asserted against the Dockerfile.

These read the build definition rather than a running container: the image
cannot be built here, and the properties being checked are decided in the
Dockerfile either way.
"""

import pathlib

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
DOCKERFILE = (REPO_ROOT / "Dockerfile").read_text()

# Comments explain why a thing is absent and would otherwise match a search
# for the thing itself.
DOCKERFILE_INSTRUCTIONS = "\n".join(
    line
    for line in DOCKERFILE.splitlines()
    if line.strip() and not line.lstrip().startswith("#")
)


def test_no_sudoers_rule_is_installed():
    assert "sudoers" not in DOCKERFILE_INSTRUCTIONS
    assert "NOPASSWD" not in DOCKERFILE_INSTRUCTIONS
    assert "sudo" not in DOCKERFILE_INSTRUCTIONS


def test_runtime_user_cannot_write_the_application_directory():
    assert "chown -R root:root /app" in DOCKERFILE
    assert "chmod -R a-w,o-rwx /app" in DOCKERFILE
    assert "USER app" in DOCKERFILE


def test_no_dotenv_is_loaded():
    """A .env would sit in the code tree, which is where secrets must not be."""
    config = (REPO_ROOT / "app" / "config.py").read_text()
    statements = "\n".join(
        line
        for line in config.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )

    assert "load_dotenv" not in statements
    assert "dotenv" not in statements
    assert ".env" not in statements


def test_secrets_come_from_read_only_mounts_outside_the_source_tree():
    compose = (REPO_ROOT / "docker-compose.yml").read_text()

    assert "_FILE=/run/secrets/" in compose
    assert "external: true" in compose


@pytest.mark.parametrize("suffix", [".env", ".pem", ".key", ".ini", ".cfg"])
def test_static_tree_holds_no_configuration_or_secrets(suffix):
    from static_assets import static_directory

    assert [p.name for p in static_directory().rglob(f"*{suffix}")] == []


def test_dotenv_files_are_not_committable():
    ignored = (REPO_ROOT / ".gitignore").read_text()

    assert ".env" in ignored
    assert "*.key" in ignored
