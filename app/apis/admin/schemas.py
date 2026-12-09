from pydantic import BaseModel


class DiskUsage(BaseModel):
    output: str


class ChefPasswordReset(BaseModel):
    """The generated password, and deliberately nothing else.

    The declared model is what stops this route from widening into a general
    account dump: without one, returning the User row instead of the password
    string would serialise every column, including the stored hash.
    """

    password: str
