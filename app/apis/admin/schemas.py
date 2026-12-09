from pydantic import BaseModel


class DiskUsage(BaseModel):
    """Structured figures rather than captured command output.

    A free-text `output` field was whatever the shell printed, which is how
    injected command output reached the response body in the first place.
    """

    mount: str
    total_bytes: int
    used_bytes: int
    free_bytes: int
