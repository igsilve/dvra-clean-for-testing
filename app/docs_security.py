"""Hardening for the server-rendered documentation pages.

These are the only HTML this application produces. FastAPI's generator
interpolates values into three different contexts in one document: the title
into element text, the favicon into an href attribute, and the OpenAPI URL
into a single-quoted JavaScript string. HTML-escaping is correct for the
first two and useless for the third, because a browser does not decode
entities inside a script element, so the URL is constrained by validation
instead of escaping.

The page also bootstraps Swagger UI from an inline script. Rather than allow
'unsafe-inline', the script's hash is computed from the page that is actually
rendered and named in the policy, so the policy permits exactly that one
script and nothing else an injection could add.
"""

import base64
import hashlib
import re
from html import escape

# Where the Swagger UI bundle and its stylesheet come from.
SWAGGER_CDN = "https://cdn.jsdelivr.net"
FASTAPI_IMG = "https://fastapi.tiangolo.com"

# Only attribute-less <script> elements carry inline code; <script src=...>
# has no body to hash.
_INLINE_SCRIPT = re.compile(r"<script>(.*?)</script>", re.DOTALL)

# A mount prefix is a path. Anything that could close an attribute or a
# JavaScript string has no legitimate meaning in one.
_SAFE_ROOT_PATH = re.compile(r"^(/[A-Za-z0-9._~-]+)*$")


def validated_root_path(root_path: str) -> str:
    """Return the mount prefix, or refuse to start.

    Validated rather than escaped: this value lands inside a JavaScript
    string literal, where HTML escaping would not prevent a breakout.
    """
    if not _SAFE_ROOT_PATH.match(root_path):
        raise RuntimeError(
            f"ROOT_PATH {root_path!r} is not a plain path; it is interpolated "
            "into HTML and JavaScript and must contain no quotes or markup"
        )
    return root_path


def escaped_title(title: str) -> str:
    """Escape for element text and attribute context."""
    return escape(title, quote=True)


def inline_script_hashes(html: str) -> list:
    """CSP source expressions for every inline script in the document.

    A browser hashes the element's text content exactly, so the bytes
    between the tags are hashed without normalisation.
    """
    hashes = []
    for body in _INLINE_SCRIPT.findall(html):
        digest = hashlib.sha256(body.encode("utf-8")).digest()
        hashes.append(f"'sha256-{base64.b64encode(digest).decode()}'")
    return hashes


def docs_csp(script_hashes=()) -> str:
    """Policy for the documentation pages.

    Without the hashes the inline bootstrap is blocked and the page renders
    an empty shell, so a policy that omits them is not stricter - it is
    broken, which is how 'unsafe-inline' ends up being added later.
    """
    script_src = " ".join(["'self'", SWAGGER_CDN, *script_hashes])
    return (
        "default-src 'none'; "
        f"script-src {script_src}; "
        f"style-src 'self' {SWAGGER_CDN} 'unsafe-inline'; "
        f"img-src 'self' {FASTAPI_IMG} data:; "
        f"font-src {SWAGGER_CDN}; "
        "connect-src 'self'; "
        "base-uri 'none'; "
        "form-action 'none'; "
        "frame-ancestors 'none'"
    )
