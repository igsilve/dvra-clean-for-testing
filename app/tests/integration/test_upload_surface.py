"""There is no file upload surface, and adding one must be deliberate.

Nothing in this application accepts a file or writes a request-derived file
to disk. The only multipart body is the OAuth2 token form. These assertions
exist so that a future upload endpoint cannot appear without the extension,
size, content and storage controls this countermeasure requires, since the
easiest version of an upload handler is the unsafe one.
"""

import ast
import importlib.metadata
import pathlib

import pytest

APP_DIR = pathlib.Path(__file__).resolve().parents[2]

# Names that introduce a file or form body.
UPLOAD_MARKERS = {"UploadFile", "File", "Form"}

# The only module permitted a form body: the OAuth2 password grant, whose
# shape is fixed by the spec rather than by a caller.
FORM_MODULES = {"get_token_service.py"}


def _application_sources():
    for path in sorted(APP_DIR.rglob("*.py")):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        yield path


SOURCES = list(_application_sources())


def test_sources_were_discovered():
    assert len(SOURCES) > 30


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_no_route_accepts_a_file_or_form_body(path):
    if path.name in FORM_MODULES:
        return

    tree = ast.parse(path.read_text())

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in UPLOAD_MARKERS:
            pytest.fail(f"{path.name} introduces an upload surface: {node.id}")
        if isinstance(node, ast.Attribute) and node.attr in UPLOAD_MARKERS:
            pytest.fail(f"{path.name} introduces an upload surface: {node.attr}")


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_nothing_reads_a_multipart_body_directly(path):
    """request.form() parses multipart outside the token route's model."""
    if path.name in FORM_MODULES:
        return

    tree = ast.parse(path.read_text())

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            rendered = ast.unparse(node.func)
            assert not rendered.endswith(".form"), f"{path.name} reads a form body"


def test_the_multipart_parser_is_not_a_known_vulnerable_version():
    """0.0.9 allows CPU exhaustion from a malformed boundary
    (GHSA-59g5-xgcq-4qw3), and /token parses multipart unauthenticated."""
    installed = importlib.metadata.version("python-multipart")
    major, minor, patch = (int(part) for part in installed.split(".")[:3])

    assert (major, minor, patch) >= (0, 0, 18), installed


def test_the_declared_constraint_permits_the_fixed_version():
    """A caret constraint on a 0.0.x version pins the patch digit, so the
    lock file being right is not enough."""
    manifest = (APP_DIR.parent / "pyproject.toml").read_text()

    for line in manifest.splitlines():
        if line.startswith("python-multipart"):
            assert "0.0.9" not in line
            break
    else:
        pytest.fail("python-multipart is not declared")


def test_persisted_external_bytes_are_not_stored_on_disk():
    """The one flow that persists fetched bytes writes to a database column,
    so there is no upload directory to protect."""
    models = (APP_DIR / "db" / "models.py").read_text()

    assert "image_base64 = Column(Text)" in models
    assert "image_path" not in models
    assert "file_path" not in models
