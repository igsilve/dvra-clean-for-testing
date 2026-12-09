import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from static_assets import AllowlistedStaticFiles


@pytest.fixture(name="static_client")
def static_client_fixture():
    app = FastAPI()
    app.mount("/static", AllowlistedStaticFiles(directory="static"), name="static")
    return TestClient(app)


def test_allowlisted_asset_is_served(static_client):
    response = static_client.get("/static/img/favicon-32x32.png")

    assert response.status_code == 200
    assert response.content


@pytest.mark.parametrize(
    "path",
    [
        # Present in the directory but not on the allowlist: being in the
        # served tree must not be enough.
        "/static/img/mad-chef-circle-text.png",
        # Traversal attempts out of the fixed base directory.
        "/static/../config.py",
        "/static/img/../../config.py",
        "/static/img/%2e%2e/%2e%2e/config.py",
    ],
)
def test_everything_else_is_refused(static_client, path):
    response = static_client.get(path)

    assert response.status_code == 404


def test_static_directory_is_absolute():
    """A relative path would let the working directory choose the tree."""
    from static_assets import STATIC_DIR, static_directory

    assert STATIC_DIR.is_absolute()
    assert static_directory() == STATIC_DIR


def test_static_tree_holds_no_source_or_configuration():
    from static_assets import static_directory

    offending = [
        path.name
        for path in static_directory().rglob("*")
        if path.is_file() and path.suffix in {".py", ".env", ".ini", ".cfg", ".yml"}
    ]

    assert offending == []


def test_static_tree_contains_no_symlinks():
    from static_assets import static_directory

    assert [p.name for p in static_directory().rglob("*") if p.is_symlink()] == []


def test_missing_static_directory_fails_loudly(monkeypatch, tmp_path):
    import pytest as _pytest

    import static_assets

    monkeypatch.setattr(static_assets, "STATIC_DIR", tmp_path / "absent")

    with _pytest.raises(RuntimeError, match="static directory missing"):
        static_assets.static_directory()
