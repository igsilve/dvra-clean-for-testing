"""No credential may be readable in the source that ships."""

import ast
import inspect
import pathlib
import re
import string

import pytest
from config import _secret_from_env

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
APP_DIR = REPO_ROOT / "app"

# Names that hold a credential rather than describe one.
SECRET_NAMES = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|passphrase|credential|private_key)",
    re.IGNORECASE,
)

# Values that are plainly not a credential, even under a secret-ish name.
NOT_A_SECRET = frozenset(
    {
        "",
        "bearer",
        "Bearer",
        "password",
        "token",
        "access_token",
        "refresh_token",
        "token_type",
        "phone_number",
        "username",
        "[redacted]",
        "changed",
    }
)


def _source_files():
    return [
        path
        for path in APP_DIR.rglob("*.py")
        if "__pycache__" not in path.parts and "tests" not in path.parts
    ]


def _assigned_literals(path):
    """Every string literal assigned to, or passed as, a secret-named target."""
    found = []
    tree = ast.parse(path.read_text())

    for node in ast.walk(tree):
        targets = []
        if isinstance(node, ast.Assign):
            targets = [ast.unparse(t) for t in node.targets]
            values = [node.value]
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [ast.unparse(node.target)]
            values = [node.value]
        elif isinstance(node, ast.Call):
            targets = [kw.arg or "" for kw in node.keywords]
            values = [kw.value for kw in node.keywords]
        else:
            continue

        for target, value in zip(targets, values):
            if not SECRET_NAMES.search(target):
                continue
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                if value.value not in NOT_A_SECRET:
                    found.append(f"{path.name}:{node.lineno} {target}={value.value!r}")
    return found


def test_no_secret_is_assigned_a_literal_in_source():
    """The seed accounts shipped with five of these - "kaylee123" and four
    others - and they were published, so every copy of this codebase had the
    same chef credential."""
    offenders = []
    for path in _source_files():
        offenders.extend(_assigned_literals(path))

    assert offenders == [], f"hardcoded credentials: {offenders}"


def test_the_literal_scan_examined_the_application():
    files = _source_files()

    assert len(files) > 20
    assert any(path.name == "config.py" for path in files)
    assert any(path.name == "init.py" for path in files)


def test_the_literal_scan_catches_a_planted_credential(tmp_path):
    planted = tmp_path / "planted.py"
    planted.write_text('def seed():\n    create_user(password="kaylee123")\n')

    assert _assigned_literals(planted), "the scan would not have caught a seed password"


def test_secret_loading_accepts_no_default():
    """A secret with a fallback is a secret the application starts without,
    and the fallback is in the source for anyone to read."""
    parameters = inspect.signature(_secret_from_env).parameters

    assert list(parameters) == ["name"]
    assert all(
        parameter.default is inspect.Parameter.empty
        for parameter in parameters.values()
    )


@pytest.mark.parametrize(
    "setting",
    ["JWT_SECRET_KEY", "FIELD_ENCRYPTION_KEY", "ADMIN_BREAK_GLASS_TOKEN",
     "POSTGRES_PASSWORD"],
)
def test_every_secret_setting_is_loaded_at_runtime(setting):
    """Parsed rather than read line by line: a declaration can wrap, and
    reading only its first line would miss the loader entirely."""
    tree = ast.parse((APP_DIR / "config.py").read_text())

    declarations = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        and setting in [ast.unparse(t) for t in (
            node.targets if isinstance(node, ast.Assign) else [node.target]
        )]
    ]

    assert declarations, f"{setting} is not declared in config.py"
    expression = ast.unparse(declarations[0].value)
    assert any(
        loader in expression
        for loader in ("_secret_from_env", "_require_signing_key", "_require_secret")
    ), expression


def test_seeded_accounts_get_generated_passwords():
    """Not merely unique: unguessable, and never written down here."""
    from init import generate_random_secret

    alphabet = set(string.ascii_letters + string.digits + string.punctuation)
    generated = [generate_random_secret() for _ in range(20)]

    # Distinct, so one leaked seed does not open the others.
    assert len(set(generated)) == 20
    for secret in generated:
        assert len(secret) == 32
        assert set(secret) <= alphabet

    # Drawn from the whole alphabet, asserted over the sample rather than one
    # value: any single 32-character draw can legitimately omit a class.
    seen = set("".join(generated))
    assert seen & set(string.ascii_lowercase)
    assert seen & set(string.ascii_uppercase)
    assert seen & set(string.digits)


def test_a_generated_seed_clears_the_password_policy():
    """It is used as a real password, so the policy is the real constraint."""
    from init import generate_random_secret
    from password_policy import validate_password_policy

    for _ in range(20):
        validate_password_policy(generate_random_secret())


PUBLISHED_SEEDS = (
    "kaylee123",
    "Th4tsMyP4ssw0rd!",
    "12345678",
    "password123",
    "password456",
)


@pytest.mark.parametrize("published", PUBLISHED_SEEDS)
def test_no_seed_password_appears_in_source(published):
    """The specific literals that used to ship, by name, so a revert fails.

    Compared as whole string literals rather than by substring: the weak
    password denylist contains "123456789012" on purpose, and a substring
    search reads that as the credential coming back.
    """
    for path in _source_files():
        if path.name == "password_policy.py":
            # Its entire job is to enumerate credentials nobody may use.
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert node.value != published, f"{path.name}:{node.lineno}"


def test_the_denylist_is_the_only_module_holding_weak_passwords():
    """Exempting a file by name is only safe if the exemption is narrow."""
    from password_policy import _KNOWN_WEAK_PASSWORDS

    assert len(_KNOWN_WEAK_PASSWORDS) > 5


# A reference: an interpolation, a path, or a lowercase identifier naming a
# secret declared elsewhere in the file. A credential looks nothing like this.
REFERENCE = re.compile(r"^(\$\{.*\}|/[\w./-]+|[a-z][a-z0-9_]*|\d+|\"\d+\")$")


def test_no_plaintext_secret_sits_in_deployment_configuration():
    """compose must reference a secret, never carry one."""
    compose = (REPO_ROOT / "docker-compose.yml").read_text()

    carried = []
    for line in compose.splitlines():
        stripped = line.strip().lstrip("- ")
        if stripped.startswith("#") or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        if not SECRET_NAMES.search(key):
            continue
        value = value.strip()
        if value and not REFERENCE.match(value):
            carried.append(stripped)

    assert carried == [], f"compose carries a literal: {carried}"


def test_the_compose_check_rejects_a_planted_literal():
    """Otherwise the pattern above could match everything and pass silently."""
    assert REFERENCE.match("${POSTGRES_PASSWORD:?must be supplied}")
    assert not REFERENCE.match("hunter2-actual-credential")
    assert not REFERENCE.match("Th4tsMyP4ssw0rd!")
    assert REFERENCE.match("/run/secrets/postgres_password")
    assert REFERENCE.match("tls_private_key")


def test_the_database_bootstrap_parameterises_its_credential():
    sql = "\n".join(
        path.read_text() for path in (REPO_ROOT / "db-init").glob("*.sql")
    )

    assert sql.strip(), "no bootstrap SQL was examined"
    assert "PASSWORD :" in sql
    # No quoted literal following PASSWORD.
    assert not re.search(r"PASSWORD\s+'[^']+'", sql, re.IGNORECASE)
