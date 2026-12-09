"""T3914 - a deployed image must be traceable to the code that produced it."""

import pathlib
import re

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
DOCKERFILE = (REPO_ROOT / "Dockerfile").read_text()
RELEASE = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text()
COMPOSE = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text())

REQUIRED_LABELS = (
    "org.opencontainers.image.source",
    "org.opencontainers.image.revision",
    "org.opencontainers.image.version",
    "org.opencontainers.image.created",
)


@pytest.mark.parametrize("label", REQUIRED_LABELS)
def test_the_image_carries_its_origin(label):
    """`docker inspect` on a running image has to answer which commit produced
    it, without reference to any external record that may not exist by then."""
    assert label in DOCKERFILE


def test_the_origin_values_come_from_the_build_not_the_file():
    """A revision written into the Dockerfile is correct for exactly one
    commit and wrong for every build after it, and a wrong origin is worse
    than a missing one."""
    for argument in ("VCS_REF", "BUILD_DATE", "VERSION"):
        assert re.search(rf'^ARG {argument}=""$', DOCKERFILE, re.MULTILINE)


def test_the_pipeline_supplies_the_commit_it_built():
    """The label is only meaningful if the revision is the commit checked out
    for this build."""
    assert '--build-arg "VCS_REF=${GITHUB_SHA}"' in RELEASE
    assert "BUILD_DATE=$(date -u" in RELEASE
    assert "VERSION=${GITHUB_REF_NAME}" in RELEASE


@pytest.mark.parametrize("service", ["web", "migrate"])
def test_locally_built_images_record_their_origin_too(service):
    """An image that cannot name its commit is the same problem whether it was
    built by the pipeline or on a laptop."""
    build = COMPOSE["services"][service]["build"]

    assert build["context"] == "."
    assert set(build["args"]) == {"VCS_REF", "BUILD_DATE", "VERSION"}


def test_the_base_image_origin_is_recorded():
    """ "Third-party artifacts in use have their origin recorded" - the base
    image is the largest third-party artifact in the result."""
    assert "org.opencontainers.image.base.name" in DOCKERFILE
    assert re.search(
        r'org\.opencontainers\.image\.base\.digest="sha256:[0-9a-f]{64}"', DOCKERFILE
    )


def test_the_recorded_base_digest_is_the_one_actually_built_from():
    """A label naming a different image than the FROM line would be a false
    origin record, which is the failure this control exists to prevent."""
    runtime = [line for line in DOCKERFILE.splitlines() if line.startswith("FROM ")][-1]
    built = re.search(r"@(sha256:[0-9a-f]{64})", runtime).group(1)
    labelled = re.search(
        r'org\.opencontainers\.image\.base\.digest="(sha256:[0-9a-f]{64})"', DOCKERFILE
    ).group(1)

    assert built == labelled


def test_origin_is_signed_rather_than_merely_stated():
    """Labels are part of the image and can be rewritten by whoever rebuilds
    it; the provenance attestation is what makes the claim checkable."""
    assert "--provenance=true" in RELEASE
    assert "cosign attest --yes" in RELEASE
