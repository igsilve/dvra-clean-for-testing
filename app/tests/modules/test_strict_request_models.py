"""Every request body must be parsed by a model that rejects unknown fields."""

import ast
import json
import pathlib

import pytest
from db.models import User, UserRole

APP_DIR = pathlib.Path(__file__).resolve().parents[2]
APIS_DIR = APP_DIR / "apis"


def _request_body_models():
    """Models that appear as a route handler's body parameter.

    Found by walking the routers rather than listing names, so a new endpoint
    is covered the day it is added.
    """
    classes = {}
    for path in APP_DIR.rglob("*.py"):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ClassDef):
                classes[node.name] = (path, node)

    found = {}
    for path in APIS_DIR.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if "router." not in " ".join(
                ast.unparse(d) for d in node.decorator_list
            ):
                continue
            for arg in node.args.args + node.args.kwonlyargs:
                if arg.annotation is None:
                    continue
                annotation = ast.unparse(arg.annotation)
                if "Depends" in annotation:
                    continue
                name = annotation.split(".")[-1].split("[")[0]
                if name in classes:
                    found[name] = classes[name]
    return found


def _forbids_extras(path, node, seen=None):
    """True when the class or one of its bases forbids unknown fields."""
    seen = seen or set()
    rendered = ast.unparse(node)
    if 'extra="forbid"' in rendered or "extra='forbid'" in rendered:
        return True

    for base in node.bases:
        base_name = ast.unparse(base).split(".")[-1].split("[")[0]
        if base_name in seen:
            continue
        seen.add(base_name)
        if base_name in ("StrictModel",):
            return True
        for candidate in APP_DIR.rglob("*.py"):
            if "__pycache__" in candidate.parts:
                continue
            for other in ast.walk(ast.parse(candidate.read_text())):
                if isinstance(other, ast.ClassDef) and other.name == base_name:
                    if _forbids_extras(candidate, other, seen):
                        return True
    return False


REQUEST_MODELS = _request_body_models()


def test_request_models_were_discovered():
    assert len(REQUEST_MODELS) >= 8


@pytest.mark.parametrize("name", sorted(REQUEST_MODELS))
def test_every_request_model_forbids_unknown_fields(name):
    path, node = REQUEST_MODELS[name]

    assert _forbids_extras(path, node), f"{name} in {path.name} accepts extras"


def test_no_model_anywhere_allows_extras():
    for path in APP_DIR.rglob("*.py"):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        source = path.read_text()
        assert 'extra="allow"' not in source
        assert "extra='allow'" not in source
        assert "Extra.allow" not in source


@pytest.mark.parametrize("field", ["role", "password", "id", "token_version"])
def test_privileged_fields_are_rejected_on_profile_update(
    test_db, customer_client, field
):
    response = customer_client.patch(
        "/profile", content=json.dumps({"first_name": "Smile", field: "Chef"})
    )

    assert response.status_code == 422


def test_role_cannot_be_escalated_through_the_profile_body(test_db, customer_client):
    customer_client.patch("/profile", content=json.dumps({"role": "Chef"}))

    caller = test_db.query(User).filter(User.username == "customer").one()
    assert caller.role is UserRole.CUSTOMER
