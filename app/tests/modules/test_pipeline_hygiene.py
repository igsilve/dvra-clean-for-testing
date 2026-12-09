"""T3905 - the pipeline definitions themselves must be immutable and least-privilege."""

import pathlib
import re

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
WORKFLOW_DIR = REPO_ROOT / ".github" / "workflows"
WORKFLOWS = sorted(WORKFLOW_DIR.glob("*.yml"))

# owner/repo@ref, where ref is what will actually be fetched.
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*([^\s#]+)", re.MULTILINE)
COMMIT_SHA = re.compile(r"^[0-9a-f]{40}$")


def _third_party_refs(text):
    refs = []
    for spec in USES.findall(text):
        if spec.startswith("./") or spec.startswith("docker://"):
            continue
        _, _, ref = spec.partition("@")
        refs.append((spec, ref))
    return refs


def test_there_are_workflows_to_check():
    """Without this the parametrised cases below silently collapse to none."""
    assert WORKFLOWS, "no workflow definitions found"


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_every_third_party_action_is_pinned_to_a_commit(workflow):
    """A tag is mutable. Whoever controls the action repository can repoint it
    at new code, which then runs with this workflow's token."""
    refs = _third_party_refs(workflow.read_text())

    assert refs, f"{workflow.name} uses no actions, so this proves nothing"
    for spec, ref in refs:
        assert COMMIT_SHA.fullmatch(ref), f"{spec} is not pinned to a commit"


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_every_workflow_declares_least_privilege_permissions(workflow):
    """An undeclared permissions block inherits the repository default, which
    can be read-write for every scope."""
    text = workflow.read_text()

    assert "permissions:" in text
    assert "write-all" not in text
    assert not re.search(r"permissions:\s*write-all", text)


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_no_workflow_grants_an_unjustified_write_scope(workflow):
    """Signing needs an OIDC identity and publishing needs the registry, and
    neither can be done with a read-only token. Every other scope, in every
    workflow, stays read: a scope granted here is available to any later step."""
    granted = re.findall(
        r"^\s+(\w[\w-]*):\s*(write|read)\s*$", workflow.read_text(), re.MULTILINE
    )
    allowed = {"release.yml": {"id-token", "packages"}}.get(workflow.name, set())

    assert granted, f"{workflow.name} declares no explicit scope"
    writes = {name for name, level in granted if level == "write"}
    assert writes <= allowed, f"{workflow.name} writes {sorted(writes - allowed)}"
    assert "contents: write" not in workflow.read_text()


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_no_workflow_runs_untrusted_code_with_repository_secrets(workflow):
    """pull_request_target runs the base branch's workflow with full secrets
    while checking out the fork's code; the two together are what make it
    dangerous."""
    assert "pull_request_target" not in workflow.read_text()


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_no_workflow_uses_an_unmanaged_runner(workflow):
    """A self-hosted runner persists between jobs, so one build can leave
    state - or a payload - for the next."""
    runners = re.findall(r"runs-on:\s*(.+)", workflow.read_text())

    assert runners, f"{workflow.name} declares no runner"
    for runner in runners:
        assert "self-hosted" not in runner


def test_the_build_infrastructure_is_scanned():
    """The image the pipeline produces is scanned in the pipeline that
    produces it, so a finding blocks that build rather than a later one."""
    scan = (WORKFLOW_DIR / "container-scan.yml").read_text()

    assert "trivy-action" in scan
    assert 'exit-code: "1"' in scan


def test_each_workflow_has_a_single_responsibility():
    """One job per concern, so a secret or permission added for one purpose is
    not also in scope for everything else the pipeline does."""
    names = {w.stem for w in WORKFLOWS}

    assert {"container-scan", "dependency-audit"} <= names
    for workflow in WORKFLOWS:
        jobs = yaml.safe_load(workflow.read_text())["jobs"]
        assert len(jobs) == 1, f"{workflow.name} defines {sorted(jobs)}"


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_every_job_is_time_bounded(workflow):
    """T3906 - an unbounded job holds a worker, and whatever that worker was
    given, until the platform's own maximum."""
    jobs = yaml.safe_load(workflow.read_text())["jobs"]

    assert jobs, f"{workflow.name} defines no jobs"
    for name, job in jobs.items():
        assert job.get("timeout-minutes"), f"{workflow.name}:{name}"
        assert job["timeout-minutes"] <= 30


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_the_checkout_leaves_no_token_on_the_worker(workflow):
    """T3906 - checkout writes the job token into .git/config by default,
    where every later step, and anything they invoke, can read it back. These
    pipelines only read, so there is nothing for it to authenticate."""
    document = yaml.safe_load(workflow.read_text())
    steps = [s for job in document["jobs"].values() for s in job["steps"]]
    checkouts = [s for s in steps if "actions/checkout" in s.get("uses", "")]

    assert checkouts, f"{workflow.name} never checks out, so this proves nothing"
    for step in checkouts:
        assert step.get("with", {}).get("persist-credentials") is False


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_no_job_receives_the_whole_secret_store(workflow):
    """T3906 - a worker should hold only the credentials its single duty
    needs; `secrets: inherit` hands a job every secret the repository has."""
    assert "secrets: inherit" not in workflow.read_text()


def test_the_build_process_is_defined_as_reviewed_code():
    """T3907 - the build has to exist as a file in this repository, or there
    is nothing for review to see and nothing that runs the same way twice."""
    assert (WORKFLOW_DIR / "ci.yml").exists()


def test_the_pipeline_runs_the_whole_test_suite():
    """T3907 - a selectively run suite stops covering what it excludes, and
    the security regression tests are the part most easily excluded."""
    document = yaml.safe_load((WORKFLOW_DIR / "ci.yml").read_text())
    steps = [s for job in document["jobs"].values() for s in job["steps"]]
    commands = [s["run"] for s in steps if "run" in s]

    assert any("pytest tests -q" in command for command in commands)
    for command in commands:
        assert " -k " not in command
    assert all("continue-on-error" not in step for step in steps)
    assert all(
        job.get("continue-on-error") is None for job in document["jobs"].values()
    )


@pytest.mark.parametrize(
    "stage,workflow,marker",
    [
        ("test", "ci.yml", "poetry run pytest"),
        ("dependency audit", "dependency-audit.yml", "pip-audit --strict"),
        ("image scan", "container-scan.yml", "trivy-action"),
    ],
)
def test_each_required_stage_exists_and_blocks_the_build(stage, workflow, marker):
    """T3907 - test, dependency audit and image scan each have to be able to
    fail the build. They are separate workflows rather than one job so a
    permission or secret added for one stage is not in scope for the others."""
    text = (WORKFLOW_DIR / workflow).read_text()

    assert marker in text, stage
    assert "continue-on-error: true" not in text


def test_concurrent_runs_of_a_branch_are_superseded():
    """T3907 - an earlier run of the same ref is testing code that has been
    replaced, and still occupies a worker while doing it."""
    ci = yaml.safe_load((WORKFLOW_DIR / "ci.yml").read_text())

    assert ci["concurrency"]["cancel-in-progress"] is True


def test_the_pipeline_installs_only_the_locked_set():
    """T3907 - without --sync the job tests the lock file plus whatever the
    runner image already had installed."""
    assert "poetry install --sync" in (WORKFLOW_DIR / "ci.yml").read_text()
