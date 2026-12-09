"""T7374 - the resolved dependency set must be exact, hash-verified and audited."""

import pathlib
import re
import subprocess
import tomllib

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
DOCKERFILE = (REPO_ROOT / "Dockerfile").read_text()
WORKFLOW_DIR = REPO_ROOT / ".github" / "workflows"
AUDIT_WORKFLOW = (WORKFLOW_DIR / "dependency-audit.yml").read_text()

EXACT_VERSION = re.compile(r"\d+(\.\d+)*")

SECURITY_CRITICAL = ("pyjwt", "cryptography", "passlib", "bcrypt", "argon2-cffi")


def _runtime_dependencies():
    manifest = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())
    runtime = dict(manifest["tool"]["poetry"]["dependencies"])
    runtime.pop("python", None)
    return runtime


def _version_of(spec):
    return spec["version"] if isinstance(spec, dict) else spec


def test_there_are_runtime_dependencies_to_check():
    """Guards every assertion below from passing on an empty set."""
    assert len(_runtime_dependencies()) >= 10


@pytest.mark.parametrize("name", sorted(_runtime_dependencies()))
def test_each_runtime_dependency_is_pinned_exactly(name):
    """A caret or tilde lets two builds of one commit install different code."""
    version = _version_of(_runtime_dependencies()[name])

    assert EXACT_VERSION.fullmatch(version), f"{name} = {version}"


def test_the_interpreter_is_pinned_to_a_single_minor_series():
    manifest = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())

    assert manifest["tool"]["poetry"]["dependencies"]["python"] == "3.12.*"


@pytest.mark.parametrize("name", SECURITY_CRITICAL)
def test_security_critical_libraries_are_named_for_tracking(name):
    """These carry token verification and password hashing, so an advisory
    against one of them is treated as blocking rather than triaged later."""
    assert name in AUDIT_WORKFLOW


def test_the_image_installs_with_hash_verification():
    """Without --require-hashes the build verifies a name and a version but
    not the bytes, so a substituted artifact installs cleanly."""
    assert "--require-hashes" in DOCKERFILE


def test_the_image_export_keeps_the_hashes():
    """`--without-hashes` would strip exactly what --require-hashes needs."""
    assert "--without-hashes" not in DOCKERFILE
    assert "--only main" in DOCKERFILE


def test_the_image_checks_the_lock_against_the_manifest():
    assert "poetry check --lock" in DOCKERFILE


def test_the_image_does_not_install_development_tooling():
    """Exporting only the main group is what keeps test and lint packages,
    and their advisories, out of the runtime."""
    manifest = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())
    runtime = manifest["tool"]["poetry"]["dependencies"]

    for tool in ("pytest", "pylint", "black", "pip-audit", "requests-mock"):
        assert tool not in runtime


def test_the_audit_runs_on_every_build_and_on_a_schedule():
    """A finding that only surfaces on the next scheduled run ships first;
    one that only surfaces on a push is never re-checked after merge."""
    assert "pull_request:" in AUDIT_WORKFLOW
    assert "schedule:" in AUDIT_WORKFLOW
    assert "cron:" in AUDIT_WORKFLOW


def test_the_audit_fails_the_build_on_a_finding():
    """pip-audit exits non-zero by default; --strict additionally refuses a
    dependency it could not audit at all."""
    assert "pip-audit --strict" in AUDIT_WORKFLOW
    assert "|| true" not in AUDIT_WORKFLOW.split("Audit security-critical")[0]


def test_the_audit_pins_its_own_tooling():
    """An unpinned auditor is another unreviewed dependency in the build."""
    for pinned in ("pip-audit==2.9.0", "poetry==1.6.1", "pip==26.3"):
        assert pinned in AUDIT_WORKFLOW


def test_workflows_do_not_request_write_permissions():
    for workflow in sorted(WORKFLOW_DIR.glob("*.yml")):
        text = workflow.read_text()
        assert "permissions:" in text, workflow.name
        assert "write-all" not in text, workflow.name


# --- T3909: third-party artifacts must be verified, not merely named ---

FROM_LINES = [line for line in DOCKERFILE.splitlines() if line.startswith("FROM ")]


def test_there_are_base_images_to_check():
    assert FROM_LINES


@pytest.mark.parametrize("line", FROM_LINES, ids=lambda l: l.split()[-1])
def test_every_base_image_is_pinned_by_digest(line):
    """A tag can be repointed at a different image, so a digest is the only
    reference that names the bytes the build actually received."""
    assert re.search(r"@sha256:[0-9a-f]{64}", line), line


def test_the_lock_file_is_committed_and_not_ignored():
    """poetry.lock has to be the single source of resolved versions; an
    untracked one resolves differently on every machine."""
    tracked = subprocess.run(
        ["git", "ls-files", "--error-unmatch", "poetry.lock"],
        cwd=REPO_ROOT,
        capture_output=True,
    )

    assert tracked.returncode == 0


def test_the_generated_requirements_file_is_not_a_second_source():
    """Committing the export would give the build two sources of resolved
    versions that can drift, only one of which it honours."""
    assert not (REPO_ROOT / "requirements.txt").exists()
    assert "/requirements.txt" in (REPO_ROOT / ".gitignore").read_text()


def test_the_export_is_non_interactive():
    """A prompt in a build has no one to answer it."""
    assert "--no-interaction" in DOCKERFILE


# --- T3910: version changes must arrive as reviewable proposals ---

DEPENDABOT = REPO_ROOT / ".github" / "dependabot.yml"


def test_dependency_updates_are_proposed_for_review():
    """Exact pins mean nothing updates by itself, so something has to propose
    upgrades or an advisory published tomorrow sits unnoticed."""
    assert DEPENDABOT.exists()


@pytest.mark.parametrize("ecosystem", ["pip", "github-actions", "docker"])
def test_every_pinned_ecosystem_is_covered(ecosystem):
    """Each of the three things this project pins - python packages, action
    SHAs and base image digests - is immutable by design and therefore stuck
    until something proposes a change to it."""
    document = yaml.safe_load(DEPENDABOT.read_text())
    covered = {entry["package-ecosystem"] for entry in document["updates"]}

    assert covered, "dependabot declares no ecosystems"
    assert ecosystem in covered


def test_two_builds_of_one_commit_resolve_identically():
    """The manifest pins exact versions and the lock file records a hash for
    every artifact, so resolution has no freedom left; this asserts the two
    agree, which `poetry check --lock` is what enforces in the build."""
    checked = subprocess.run(
        ["poetry", "check", "--lock"], cwd=REPO_ROOT, capture_output=True, text=True
    )

    assert checked.returncode == 0, checked.stdout + checked.stderr
