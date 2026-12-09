"""Data changes are recorded with enough metadata to reconstruct them."""

import io
import json
import logging
import re

import pytest
from audit import REDACTED, actor_id_var
from db.audit_trail import db_log
from db.models import MenuItem, User, UserRole
from db.session import engine


@pytest.fixture
def records():
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)

    from audit import JsonFormatter

    handler.setFormatter(JsonFormatter())
    db_log.addHandler(handler)
    db_log.setLevel(logging.INFO)
    try:
        yield _Records(buffer)
    finally:
        db_log.removeHandler(handler)


class _Records:
    def __init__(self, buffer):
        self._buffer = buffer

    def all(self):
        parsed = []
        for line in self._buffer.getvalue().splitlines():
            if line.strip().startswith("{"):
                parsed.append(json.loads(line))
        return parsed

    def of(self, event):
        return [record for record in self.all() if record["event"] == event]

    def raw(self):
        return self._buffer.getvalue()

    def clear(self):
        self._buffer.seek(0)
        self._buffer.truncate(0)


def _user(**overrides):
    fields = {
        "username": "audited_user",
        "password": "hashed-secret-value",
        "first_name": "Audited",
        "last_name": "User",
        "phone_number": "5551234567",
        "role": UserRole.CUSTOMER,
    }
    fields.update(overrides)
    return User(**fields)


def test_an_insert_is_recorded_with_its_entity(test_db, records):
    test_db.add(MenuItem(name="Soup", price=4.5, category="Starters"))
    test_db.commit()

    changes = records.of("entity_changed")
    assert changes, records.all()
    assert changes[-1]["operation"] == "insert"
    assert changes[-1]["entity"] == "menu_items"


def test_an_update_records_the_previous_value(test_db, records):
    """The point of auditing before the flush: afterwards the prior value is
    gone and the record could only say what the row is now."""
    test_db.add(MenuItem(name="Soup", price=4.5, category="Starters"))
    test_db.commit()
    records.clear()

    # As a handler does it: read the row, then change it.
    item = test_db.query(MenuItem).filter(MenuItem.name == "Soup").one()
    item.price = 9.0
    test_db.commit()

    updates = [r for r in records.of("entity_changed") if r["operation"] == "update"]
    assert updates, records.all()
    assert updates[-1]["fields"]["price"] == {"old": 4.5, "new": 9.0}


def test_an_unread_prior_value_is_reported_as_such(test_db, records):
    """Writing an expired attribute without reading it leaves nothing to
    report, and None would read as "was null"."""
    item = MenuItem(name="Stew", price=4.5, category="Starters")
    test_db.add(item)
    test_db.commit()
    records.clear()

    item.price = 9.0  # expired by the commit above, set without a read
    test_db.commit()

    updates = [r for r in records.of("entity_changed") if r["operation"] == "update"]
    assert updates, records.all()
    assert updates[-1]["fields"]["price"] == {"old": "<not loaded>", "new": 9.0}


def test_a_delete_is_recorded(test_db, records):
    item = MenuItem(name="Soup", price=4.5, category="Starters")
    test_db.add(item)
    test_db.commit()
    records.clear()

    test_db.delete(item)
    test_db.commit()

    deletes = [r for r in records.of("entity_changed") if r["operation"] == "delete"]
    assert deletes, records.all()
    assert deletes[-1]["entity"] == "menu_items"


def test_a_record_names_the_actor(test_db, records):
    token = actor_id_var.set(4242)
    try:
        test_db.add(MenuItem(name="Soup", price=4.5, category="Starters"))
        test_db.commit()
    finally:
        actor_id_var.reset(token)

    assert records.of("entity_changed")[-1]["actor_id"] == 4242


def test_an_unattributed_change_is_recorded_as_such(test_db, records):
    """Startup seeding and migrations have no actor, and being able to see
    that a change had none is more useful than omitting the field."""
    test_db.add(MenuItem(name="Soup", price=4.5, category="Starters"))
    test_db.commit()

    assert records.of("entity_changed")[-1]["actor_id"] is None


def test_a_record_carries_a_timestamp(test_db, records):
    test_db.add(MenuItem(name="Soup", price=4.5, category="Starters"))
    test_db.commit()

    assert re.match(r"\d{4}-\d{2}-\d{2}T", records.of("entity_changed")[-1]["ts"])


def test_a_password_column_is_never_copied_into_a_record(test_db, records):
    """The users table has a password column, and a log is a copy of the
    database with weaker access control."""
    test_db.add(_user())
    test_db.commit()

    assert "hashed-secret-value" not in records.raw()
    changes = records.of("entity_changed")
    assert changes[-1]["fields"]["password"] == REDACTED


def test_a_password_change_is_still_visible_as_a_change(test_db, records):
    """Redacting the values must not hide that the column was written."""
    user = _user()
    test_db.add(user)
    test_db.commit()
    records.clear()

    user = test_db.query(User).filter(User.username == "audited_user").one()
    user.password = "a-different-hash"
    test_db.commit()

    updates = [r for r in records.of("entity_changed") if r["operation"] == "update"]
    assert updates, records.all()
    assert updates[-1]["fields"]["password"] == REDACTED
    assert "a-different-hash" not in records.raw()


def test_an_opaque_column_is_summarised_not_copied(test_db, records):
    """A base64 image would otherwise be megabytes of log per edit."""
    test_db.add(
        MenuItem(
            name="Soup",
            price=4.5,
            category="Starters",
            image_base64="A" * 5000,
        )
    )
    test_db.commit()

    assert "A" * 500 not in records.raw()
    assert records.of("entity_changed")[-1]["fields"]["image_base64"]["new"] == (
        "<5000 bytes>"
    )


def test_an_unchanged_row_produces_no_update_record(test_db, records):
    """Otherwise every read-then-commit would fill the log with noise."""
    item = MenuItem(name="Soup", price=4.5, category="Starters")
    test_db.add(item)
    test_db.commit()
    records.clear()

    test_db.commit()

    assert [r for r in records.of("entity_changed") if r["operation"] == "update"] == []


def test_echo_is_disabled_on_the_engine():
    """echo writes bound parameters, which on this schema means personal data
    and password hashes, into the application log."""
    assert engine.echo is False


def test_a_raw_statement_reports_itself(test_db, records):
    """A raw UPDATE never reaches the flush hook, so run_query audits its own."""
    from db.query_guard import UPDATE, run_query

    chef = _user(username="auditing_chef", role=UserRole.CHEF)
    test_db.add(chef)
    test_db.commit()
    records.clear()

    item = MenuItem(name="Soup", price=4.5, category="Starters")
    test_db.add(item)
    test_db.commit()
    records.clear()

    run_query(
        test_db,
        chef,
        table="menu_items",
        operation=UPDATE,
        statement="UPDATE menu_items SET price = :price WHERE id = :item_id",
        params={"price": 7.0, "item_id": item.id},
    )

    statements = records.of("statement_executed")
    assert statements, records.all()
    assert statements[-1]["entity"] == "menu_items"
    assert statements[-1]["operation"] == UPDATE


def test_a_raw_statements_parameters_are_scrubbed(records):
    """Bound parameters are the values themselves, so they are the one part
    of a raw statement that must not be copied verbatim."""
    from db.audit_trail import record_statement

    record_statement(
        "UPDATE",
        "users",
        {"password": "leaked-hash-value", "user_id": 7},
    )

    assert "leaked-hash-value" not in records.raw()
    recorded = records.of("statement_executed")[-1]
    assert recorded["params"]["password"] == REDACTED
    assert recorded["params"]["user_id"] == 7


def test_a_database_error_is_logged_without_its_parameters(test_db, records):
    """An error message quotes the offending value back, which is how
    personal data ends up in an error log."""
    from sqlalchemy import text
    from sqlalchemy.exc import SQLAlchemyError

    with pytest.raises(SQLAlchemyError):
        test_db.execute(
            text("SELECT * FROM no_such_table WHERE secret = :secret"),
            {"secret": "leaked-parameter-value"},
        )

    errors = records.of("db_error")
    assert errors, records.all()
    assert "leaked-parameter-value" not in records.raw()
    assert "no_such_table" not in records.raw()
