"""Values meant to be read as text must arrive unambiguously as text."""

import pytest
from apis.auth.schemas import User, UserRead
from apis.menu.schemas import MenuItem
from apis.strict import TEXT_CONTRACT

# Response fields holding text a customer wrote.
USER_AUTHORED = [
    (MenuItem, "name"),
    (MenuItem, "category"),
    (MenuItem, "description"),
    (User, "username"),
    (User, "phone_number"),
    (User, "first_name"),
    (User, "last_name"),
    (UserRead, "username"),
    (UserRead, "phone_number"),
    (UserRead, "first_name"),
    (UserRead, "last_name"),
]


@pytest.mark.parametrize("model,field", USER_AUTHORED)
def test_user_authored_text_carries_the_rendering_contract(model, field):
    """The schema is the server's only channel for an obligation the client
    has to meet, so the statement has to travel with the field."""
    assert model.model_fields[field].description == TEXT_CONTRACT


@pytest.mark.parametrize("model,field", USER_AUTHORED)
def test_the_contract_reaches_the_published_schema(model, field):
    schema = model.model_json_schema()
    rendered = schema["properties"][field]

    # Must sit at the field, not nested in anyOf, so a client reading
    # properties[field]["description"] actually finds it.
    assert rendered.get("description") == TEXT_CONTRACT


def test_the_contract_names_both_safe_and_unsafe_interfaces():
    """Guidance that only says "escape it" leaves the reader to work out how."""
    for safe in ("textContent",):
        assert safe in TEXT_CONTRACT
    for unsafe in ("innerHTML", "dangerouslySetInnerHTML", "v-html"):
        assert unsafe in TEXT_CONTRACT


def test_a_server_assigned_field_is_not_labelled_user_authored():
    """Labelling everything would make the label mean nothing."""
    assert UserRead.model_fields["role"].description is None
    assert MenuItem.model_fields["id"].description is None


def test_responses_declare_their_encoding(anon_client):
    response = anon_client.get("/menu")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json; charset=utf-8"


def test_responses_forbid_content_type_sniffing(anon_client):
    """A declared type only helps if the client is told not to second-guess it."""
    response = anon_client.get("/menu")

    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_markup_in_a_text_field_survives_as_text(chef_client):
    """End to end: what goes in as text comes back as text, not markup."""
    payload = "<img src=x onerror=alert(1)>"
    created = chef_client.put(
        "/menu",
        json={
            "name": payload,
            "price": 9.5,
            "category": "Mains",
            "description": "a & b",
        },
    )
    assert created.status_code in (200, 201)

    listed = chef_client.get("/menu")
    assert listed.status_code == 200

    # The decoded value is byte-for-byte what was submitted...
    names = [item["name"] for item in listed.json()["items"]]
    assert payload in names

    # ...while the raw bytes contain no markup for a sniffing client to find.
    assert "<img" not in listed.text
    assert "\\u003cimg" in listed.text
    assert "&" not in listed.text
