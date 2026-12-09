"""Startup enforcement of minimum patched dependency versions.

Pinning versions in `pyproject.toml` only constrains resolution; it does not
stop a container from being built or run against something older. This guard
runs before the application is constructed, so a known-vulnerable package stops
startup instead of being discovered after it has already served traffic.

Floors are the lowest version carrying the relevant upstream security fix, not
simply the version currently installed. Raise them as advisories land.
"""

from importlib.metadata import PackageNotFoundError, version

from packaging.version import Version

# distribution name -> minimum approved version
#
# These floors are the versions that `pip-audit` reports as clean for the
# current advisory set, not merely the versions that happen to be installed.
# Every one of them was raised after an audit showed the earlier floor was
# itself vulnerable; re-run `pip-audit` before relaxing any of them.
MINIMUM_PATCHED_VERSIONS = {
    # starlette <= 0.27.0 carried 7 advisories, all reachable only by upgrading
    # fastapi, which hard-constrained it to the 0.27.x line.
    "starlette": "1.10.0",
    # fastapi < 0.109.1: ReDoS in Content-Type parsing (PYSEC-2024-38)
    "fastapi": "0.165.2",
    "pydantic": "2.14.4",
    "SQLAlchemy": "2.1.10",
    # requests < 2.32.4: .netrc credential leak on redirect
    "requests": "2.34.2",
    # urllib3 < 2.5.0: redirect and proxy handling advisories
    "urllib3": "2.8.0",
    # python-jose < 3.4.0: algorithm confusion with ECDSA keys (PYSEC-2024-233)
    "python-jose": "3.5.0",
    # passlib < 1.9.x cannot read bcrypt >= 4.1 (it reads bcrypt.__about__)
    "passlib": "1.9.6",
    "bcrypt": "5.1.0",
    "argon2-cffi": "25.1.0",
    # python-multipart <= 0.0.17: several parser denial-of-service advisories
    "python-multipart": "0.0.34",
    # pillow parses untrusted remote images here, so its advisories are
    # reachable from request input. 12.x and earlier carried 40+ of them.
    "pillow": "13.0.0",
    "alembic": "1.20.1",
    "anyio": "4.16.0",
    # h11 < 0.16.0: request smuggling via lenient line termination
    "h11": "0.16.0",
}


def get_unpatched_packages() -> list[str]:
    """Return a description of every dependency that fails its floor."""
    problems: list[str] = []

    for name, minimum in MINIMUM_PATCHED_VERSIONS.items():
        try:
            installed = version(name)
        except PackageNotFoundError:
            problems.append(f"{name}: not installed (requires >= {minimum})")
            continue

        # Compare parsed versions: "2.10" sorts below "2.9" as a string.
        if Version(installed) < Version(minimum):
            problems.append(f"{name}: {installed} installed, requires >= {minimum}")

    return problems


def assert_patched_dependencies() -> None:
    """Refuse to start when any dependency is below its approved version."""
    problems = get_unpatched_packages()
    if problems:
        raise RuntimeError(
            "Refusing to start with unpatched dependencies:\n  "
            + "\n  ".join(problems)
        )
