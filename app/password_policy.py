"""The single password policy for every account in this application.

End-user accounts and server-to-server system accounts share this baseline. A
caller may demand a longer minimum, but nothing may relax the rules below: a
system-specific validator that accepted weaker credentials would reintroduce
exactly the weakness this policy exists to prevent.
"""

MIN_PASSWORD_LENGTH = 12

# Machine-to-machine credentials are generated, never typed, so there is no
# usability reason to hold them to the human baseline.
MIN_SYSTEM_CREDENTIAL_LENGTH = 32

# Credentials that meet the length rule but are trivially guessable. Kept small
# and exact; this is a backstop, not a substitute for the length requirement.
_KNOWN_WEAK_PASSWORDS = frozenset(
    {
        "password1234",
        "passwordpassword",
        "123456789012",
        "qwertyuiop12",
        "administrator",
        "changeme1234",
        "letmein12345",
    }
)


class PasswordPolicyError(ValueError):
    """Raised when a password does not satisfy the shared policy."""


def validate_password_policy(
    password: str, *, min_length: int = MIN_PASSWORD_LENGTH
) -> None:
    """Raise PasswordPolicyError unless the password satisfies the policy.

    `min_length` may only be raised above the shared baseline, never lowered.
    """
    effective_min = max(min_length, MIN_PASSWORD_LENGTH)

    if not password or len(password) < effective_min:
        raise PasswordPolicyError(
            f"password must be at least {effective_min} characters"
        )

    if password.lower() in _KNOWN_WEAK_PASSWORDS:
        raise PasswordPolicyError("password is too common")
