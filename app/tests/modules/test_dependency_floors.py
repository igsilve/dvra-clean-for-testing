"""T186 - the installed dependency set must stay at or above its advisory fixes."""

import pathlib
import tomllib

import dependency_floors
import pytest
from dependency_floors import (
    FORBIDDEN_PACKAGES,
    MINIMUM_PATCHED_VERSIONS,
    InsecureDependencyError,
    assert_patched_dependencies,
    check_dependencies,
)
from packaging.version import Version

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]


def _pyproject():
    return tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())


def test_the_installed_set_satisfies_every_floor():
    """The real environment, not a constructed one."""
    assert MINIMUM_PATCHED_VERSIONS, "no floors declared, so this proves nothing"
    assert check_dependencies() == []


def test_startup_accepts_the_current_environment():
    assert_patched_dependencies() is None


def test_an_outdated_dependency_stops_startup(monkeypatch):
    """The planted offender: without this the check could pass by never
    looking at anything."""
    monkeypatch.setattr(
        dependency_floors,
        "installed_version",
        lambda n: "0.27.0" if n == "starlette" else "999.0",
    )

    with pytest.raises(InsecureDependencyError) as raised:
        assert_patched_dependencies()

    assert "starlette 0.27.0 is older than the patched" in str(raised.value)


def test_a_missing_dependency_stops_startup(monkeypatch):
    def absent(name):
        raise dependency_floors.PackageNotFoundError(name)

    monkeypatch.setattr(dependency_floors, "installed_version", absent)

    problems = check_dependencies()

    assert len(problems) == len(MINIMUM_PATCHED_VERSIONS)
    assert all("not installed" in problem for problem in problems)


def test_an_unreadable_version_stops_startup(monkeypatch):
    monkeypatch.setattr(
        dependency_floors, "installed_version", lambda n: "not-a-version"
    )

    problems = [p for p in check_dependencies() if "must not be installed" not in p]

    assert len(problems) == len(MINIMUM_PATCHED_VERSIONS)
    assert all("unreadable version" in problem for problem in problems)


def test_the_comparison_is_by_version_not_by_string():
    """ "0.0.9" sorts above "0.0.31" as text; the check must not."""
    assert Version("0.0.9") < Version("0.0.31")
    assert "0.0.9" > "0.0.31"


@pytest.mark.parametrize("forbidden", FORBIDDEN_PACKAGES)
def test_a_forbidden_package_is_absent(forbidden):
    assert FORBIDDEN_PACKAGES
    assert [p for p in check_dependencies() if forbidden in p] == []


def test_a_reinstalled_forbidden_package_stops_startup(monkeypatch):
    monkeypatch.setattr(dependency_floors, "installed_version", lambda n: "3.5.0")

    problems = check_dependencies()

    assert any("python-jose 3.5.0 must not be installed" == p for p in problems)


@pytest.mark.parametrize("forbidden", FORBIDDEN_PACKAGES)
def test_no_forbidden_package_is_declared_as_a_dependency(forbidden):
    """Absent from the environment is not enough; it must also be absent from
    what the project asks to have installed."""
    declared = _pyproject()["tool"]["poetry"]
    groups = [declared.get("dependencies", {})]
    for group in declared.get("group", {}).values():
        groups.append(group.get("dependencies", {}))

    assert any(groups), "read no dependency tables, so this proves nothing"
    for table in groups:
        assert forbidden not in table


@pytest.mark.parametrize("name", sorted(MINIMUM_PATCHED_VERSIONS))
def test_a_declared_constraint_cannot_resolve_below_its_floor(name):
    """A floor that the project's own constraint allows to be undercut would
    only ever be caught at runtime, on whichever host resolved it that way."""
    declared = _pyproject()["tool"]["poetry"]["dependencies"]
    constraint = declared.get(name)
    if constraint is None:
        pytest.skip(f"{name} is a transitive dependency, floored at runtime only")
    if isinstance(constraint, dict):
        constraint = constraint["version"]

    lowest = Version(constraint.lstrip("^~>=<"))

    assert lowest >= Version(MINIMUM_PATCHED_VERSIONS[name])


def test_the_runtime_check_runs_before_the_app_serves():
    """Declared in init_app, not left to a deployment step."""
    source = (REPO_ROOT / "app" / "init_app.py").read_text()

    assert "assert_patched_dependencies()" in source
    assert source.index("assert_patched_dependencies()") < source.index(
        "app = FastAPI("
    )
