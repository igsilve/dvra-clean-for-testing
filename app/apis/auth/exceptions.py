class UserAlreadyExistsException(Exception):
    pass


class PasswordPolicyError(Exception):
    """Raised when a supplied password does not meet the minimum policy."""

    pass
