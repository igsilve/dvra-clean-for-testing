"""Shared validation for personal data written through the profile routes.

Defined once rather than per route: PATCH and PUT both write the same columns,
and a constraint that exists on only one of them is bypassed by changing the
verb.
"""

from typing import Union

from pydantic import BaseModel, ConfigDict, constr, field_validator

# E.164-style digits only, so the stored number is dialable rather than merely
# well-intentioned.
PHONE_PATTERN = r"^\+?[1-9][0-9]{6,14}$"

NameField = Union[constr(min_length=1, max_length=100), None]
PhoneField = Union[constr(pattern=PHONE_PATTERN), None]


class ProfileRead(BaseModel):
    """Response shape for the profile routes.

    Separate from the update model on purpose: reusing an input model as a
    response model applies the write-side constraints to data already stored,
    so a record that predates them can no longer be read back.
    """

    username: str
    phone_number: str
    first_name: Union[str, None] = None
    last_name: Union[str, None] = None
    role: str
    phone_number_verified: bool


class PersonalDataUpdate(BaseModel):
    # Extra fields are rejected: an unrecognised key would otherwise be
    # setattr()'d straight onto the record, letting the body choose which
    # columns - `role` among them - get written. Whitespace is stripped before
    # the length checks, so " " is not a one-character name.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: NameField = None
    last_name: NameField = None
    phone_number: PhoneField = None

    @field_validator("first_name", "last_name")
    @classmethod
    def _no_control_chars(cls, value):
        if value is not None and any(char < " " for char in value):
            raise ValueError("name contains control characters")
        return value


def apply_updates(db_user, update: PersonalDataUpdate) -> bool:
    """Copy supplied fields onto the record; report whether the phone changed.

    Only fields the caller actually sent are applied, and an explicitly null
    name is ignored rather than erasing a value the caller never mentioned a
    replacement for.
    """
    changes = update.model_dump(exclude_unset=True)
    phone_changed = False

    for field, value in changes.items():
        if value is None:
            continue
        if field == "phone_number" and value != db_user.phone_number:
            phone_changed = True
        setattr(db_user, field, value)

    return phone_changed
