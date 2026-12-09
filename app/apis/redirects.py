"""The only sanctioned way to issue a redirect.

No route redirects today. This exists because the first one that does will
most likely be a post-login or post-action hop carrying a `next` parameter,
and the obvious implementation of that is an open redirect: the application
lends its own domain to a phishing page, which is exactly what makes the
link convincing.

A test asserts that no route constructs a RedirectResponse directly, so this
helper is reachable from the rule rather than waiting to be discovered.
"""

from urllib.parse import urlparse

from fastapi import HTTPException, status
from fastapi.responses import RedirectResponse

# Hosts this application may send a browser to. Empty by default: there is
# no second property to hand users off to, and an allowlist that starts
# populated is one nobody revisits.
ALLOWED_REDIRECT_HOSTS = frozenset()


def is_safe_target(target: str) -> bool:
    """True when the target stays on this origin or an allowlisted host."""
    if not target:
        return False

    # A backslash is treated as a slash by several browsers, so "/\evil.test"
    # and "/\\evil.test" leave the origin despite looking relative.
    if "\\" in target:
        return False

    # Control characters, including the newline and tab that browsers strip
    # before parsing, which is how "java\nscript:" survives a naive check.
    if any(character < " " or character == "\x7f" for character in target):
        return False

    parsed = urlparse(target)

    if not parsed.scheme and not parsed.netloc:
        # Relative, and not protocol-relative: "//evil.test" has no scheme
        # but does have a host.
        return target.startswith("/") and not target.startswith("//")

    return parsed.scheme == "https" and parsed.hostname in ALLOWED_REDIRECT_HOSTS


def safe_redirect(target: str) -> RedirectResponse:
    """Redirect to ``target``, or refuse.

    Refusing rather than silently falling back to "/": a caller that asked
    for somewhere it may not go has made a mistake worth surfacing, and a
    quiet redirect to the wrong place is harder to notice than an error.
    """
    if not is_safe_target(target):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid redirect target",
        )

    return RedirectResponse(target)
