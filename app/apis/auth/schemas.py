from typing import Union

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator
from typing_extensions import Annotated


class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    username: Union[str, None] = None


class User(BaseModel):
    username: str
    phone_number: str
    first_name: Union[str, None] = None
    last_name: Union[str, None] = None
    role: Union[str, None] = None


class UserRead(BaseModel):
    username: str
    phone_number: str
    first_name: Union[str, None] = None
    last_name: Union[str, None] = None
    role: str


class UserUpdate(BaseModel):
    username: str
    first_name: Union[str, None] = None
    last_name: Union[str, None] = None
    phone_number: Union[str, None] = None


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: Annotated[str, StringConstraints(min_length=3, max_length=64)]
    password: Annotated[str, StringConstraints(min_length=12)]
    phone_number: Annotated[str, StringConstraints(pattern=r"^\+?[0-9]{4,15}$")]
    first_name: Annotated[str, StringConstraints(max_length=100)] | None = None
    last_name: Annotated[str, StringConstraints(max_length=100)] | None = None

    # Consent is explicit, versioned, and must be affirmatively true. Both
    # fields are required, so an omitted consent is a rejected registration
    # rather than an assumed agreement.
    privacy_notice_version: Annotated[str, StringConstraints(max_length=20)]
    consent_to_processing: bool

    @field_validator("consent_to_processing")
    @classmethod
    def _must_consent(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("consent_to_processing must be true to register")
        return v


class NewPasswordData(BaseModel):
    username: str
    reset_password_code: str
    new_password: str
