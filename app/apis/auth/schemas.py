from typing import Union

from apis.strict import OptionalUserText, StrictModel, UserText
from pydantic import BaseModel, ConfigDict, constr, field_validator


class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    username: Union[str, None] = None


class User(BaseModel):
    username: UserText
    phone_number: UserText
    first_name: OptionalUserText = None
    last_name: OptionalUserText = None
    # Server-assigned, not user-authored.
    role: Union[str, None] = None


class UserRead(BaseModel):
    username: UserText
    phone_number: UserText
    first_name: OptionalUserText = None
    last_name: OptionalUserText = None
    # Server-assigned, not user-authored.
    role: str


class UserUpdate(StrictModel):
    """Used by the role-update helper, not by a profile route.

    The profile routes validate through apis/auth/personal_data.py.
    """

    username: constr(min_length=1, max_length=64)
    first_name: Union[constr(max_length=100), None] = None
    last_name: Union[constr(max_length=100), None] = None
    phone_number: Union[constr(max_length=20), None] = None


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: constr(min_length=3, max_length=64)
    password: constr(min_length=12)
    phone_number: constr(pattern=r"^\+?[0-9]{7,15}$")
    first_name: Union[constr(max_length=100), None] = None
    last_name: Union[constr(max_length=100), None] = None

    # Consent is explicit, versioned, and must be affirmatively true.
    privacy_notice_version: constr(max_length=20)
    consent_to_processing: bool

    @field_validator("consent_to_processing")
    @classmethod
    def _must_consent(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("consent_to_processing must be true to register")
        return v


class NewPasswordData(StrictModel):
    username: constr(min_length=1, max_length=64)
    reset_password_code: constr(min_length=1, max_length=128)
    # Held to the full password policy in the handler; bounded here so an
    # oversized value never reaches the hasher.
    new_password: constr(min_length=1, max_length=128)
