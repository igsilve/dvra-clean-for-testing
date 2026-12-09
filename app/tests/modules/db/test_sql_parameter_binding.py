import ast
import pathlib
import re

import pytest
from db.models import User, UserRole
from db.query_guard import SELECT, StatementNotParameterized, run_query
from sqlalchemy import text

from conftest import FORM_CONTENT_TYPE

APP_DIR = pathlib.Path(__file__).resolve().parents[3]

INJECTION_PAYLOADS = [
    "alice' OR '1'='1",
    "bob'; DROP TABLE users; --",
    "' UNION SELECT password FROM users --",
    "admin'--",
    "x' OR 1=1; UPDATE users SET role='Chef' WHERE username='x",
]


def _customer(test_db):
    user = User(
        username="binding",
        password="x",
        first_name="Binding",
        last_name="",
        phone_number="5558881111",
        role=UserRole.CUSTOMER,
    )
    test_db.add(user)
    test_db.commit()
    return user


@pytest.mark.parametrize("payload", INJECTION_PAYLOADS)
def test_payload_in_a_bound_parameter_is_treated_as_data(test_db, payload):
    """The value reaches the database beside the SQL, never inside it."""
    _customer(test_db)

    rows = run_query(
        test_db,
        _customer_role_holder(test_db),
        table="orders",
        operation=SELECT,
        statement="SELECT id FROM orders WHERE delivery_address = :address",
        params={"address": payload},
    ).fetchall()

    assert rows == []
    # The table the payload tried to drop is still there.
    assert test_db.execute(text("SELECT count(*) FROM users")).scalar() >= 1


def _customer_role_holder(test_db):
    return test_db.query(User).filter(User.username == "binding").one()


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT id FROM orders WHERE delivery_address = 'literal'",
        'SELECT id FROM orders WHERE delivery_address = "literal"',
        "SELECT id FROM orders WHERE id = 1; DROP TABLE orders",
        "SELECT id FROM orders -- comment",
        "SELECT id FROM orders /* comment */",
    ],
)
def test_a_statement_carrying_a_literal_is_rejected(test_db, statement):
    """An f-string handed to the one raw-SQL door fails at the door."""
    _customer(test_db)

    with pytest.raises(StatementNotParameterized):
        run_query(
            test_db,
            _customer_role_holder(test_db),
            table="orders",
            operation=SELECT,
            statement=statement,
        )


def test_an_injected_username_cannot_authenticate(test_db, anon_client):
    """End to end: the ORM binds the value, so the OR never executes."""
    _customer(test_db)

    response = anon_client.post(
        "/token",
        headers=FORM_CONTENT_TYPE,
        data={"username": "binding' OR '1'='1", "password": "anything"},
    )

    assert response.status_code in (400, 401)


def _python_sources():
    return [
        path
        for path in APP_DIR.rglob("*.py")
        if "__pycache__" not in path.parts and "tests" not in path.parts
    ]


def test_no_source_file_builds_sql_by_string_formatting():
    """Catches a reintroduced f-string before it reaches a review."""
    keywords = re.compile(r"(select|insert into|update |delete from)\s", re.IGNORECASE)
    offenders = []

    for path in _python_sources():
        for node in ast.walk(ast.parse(path.read_text())):
            built = isinstance(node, ast.JoinedStr) or (
                isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod))
            )
            if not built:
                continue
            rendered = ast.unparse(node)
            if keywords.search(rendered):
                offenders.append(f"{path.name}: {rendered[:80]}")

    assert offenders == []


def test_no_sql_execution_helper_receives_an_interpolated_string():
    """The specific shape the countermeasure calls out: text(f"...")."""
    import ast

    offenders = []
    for path in _python_sources():
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call):
                continue
            called = ast.unparse(node.func).split(".")[-1]
            if called not in ("text", "execute", "exec_driver_sql", "execute_options"):
                continue
            for arg in node.args:
                if isinstance(arg, (ast.JoinedStr, ast.BinOp)):
                    offenders.append(f"{path.name}: {called}({ast.unparse(arg)[:60]})")

    assert offenders == []


def test_order_status_update_binds_both_values():
    import pathlib

    source = (
        pathlib.Path(__file__).resolve().parents[3]
        / "apis"
        / "orders"
        / "services"
        / "get_order_status.py"
    ).read_text()

    assert "SET status = :status WHERE id = :order_id" in source
    assert "params=" in source
