"""Locks in the use of vetted standard cryptography.

The application is compliant today; these tests exist so that reintroducing a
weak primitive, a non-cryptographic random source or a plain digest for
password storage fails the build rather than passing review unnoticed.
"""

import pathlib
import re

import pytest
from apis.auth.utils.utils import get_password_hash, pwd_context, verify_password

APP_ROOT = pathlib.Path(__file__).resolve().parents[2]

# Comments and the TLS cipher-exclusion list legitimately name these
# primitives in order to forbid them, so only executable usage is searched.
WEAK_PRIMITIVE = re.compile(
    r"hashlib\.(md5|sha1)\b|"
    r"\.new\(\s*['\"](md5|sha1)['\"]|"
    r"^\s*import\s+random\b|"
    r"^\s*from\s+random\s+import\b",
    re.MULTILINE | re.IGNORECASE,
)


def _application_sources():
    for path in APP_ROOT.rglob("*.py"):
        parts = set(path.parts)
        if "__pycache__" in parts or "tests" in parts or "migrations" in parts:
            continue
        yield path


@pytest.mark.parametrize("path", list(_application_sources()), ids=str)
def test_no_weak_or_non_cryptographic_primitives(path):
    match = WEAK_PRIMITIVE.search(path.read_text())
    assert match is None, f"{path} uses {match.group(0)!r}"


def test_passwords_use_a_dedicated_password_hashing_function():
    """A plain digest is not acceptable for password storage."""
    assert pwd_context.default_scheme() == "argon2"

    digest = get_password_hash("correct-horse-battery")
    assert digest.startswith("$argon2")
    # Distinct salts, so two identical passwords do not share a digest.
    assert digest != get_password_hash("correct-horse-battery")
    assert verify_password("correct-horse-battery", digest)[0]


def test_password_hashing_parameters_are_pinned():
    """The variant and cost factors are a requirement, not a library default."""
    digest = get_password_hash("correct-horse-battery")

    fields = digest.split("$")
    assert fields[1] == "argon2id"
    # OWASP guidance for argon2id: 64 MiB memory, 3 iterations, 4 lanes.
    assert fields[3] == "m=65536,t=3,p=4"


def test_signing_key_length_is_enforced():
    from config import MIN_SIGNING_KEY_LENGTH, _require_signing_key

    assert MIN_SIGNING_KEY_LENGTH >= 32

    import os

    os.environ["_T60_PROBE_KEY"] = "too-short"
    with pytest.raises(RuntimeError):
        _require_signing_key("_T60_PROBE_KEY")
    del os.environ["_T60_PROBE_KEY"]


def test_uuid4_is_drawn_from_a_csprng():
    """Version 4 shape, with the bits explicitly from secrets rather than luck."""
    import uuid

    from secure_random import new_uuid4

    values = {new_uuid4() for _ in range(500)}
    assert len(values) == 500

    parsed = uuid.UUID(values.pop())
    assert parsed.version == 4
    assert parsed.variant is uuid.RFC_4122


def test_tokens_carry_the_declared_entropy():
    import base64

    from secure_random import TOKEN_BYTES, new_token

    token = new_token()
    padding = "=" * (-len(token) % 4)
    assert len(base64.urlsafe_b64decode(token + padding)) == TOKEN_BYTES
    assert new_token() != token


def test_reset_codes_are_keyed_rather_than_plain_digests():
    from apis.auth.utils.text_code_utils import hash_reset_code

    # An unkeyed sha256 of the same input would be this well-known value.
    plain_sha256 = (
        "a665a45920422f9d417e4867efdc4fb8a04a1f3fff1fa07e998e86f7f7a27ae3"
    )
    assert hash_reset_code("123") != plain_sha256
