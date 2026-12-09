from db.models import UserRole
from pydantic import BaseModel, ConfigDict


class UserRoleUpdate(BaseModel):
    # extra="forbid" keeps this from being a mass-assignment vector, and
    # typing role as the enum means an unknown privilege name is rejected by
    # validation rather than written to the column as free text.
    model_config = ConfigDict(extra="forbid")

    username: str
    role: UserRole
