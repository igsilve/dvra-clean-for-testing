"""No application module may build a command or evaluate code at runtime.

T7412 removed the one `df -h` shell call. These assertions are the
codebase-wide version of that: they fail if a shell, an interpreter or a
dynamic import reappears anywhere under app/, in a handler or not.
"""

import ast
import pathlib

import pytest

APP_DIR = pathlib.Path(__file__).resolve().parents[2]

# Builtins that evaluate code. __import__ is included because it is the
# usual way to reach one of the others indirectly.
FORBIDDEN_BUILTINS = {"eval", "exec", "compile", "__import__"}

# Process spawners, matched on the full dotted name: platform.system() reports
# the OS and spawns nothing, so a bare "system" would be a false positive.
FORBIDDEN_ATTRIBUTES = {
    "os.system",
    "os.popen",
    "os.spawnl",
    "os.spawnv",
    "os.spawnve",
    "os.execv",
    "os.execve",
    "os.execl",
    "os.fork",
    "os.forkpty",
    "os.posix_spawn",
}

FORBIDDEN_MODULES = {"subprocess", "commands", "pty"}


def _application_sources():
    for path in sorted(APP_DIR.rglob("*.py")):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        if "migrations" in path.parts:
            continue
        yield path


SOURCES = list(_application_sources())


def test_sources_were_discovered():
    """Guards against the scan silently walking an empty tree."""
    assert len(SOURCES) > 30
    assert any(path.name == "main.py" for path in SOURCES)


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_no_module_imports_a_process_spawner(path):
    tree = ast.parse(path.read_text())

    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(name.name.split(".")[0] for name in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])

    assert not (imported & FORBIDDEN_MODULES), f"{path.name} imports a spawner"


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_no_module_executes_code_at_runtime(path):
    tree = ast.parse(path.read_text())

    offenders = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        rendered = ast.unparse(node.func)
        if rendered in FORBIDDEN_BUILTINS or rendered in FORBIDDEN_ATTRIBUTES:
            offenders.append(rendered)

    assert offenders == [], f"{path.name} calls {offenders}"


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_no_module_passes_shell_true(path):
    tree = ast.parse(path.read_text())

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for keyword in node.keywords:
            if keyword.arg == "shell":
                assert ast.unparse(keyword.value) == "False", (
                    f"{path.name} passes shell={ast.unparse(keyword.value)}"
                )


def test_the_scan_detects_a_violation(tmp_path, monkeypatch):
    """The scan is only worth anything if it fails on a real offender."""
    offender = tmp_path / "offender.py"
    offender.write_text(
        "import subprocess\n"
        "def run(user_input):\n"
        "    return subprocess.run('df -h ' + user_input, shell=True)\n"
    )

    with pytest.raises(AssertionError):
        test_no_module_imports_a_process_spawner(offender)

    with pytest.raises(AssertionError):
        test_no_module_passes_shell_true(offender)

    evaluator = tmp_path / "evaluator.py"
    evaluator.write_text("def run(expr):\n    return eval(expr)\n")

    with pytest.raises(AssertionError):
        test_no_module_executes_code_at_runtime(evaluator)


# Deserializers that reconstruct arbitrary objects, so the data format is
# itself executable. yaml.load is included because its default loader
# instantiates Python objects unless SafeLoader is passed explicitly.
FORBIDDEN_DESERIALIZERS = {"pickle", "cPickle", "marshal", "shelve", "dill", "jsonpickle"}


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_no_module_deserializes_objects(path):
    tree = ast.parse(path.read_text())

    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(name.name.split(".")[0] for name in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])

    assert not (imported & FORBIDDEN_DESERIALIZERS), f"{path.name} imports a deserializer"

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            assert ast.unparse(node.func) != "yaml.load", f"{path.name} calls yaml.load"


def test_the_deserializer_scan_detects_a_violation(tmp_path):
    offender = tmp_path / "offender.py"
    offender.write_text("import pickle\ndef load(raw):\n    return pickle.loads(raw)\n")

    with pytest.raises(AssertionError):
        test_no_module_deserializes_objects(offender)


# Template engines evaluate expressions in their source, so a template built
# from request data is code execution with extra steps. None is reachable from
# application code today; these assertions keep it that way, because the next
# feature that renders an email body is where one would appear.
TEMPLATE_MODULES = {"jinja2", "mako", "chameleon", "genshi", "tornado"}

# Constructors that compile a template from a string rather than a named file.
TEMPLATE_FROM_STRING = {"Template", "from_string", "render_template_string"}


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_no_module_reaches_a_template_engine(path):
    tree = ast.parse(path.read_text())

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = {name.name.split(".")[0] for name in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = {node.module.split(".")[0]}
        else:
            continue

        assert not (names & TEMPLATE_MODULES), f"{path.name} imports a template engine"
        # string.Template performs substitution, not evaluation, but it is
        # the usual first step toward a real engine.
        assert "string" not in names or "Template" not in {
            name.name for name in getattr(node, "names", [])
        }


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_no_module_compiles_a_template_from_a_string(path):
    tree = ast.parse(path.read_text())

    offenders = [
        ast.unparse(node.func)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and ast.unparse(node.func).split(".")[-1] in TEMPLATE_FROM_STRING
    ]

    assert offenders == [], f"{path.name} builds a template from a string: {offenders}"


def test_the_template_scan_detects_a_violation(tmp_path):
    offender = tmp_path / "offender.py"
    offender.write_text(
        "from jinja2 import Template\n"
        "def greet(name):\n"
        "    return Template('Hello ' + name).render()\n"
    )

    with pytest.raises(AssertionError):
        test_no_module_reaches_a_template_engine(offender)

    with pytest.raises(AssertionError):
        test_no_module_compiles_a_template_from_a_string(offender)


# Calls that open or manipulate a filesystem path, matched on the full dotted
# name: a bare "replace" or "move" also names a datetime and a string method.
# The concern is not that these are used - config and static assets both must
# - but that a new caller could pass one a value derived from a request.
FILESYSTEM_CALLS = {
    "os.remove",
    "os.unlink",
    "os.rmdir",
    "os.makedirs",
    "os.mkdir",
    "os.rename",
    "os.replace",
    "os.open",
    "os.scandir",
    "os.listdir",
    "shutil.copy",
    "shutil.copyfile",
    "shutil.copytree",
    "shutil.rmtree",
    "shutil.move",
}

# Path methods that read or write, matched on the attribute name since the
# receiver is a Path object rather than a module.
PATH_METHODS = {"write_text", "write_bytes", "unlink", "rmdir", "touch"}

# The only modules permitted to touch a path, each with its containment
# check: config.py resolves against SECRETS_ROOT, static_assets.py matches an
# exact-filename allowlist.
PATH_HANDLING_MODULES = {"config.py", "static_assets.py"}


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_only_the_designated_modules_touch_the_filesystem(path):
    """A third path surface would need its own containment check, so adding
    one should be a deliberate act rather than an import away."""
    if path.name in PATH_HANDLING_MODULES:
        return

    tree = ast.parse(path.read_text())

    offenders = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        rendered = ast.unparse(node.func)
        if rendered in FILESYSTEM_CALLS:
            offenders.append(rendered)
        elif rendered == "open":
            # The builtin. Image.open and io.BytesIO take bytes, not a path.
            offenders.append(rendered)
        elif rendered.split(".")[-1] in PATH_METHODS and "Path" in ast.unparse(node):
            offenders.append(rendered)

    assert offenders == [], f"{path.name} touches the filesystem: {offenders}"


def test_the_filesystem_scan_detects_a_violation(tmp_path):
    offender = tmp_path / "offender.py"
    offender.write_text(
        "def read(name):\n    return open('/var/data/' + name).read()\n"
    )

    with pytest.raises(AssertionError):
        test_only_the_designated_modules_touch_the_filesystem(offender)

    remover = tmp_path / "remover.py"
    remover.write_text("import os\ndef drop(name):\n    os.remove('/var/' + name)\n")

    with pytest.raises(AssertionError):
        test_only_the_designated_modules_touch_the_filesystem(remover)


@pytest.mark.parametrize("module", sorted(PATH_HANDLING_MODULES))
def test_each_path_handling_module_resolves_before_comparing(module):
    """String-matching ".." is bypassable; the resolved path is what counts."""
    source = (APP_DIR / module).read_text()

    assert "resolve()" in source
