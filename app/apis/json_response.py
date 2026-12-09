"""JSON responses whose raw bytes cannot be read as markup.

This is a JSON API with no templates, so the only way a response reaches an
HTML parser is by being embedded in a page or sniffed. `Content-Type:
application/json` and `X-Content-Type-Options: nosniff` both address that,
but neither is escaping, and the data is escaped here because that is where
it is written.

The substitutions are ordinary JSON string escapes, so every conforming
parser decodes them back to the original characters. Nothing on the client
side changes; only the bytes on the wire do.
"""

import json
from typing import Any

from fastapi.responses import JSONResponse

ESCAPES = {
    # Cannot open or close a tag, or start an entity.
    ord("<"): "\\u003c",
    ord(">"): "\\u003e",
    ord("&"): "\\u0026",
    # Valid in a JSON string but a line terminator in JavaScript, so an
    # unescaped one breaks out of a string literal when a body is inlined.
    0x2028: "\\u2028",
    0x2029: "\\u2029",
}


class EscapedJSONResponse(JSONResponse):
    """Serialize with markup-significant characters escaped."""

    # Spelled out rather than left to the client to infer. A body whose
    # encoding is undeclared is one the recipient has to guess at, and the
    # guess is what UTF-7 markup injection relied on.
    media_type = "application/json; charset=utf-8"

    def render(self, content: Any) -> bytes:
        serialized = json.dumps(
            content,
            ensure_ascii=False,
            allow_nan=False,
            indent=None,
            separators=(",", ":"),
        )
        return serialized.translate(ESCAPES).encode("utf-8")
