"""T3908 - released images must be signed, described and verified by digest."""

import pathlib
import subprocess

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
RELEASE = REPO_ROOT / ".github" / "workflows" / "release.yml"
VERIFIER = REPO_ROOT / "scripts" / "verify-image.sh"

FAKE_DIGEST = "sha256:" + "0" * 64


def _steps():
    document = yaml.safe_load(RELEASE.read_text())
    return [s for job in document["jobs"].values() for s in job["steps"]]


def _commands():
    return "\n".join(step["run"] for step in _steps() if "run" in step)


def test_the_release_pipeline_exists():
    """Guards everything below from passing against a missing file."""
    assert RELEASE.exists()
    assert _steps()


def test_the_image_is_signed():
    assert "cosign sign --yes" in _commands()


def test_a_bill_of_materials_is_produced_and_signed():
    """An unsigned bill of materials can be replaced with one that omits the
    component a consumer is looking for."""
    uses = [step.get("uses", "") for step in _steps()]

    assert any("sbom-action" in action for action in uses)
    assert "cosign attest --yes" in _commands()
    assert "--type spdxjson" in _commands()


def test_build_provenance_is_recorded():
    """Provenance answers where the image came from; the SBOM answers what is
    in it. Signing without either leaves both unanswerable."""
    commands = _commands()

    assert "--provenance=true" in commands
    assert "--sbom=true" in commands


def test_everything_after_the_build_refers_to_the_digest():
    """A tag can be repointed between signing and deploying, so signing a tag
    establishes nothing about what eventually runs."""
    consumers = [
        step
        for step in _steps()
        # The build step is where the digest comes from, so it is the one step
        # that cannot already refer to it.
        if step.get("id") != "build"
        and (
            "cosign" in step.get("run", "")
            or "sbom" in str(step.get("uses", "")).lower()
            or "verify-image" in step.get("run", "")
        )
    ]

    assert consumers, "no step consumes the digest, so this proves nothing"
    for step in consumers:
        body = step.get("run", "") + str(step.get("with", ""))
        assert "outputs.digest" in body, step.get("name")


def test_the_release_verifies_its_own_signature():
    """So a broken signing step fails the release rather than publishing an
    image that deployment will later refuse."""
    assert "verify-image.sh" in _commands()


def test_the_verifier_is_executable():
    assert VERIFIER.exists()
    assert VERIFIER.stat().st_mode & 0o111


def test_the_verifier_pins_the_signer_identity_and_issuer():
    """Verifying a signature without pinning the identity only establishes
    that somebody signed it."""
    text = VERIFIER.read_text()

    assert "--certificate-identity-regexp" in text
    assert "--certificate-oidc-issuer" in text
    assert "token.actions.githubusercontent.com" in text


def test_the_verifier_also_requires_a_signed_bill_of_materials():
    assert "verify-attestation" in VERIFIER.read_text()


def _run(*args):
    return subprocess.run(
        ["bash", str(VERIFIER), *args],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env={"PATH": "/usr/bin:/bin"},
    )


def test_the_verifier_is_syntactically_valid():
    assert subprocess.run(["bash", "-n", str(VERIFIER)]).returncode == 0


def test_the_verifier_refuses_a_tag():
    """The one argument that must never be accepted."""
    result = _run("ghcr.io/example/app", "latest")

    assert result.returncode == 1
    assert "not a sha256 digest" in result.stderr


@pytest.mark.parametrize("args", [(), ("only-one",), ("a", "b", "c")])
def test_the_verifier_refuses_a_malformed_call(args):
    assert _run(*args).returncode == 2


def test_the_verifier_refuses_when_it_cannot_check():
    """ "Could not check" and "checked and fine" must not share an exit status;
    the fixed PATH in the script means cosign is genuinely unresolvable here."""
    result = _run("ghcr.io/example/app", FAKE_DIGEST)

    assert result.returncode == 1
    assert "cosign is not available" in result.stderr


# --- T3912: who may upload and certify ---


def test_publishing_is_the_only_job_that_may_upload():
    """No other workflow is given registry write, so there is exactly one
    path by which an artifact can reach the registry."""
    workflows = sorted((REPO_ROOT / ".github" / "workflows").glob("*.yml"))
    uploaders = [w.name for w in workflows if "packages: write" in w.read_text()]

    assert uploaders == ["release.yml"]


def test_publishing_requires_an_approved_environment():
    """So upload and certification authority rests with the group who may
    approve the environment, not with anyone able to push a tag."""
    document = yaml.safe_load(RELEASE.read_text())

    assert document["jobs"]["publish"]["environment"] == "release"


def test_publishing_is_restricted_to_tags():
    """A branch push must not be able to publish; a release has to be an
    explicit act."""
    document = yaml.safe_load(RELEASE.read_text())
    triggers = document[True]

    assert set(triggers) == {"push"}
    assert triggers["push"] == {"tags": ["v*"]}


def test_no_registry_credential_is_stored_in_the_repository():
    """Upload uses the job's short-lived token. A committed or referenced
    personal access token would be a second, longer-lived upload path whose
    holder is whoever can read the file."""
    text = RELEASE.read_text()

    assert "secrets.GITHUB_TOKEN" in text
    for leaked in ("PAT", "REGISTRY_PASSWORD", "PYPI_TOKEN", "DOCKERHUB_TOKEN"):
        assert leaked not in text


def test_the_signing_identity_is_bound_to_the_release_workflow():
    """Certification authority is per artifact only if the verifier insists
    the signature came from this workflow, on a tag."""
    text = VERIFIER.read_text()

    assert "release" in text and "workflows" in text
    assert "refs/tags/v" in text


# --- T3913: existing versions, not only newly published ones ---

REGISTRY_VERIFY = REPO_ROOT / ".github" / "workflows" / "registry-verify.yml"


def test_published_versions_are_re_verified_on_a_schedule():
    """A signature can stop verifying after publication - a revoked
    certificate, a removed attestation, a tag repointed at an unsigned image -
    and verification that only runs at publish time would never see it."""
    document = yaml.safe_load(REGISTRY_VERIFY.read_text())

    assert "schedule" in document[True]
    assert document[True]["schedule"][0]["cron"]


def test_the_re_verification_uses_the_same_gate():
    """One definition of "verified", so the scheduled check cannot drift into
    accepting something the deploy gate would refuse."""
    assert "verify-image.sh" in REGISTRY_VERIFY.read_text()


def test_the_re_verification_cannot_pass_by_checking_nothing():
    """An empty version list is the most likely way this silently stops
    working, so it is an explicit failure."""
    text = REGISTRY_VERIFY.read_text()

    assert "refusing to report success" in text
    assert "-s digests.txt" in text


def test_the_re_verification_cannot_modify_what_it_inspects():
    document = yaml.safe_load(REGISTRY_VERIFY.read_text())

    assert document["permissions"] == {"contents": "read", "packages": "read"}
