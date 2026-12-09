"""Base model for request bodies.

Pydantic's default for an unknown field is to ignore it, which is quieter than
accepting it but just as misleading: the caller is told the request succeeded
while part of it was discarded. Forbidding extras turns a typo or a crafted
field into a 422 instead.

Declared once and inherited rather than repeated per model. The same
constraint written out per class is how PATCH /profile came to forbid extras
while PUT /profile did not.
"""

from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    """Reject unknown fields and strip surrounding whitespace."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


TEXT_CONTRACT = (
    "User-authored text. Supplied by a customer and returned verbatim, so it "
    "may contain characters that are significant in HTML, JavaScript or SQL. "
    "Bind it through an interface that assigns text (textContent, or a "
    "framework's escaping interpolation) and never one that parses markup "
    "(innerHTML, dangerouslySetInnerHTML, v-html). The response escapes it "
    "for JSON, which keeps it safe in transit but says nothing about how it "
    "is rendered."
)

# The server cannot make the rendering decision for its clients, so it states
# the obligation where they will actually encounter it: in the published
# OpenAPI schema. Declared once rather than per field, so the wording cannot
# drift between models.
UserText = Annotated[str, Field(description=TEXT_CONTRACT)]

# An Optional[UserText] would bury the description inside the schema's anyOf,
# where a client reading properties[field]["description"] will not find it.
# Annotating the optional type instead hoists it to the field.
OptionalUserText = Annotated[Optional[str], Field(description=TEXT_CONTRACT)]
