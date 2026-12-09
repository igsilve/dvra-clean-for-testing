"""Response models shared across API domains.

Kept here rather than duplicated per domain so that the shape of a plain
acknowledgement is defined once. Every route needs a response model for the
serialiser to constrain what leaves the process (T7358); without one, whatever
a handler happens to build is returned verbatim.
"""

from pydantic import BaseModel


class MessageResponse(BaseModel):
    """A single human-readable outcome and nothing else.

    Used by endpoints whose answer is an acknowledgement rather than a
    resource. Declaring it keeps a handler from returning the object it was
    working on - a user row, an exception, a database result - in place of the
    message.
    """

    detail: str
