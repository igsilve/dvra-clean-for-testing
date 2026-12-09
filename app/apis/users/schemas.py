from apis.strict import StrictModel
from pydantic import constr


class UserRoleUpdate(StrictModel):
    username: constr(min_length=1, max_length=64)
    # Held to the assignable allowlist in the handler; bounded here so an
    # oversized value never reaches it.
    role: constr(min_length=1, max_length=32)
