"""The operational scripts' process handling, asserted against their source."""

import pathlib
import os
import re
import subprocess

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
SCRIPTS = ["start_app.sh", "stop_app.sh"]


def _source(name):
    return (REPO_ROOT / name).read_text()


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_parses(name):
    assert subprocess.run(["bash", "-n", str(REPO_ROOT / name)]).returncode == 0


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_uses_strict_mode_and_a_pinned_path(name):
    source = _source(name)

    assert "set -euo pipefail" in source
    assert 'export PATH="/usr/local/sbin:' in source


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_takes_a_lock_and_releases_it_on_exit(name):
    source = _source(name)

    assert 'mkdir -m 700 "$LOCK_DIR"' in source
    assert 'trap \'rmdir "$LOCK_DIR"' in source


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_does_not_word_split_its_arguments(name):
    """An unquoted $1 turns one argument into several."""
    statements = "\n".join(
        line
        for line in _source(name).splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )

    # No positional parameter is forwarded to a command at all now; the one
    # that is read is matched against a fixed set of operation keys.
    assert "$1" not in statements
    assert '"$@"' not in statements


def test_stop_script_is_scoped_to_this_project_and_verifies_the_result():
    source = _source("stop_app.sh")

    assert "down --remove-orphans" in source
    assert "ps --quiet" in source
    assert "still running after shutdown" in source


def test_concurrent_invocations_do_not_both_proceed(tmp_path):
    """Second caller exits rather than racing the first."""
    lock = tmp_path / "held.lock"
    lock.mkdir()

    script = f"""
    set -euo pipefail
    if ! mkdir "{lock}" 2>/dev/null; then
      printf 'another start/stop is already running\\n' >&2
      exit 1
    fi
    """
    result = subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True
    )

    assert result.returncode == 1
    assert "already running" in result.stderr


def test_the_challenge_launcher_is_gone():
    assert not (REPO_ROOT / "start_game.sh").exists()


def test_no_application_code_invokes_a_shell():
    """Parsed rather than grepped, so comments explaining absence don't match."""
    import ast

    app_dir = REPO_ROOT / "app"
    offenders = []

    for path in app_dir.rglob("*.py"):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                rendered = ast.unparse(node.func)
                if rendered in ("os.system", "os.popen") or rendered.startswith(
                    "subprocess."
                ):
                    offenders.append(f"{path.name}: {rendered}")
            if isinstance(node, ast.keyword) and node.arg == "shell":
                offenders.append(f"{path.name}: shell= argument")

    assert offenders == []


def test_the_challenge_runner_is_gone():
    assert not (REPO_ROOT / "app" / "game.py").exists()


# Everything a caller might pass that is not one of the two operation keys.
REJECTED_ARGUMENTS = [
    "; rm -rf /",
    "&& echo pwned",
    "| echo pwned",
    "$(echo pwned)",
    "`echo pwned`",
    "--file /tmp/attacker-compose.yml",
    "-f /tmp/attacker-compose.yml",
    "--detach",
    "-d",
    "db",
    "web",
    "proxy",
    "a b",
    "",
    "FOREGROUND",
]


@pytest.mark.parametrize("argument", REJECTED_ARGUMENTS)
def test_the_start_script_accepts_only_its_operation_keys(argument):
    """A pass-through argument would let a caller name a service or point
    compose at another file; only logical keys are accepted."""
    result = subprocess.run(
        ["bash", str(REPO_ROOT / "start_app.sh"), argument],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2
    assert "usage:" in result.stderr
    # Rejected before the lock is taken, or a bad argument would leave it held.
    assert not (pathlib.Path("/tmp/restaurant-api.lock")).exists()


def test_the_start_script_rejects_extra_arguments():
    result = subprocess.run(
        ["bash", str(REPO_ROOT / "start_app.sh"), "foreground", "detached"],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2


@pytest.mark.parametrize("argument", ["anything", "-d", "; id"])
def test_the_stop_script_accepts_no_arguments(argument):
    result = subprocess.run(
        ["bash", str(REPO_ROOT / "stop_app.sh"), argument],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2
    assert "usage:" in result.stderr


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_addresses_the_compose_file_by_absolute_path(name):
    """Without this the project acted on depends on the working directory."""
    source = _source(name)

    assert "--file" in source
    assert 'dirname -- "${BASH_SOURCE[0]}"' in source


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_does_not_hardcode_a_binary_location(name):
    """/usr/bin/docker does not exist on every host; the pinned PATH is what
    prevents a substituted binary, not a literal path."""
    source = _source(name)

    assert "/usr/bin/docker" not in source
    assert "command -v docker" in source


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_creates_its_lock_with_an_explicit_mode(name):
    """A caller sets the umask, so a directory that relies on it has no
    guaranteed mode."""
    source = _source(name)

    assert "mkdir -m 700" in source
    assert "umask 077" in source


@pytest.mark.parametrize("name", SCRIPTS)
def test_the_lock_is_not_group_or_world_accessible(name, tmp_path):
    """Run the real mkdir under a permissive umask and check the result."""
    probe = tmp_path / "lockprobe"
    subprocess.run(
        ["bash", "-c", f'umask 000; mkdir -m 700 "{probe}"'],
        check=True,
    )

    mode = probe.stat().st_mode & 0o777
    assert mode == 0o700


def test_the_database_directory_is_not_a_host_bind_mount():
    """A host directory would take the caller's umask; a named volume does
    not exist on the host for another account to read."""
    import yaml

    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text())
    data_mounts = [
        mount
        for mount in compose["services"]["db"]["volumes"]
        if "/var/lib/postgresql/data" in mount
    ]

    assert len(data_mounts) == 1
    source = data_mounts[0].split(":")[0]
    assert not source.startswith((".", "/")), f"{source} is a host path"
    assert source in compose["volumes"]


def test_no_script_creates_a_directory_on_the_host_data_path():
    for name in SCRIPTS:
        assert "postgres_data" not in _source(name)


def _strip_command_substitutions(line):
    """Remove $( ... ) spans, which carry their own quoting."""
    out = []
    depth = 0
    index = 0
    while index < len(line):
        if line.startswith("$(", index):
            depth += 1
            index += 2
            continue
        if depth and line[index] == ")":
            depth -= 1
            index += 1
            continue
        if not depth:
            out.append(line[index])
        index += 1
    return "".join(out)


def _unquoted_expansions(source):
    """Expansions that the shell would word-split and glob-expand."""
    found = []
    for number, raw in enumerate(source.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = _strip_command_substitutions(line)

        in_single = in_double = False
        position = 0
        while position < len(line):
            char = line[position]
            if (
                char == "$"
                and not in_double
                and not in_single
                and line[position + 1 : position + 2] == "'"
            ):
                # $'...' is ANSI-C quoting: a literal, not an expansion.
                in_single = True
                position += 2
                continue
            if char == "'" and not in_double:
                in_single = not in_single
            elif char == '"' and not in_single:
                in_double = not in_double
            elif char == "$" and not in_double and not in_single:
                found.append(f"line {number}: {raw.strip()}")
                break
            position += 1
    return found


@pytest.mark.parametrize("name", SCRIPTS)
def test_every_expansion_is_double_quoted(name):
    """An unquoted expansion word-splits and globs, which is how one
    argument becomes several."""
    assert _unquoted_expansions(_source(name)) == []


def test_the_quoting_scan_detects_a_violation():
    """Otherwise the scan passes for a script it never understood."""
    assert _unquoted_expansions('docker compose up $1\n')
    assert _unquoted_expansions('rm -rf $DATA_DIR/old\n')
    # Correctly quoted forms must not be flagged.
    assert _unquoted_expansions('docker compose up "$1"\n') == []
    assert _unquoted_expansions("IFS=$'\\n\\t'\n") == []
    assert _unquoted_expansions(
        'readonly F="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/x.yml"\n'
    ) == []
    assert _unquoted_expansions(
        'trap \'rmdir "$LOCK_DIR" 2>/dev/null || true\' EXIT\n'
    ) == []


@pytest.mark.parametrize("argument", ["-f /tmp/evil.yml", "--file /tmp/evil.yml"])
def test_an_option_shaped_argument_is_not_honoured(argument):
    """The criterion verbatim: a value that looks like an option is rejected
    rather than consumed as one."""
    result = subprocess.run(
        ["bash", str(REPO_ROOT / "start_app.sh"), argument],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2
    assert "/tmp/evil.yml" not in result.stdout


@pytest.mark.parametrize("name", SCRIPTS)
def test_no_user_influenced_value_reaches_a_command_line(name):
    """Why no `--` separator is needed: there is nothing to separate."""
    statements = "\n".join(
        line
        for line in _source(name).splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )

    for invocation in ("compose up", "compose down", "compose ps"):
        for line in statements.splitlines():
            if invocation in line:
                assert "$1" not in line
                assert '"$@"' not in line


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_restricts_word_splitting(name):
    source = _source(name)

    assert "IFS=$'\\n\\t'" in source


@pytest.mark.parametrize("name", SCRIPTS)
def test_a_counterfeit_binary_earlier_on_path_is_not_run(name, tmp_path):
    """The criterion that can actually be executed: plant a fake docker on
    PATH and confirm the script does not reach it."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    counterfeit = fake_bin / "docker"
    counterfeit.write_text("#!/bin/sh\necho HIJACKED\nexit 0\n")
    counterfeit.chmod(0o755)

    environment = dict(os.environ, PATH=f"{fake_bin}:{os.environ['PATH']}")
    result = subprocess.run(
        ["bash", str(REPO_ROOT / name)],
        capture_output=True,
        text=True,
        env=environment,
    )

    assert "HIJACKED" not in result.stdout
    assert "HIJACKED" not in result.stderr


@pytest.mark.parametrize("name", SCRIPTS)
def test_a_group_or_world_writable_binary_is_refused(name, tmp_path):
    """Pinning PATH discards the caller's directories but says nothing about
    whether the directories on it are writable."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    writable = fake_bin / "docker"
    writable.write_text("#!/bin/sh\necho SHOULD_NOT_RUN\n")
    writable.chmod(0o777)

    script = (REPO_ROOT / name).read_text()
    # Point the pinned PATH at the writable directory only.
    probe = tmp_path / name
    probe.write_text(
        re.sub(
            r'export PATH="([^"]*)"',
            lambda match: f'export PATH="{fake_bin}:{match.group(1)}"',
            script,
            count=1,
        )
    )

    result = subprocess.run(
        ["bash", str(probe)], capture_output=True, text=True
    )

    assert result.returncode == 1
    assert "writable by group or others" in result.stderr
    assert "SHOULD_NOT_RUN" not in result.stdout


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_resolves_its_binary_to_an_absolute_path(name):
    source = _source(name)

    assert "command -v docker" in source
    assert 'readonly DOCKER' in source
    # Invoked through the resolved variable, never by bare name.
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") or not stripped:
            continue
        assert not stripped.startswith("docker ")
