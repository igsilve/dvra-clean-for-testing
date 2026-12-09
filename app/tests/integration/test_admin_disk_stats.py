import pytest

INJECTION_ATTEMPTS = [
    "&&echo dvra_probe_ok",
    "; echo dvra_probe_ok",
    "| echo dvra_probe_ok",
    "$(echo dvra_probe_ok)",
    "`echo dvra_probe_ok`",
    "/ && echo dvra_probe_ok",
    "../../etc",
    "/etc/shadow",
]


@pytest.fixture(autouse=True)
def _admin_network(mocker):
    """The admin surface answers only to the trusted network."""
    mocker.patch("fastapi.Request.client").host = "127.0.0.1"


def test_disk_stats_reports_an_allowlisted_mount(test_db, chef_client):
    response = chef_client.get("/admin/stats/disk")

    assert response.status_code == 200
    body = response.json()
    assert body["mount"] == "root"
    assert body["total_bytes"] > 0
    # No field carries captured command output any more.
    assert "output" not in body


@pytest.mark.parametrize("attempt", INJECTION_ATTEMPTS)
def test_mount_name_cannot_smuggle_a_command(test_db, chef_client, attempt):
    """There is no shell to inject into, and no path comes from the request."""
    response = chef_client.get("/admin/stats/disk", params={"mount": attempt})

    assert response.status_code == 400
    assert "dvra_probe_ok" not in response.text


def test_no_shell_is_invoked_from_request_handling_code():
    import ast
    import pathlib

    source = (
        pathlib.Path(__file__).resolve().parents[2] / "apis" / "admin" / "utils.py"
    ).read_text()

    # Parsed rather than grepped: the docstring explains why the subprocess is
    # gone and would match a plain text search for it.
    imported = {
        name.name.split(".")[0]
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for name in (node.names if isinstance(node, ast.Import) else [])
    } | {
        node.module.split(".")[0]
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ImportFrom) and node.module
    }

    assert "subprocess" not in imported
    assert "os" not in imported


def test_disk_stats_still_requires_the_chef_role(test_db, customer_client):
    assert customer_client.get("/admin/stats/disk").status_code == 403


def test_only_one_image_decoder_is_in_the_dependency_tree():
    """An untrusted-content decoder nothing calls is surface for free.

    Pillow earns its place by re-encoding fetched images (T7366), which is
    the only way to defeat a polyglot, and its use is confined to a single
    function with a pixel ceiling. A second decoder would not earn the same.
    """
    import pathlib

    manifest = (
        pathlib.Path(__file__).resolve().parents[3] / "pyproject.toml"
    ).read_text().lower()

    assert "pillow" in manifest
    for decoder in ("imageio", "opencv", "wand", "pyvips"):
        assert decoder not in manifest
