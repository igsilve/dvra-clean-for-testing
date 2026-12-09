"""Top-level object envelope for collection responses.

A JSON response whose top level is an array is easier to abuse through a
`<script src>` include than one whose top level is an object, so collections are
returned as `{"items": [...]}` even when the data looks harmless today.
"""

from typing import Generic, List, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class ItemsEnvelope(BaseModel, Generic[T]):
    items: List[T]
