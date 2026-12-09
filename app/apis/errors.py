"""Explicit schema for error responses.

Error paths are the easiest place to leak an internal message or a raw record,
so they get a declared shape like any other response: a single `detail` string
and nothing else.
"""

from pydantic import BaseModel


class ErrorResponse(BaseModel):
    detail: str
