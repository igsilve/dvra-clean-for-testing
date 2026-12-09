"""Refuse to serve on a dependency version with a known advisory against it.

A version pin in pyproject.toml states an intent; it does not establish what
is actually installed. A lock file can be regenerated, a base image can carry
an older wheel, and a caret range happily resolves downwards when an index is
mirrored or pinned. This module checks the versions the process actually
imported, at startup, so a downgrade fails loudly at boot rather than quietly
reopening a fixed vulnerability.

Each floor below is the first release that carries the fix for an advisory
this application is exposed to, not simply the newest release available.
"""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as installed_version

from packaging.version import InvalidVersion, Version

# Distribution name -> first release carrying the fix.
MINIMUM_PATCHED_VERSIONS = {
    # Host header and request path could cross into the reconstructed URL's
    # authority, and form limits were ignored for urlencoded bodies.
    "starlette": "1.3.1",
    "fastapi": "0.166.0",
    # Multipart parsing denial of service.
    "python-multipart": "0.0.31",
    # Algorithm confusion and signature verification defects.
    "pyjwt": "2.15.1",
    "requests": "2.33.0",
    "urllib3": "2.5.0",
    "certifi": "2024.7.4",
    "cryptography": "44.0.1",
    "sqlalchemy": "2.0.20",
    "h11": "0.16.0",
    "anyio": "4.4.0",
}

# Packages that must not be present at all. python-jose has now shipped two
# rounds of HMAC/asymmetric key confusion with no fix for the second, so the
# verification path was moved to PyJWT; reinstalling it would quietly bring
# that path - and its unpatched ecdsa dependency - back.
FORBIDDEN_PACKAGES = ("python-jose",)


class InsecureDependencyError(RuntimeError):
    """Raised when an installed dependency predates a known fix."""


def _check_floor(name: str, floor: str) -> str | None:
    try:
        found = installed_version(name)
    except PackageNotFoundError:
        return f"{name} is required but not installed"
    try:
        # Compared as versions, never as strings: "0.0.9" sorts above
        # "0.0.31" lexically, which is exactly backwards.
        if Version(found) < Version(floor):
            return f"{name} {found} is older than the patched {floor}"
    except InvalidVersion:
        return f"{name} reports an unreadable version {found!r}"
    return None


def _check_absent(name: str) -> str | None:
    try:
        found = installed_version(name)
    except PackageNotFoundError:
        return None
    return f"{name} {found} must not be installed"


def check_dependencies() -> list[str]:
    """Return a problem description for every dependency that fails policy."""
    problems = [
        problem
        for name, floor in sorted(MINIMUM_PATCHED_VERSIONS.items())
        if (problem := _check_floor(name, floor))
    ]
    problems.extend(
        problem for name in FORBIDDEN_PACKAGES if (problem := _check_absent(name))
    )
    return problems


def assert_patched_dependencies() -> None:
    """Fail startup if any dependency is behind its advisory fix.

    Raising rather than logging is deliberate: a warning on a boot nobody
    watches leaves the vulnerable version serving traffic.
    """
    problems = check_dependencies()
    if problems:
        raise InsecureDependencyError(
            "refusing to start with known-vulnerable dependencies: "
            + "; ".join(problems)
        )
