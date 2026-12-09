"""Audit records for data changes, derived rather than hand-placed.

The obvious way to do this is to call an audit helper next to each write.
There are nineteen write sites in this API, and the write that matters in an
investigation is the one somebody forgot to annotate - so the records are
taken from SQLAlchemy's own view of what is about to change, and from the
single function that issues raw statements.

Values are reported as changed-or-not rather than before-and-after for any
field whose name is sensitive, because the users table has a password column
and a log is a copy of it with weaker access control.
"""

import logging

from audit import current_actor_id, is_sensitive, scrub
from sqlalchemy import event, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, attributes
from sqlalchemy.orm.base import PASSIVE_OFF

db_log = logging.getLogger("audit.db")

# Columns too large or too noisy to copy into every record. The change is
# still reported; only the values are withheld.
OPAQUE_COLUMNS = frozenset({"image_base64"})


# Reported for a sensitive column instead of its values. The formatter
# redacts anything under a sensitive key, so this never reaches a record
# either - the column appearing at all is what carries the information that
# it was written.
CHANGED = "changed"

# Reported when a row's prior value was not held in the session.
NOT_LOADED = "<not loaded>"


def _value(column: str, value):
    if column in OPAQUE_COLUMNS:
        return f"<{len(value) if value is not None else 0} bytes>"
    return scrub(value)


def _changed_fields(instance):
    """The columns this flush will actually write, with their prior values.

    SQLAlchemy records the loaded value alongside the pending one, which is
    what makes "what was it before" answerable at all - by the time the
    commit lands, that information is gone.
    """
    state = inspect(instance)
    changes = {}
    for attribute in state.attrs:
        column = attribute.key
        # PASSIVE_OFF loads the prior value for an attribute expired by the
        # last commit. It costs a query, and there is no way to report what a
        # value was without having fetched it.
        history = attributes.get_history(instance, column, passive=PASSIVE_OFF)
        if not history.has_changes():
            continue

        if is_sensitive(column):
            changes[column] = CHANGED
            continue

        current = history.added[0] if history.added else None
        if history.deleted:
            previous = _value(column, history.deleted[0])
        elif state.persistent:
            # The row existed, but the prior value was not in the session to
            # be captured - the attribute was expired and written without
            # being read. Said outright rather than reported as None, which
            # is indistinguishable from "was null".
            previous = NOT_LOADED
        else:
            previous = None
        changes[column] = {"old": previous, "new": _value(column, current)}
    return changes


def _entity_id(instance):
    identity = inspect(instance).identity
    if identity is None:
        return None
    return identity[0] if len(identity) == 1 else list(identity)


def _emit(operation: str, instance, fields=None):
    db_log.info(
        "entity_changed",
        extra={
            "operation": operation,
            "entity": instance.__tablename__,
            "entity_id": _entity_id(instance),
            "fields": fields or {},
            # None when the change came from startup seeding or a migration,
            # which is itself worth being able to see.
            "actor_id": current_actor_id(),
        },
    )


def _audit_flush(session, flush_context, instances):
    # Before the flush, not after: afterwards the prior values have been
    # overwritten and the record could only say what the row is now.
    for instance in session.new:
        _emit("insert", instance, _changed_fields(instance))
    for instance in session.dirty:
        fields = _changed_fields(instance)
        if fields:
            _emit("update", instance, fields)
    for instance in session.deleted:
        _emit("delete", instance)


def register() -> None:
    """Instrument every ORM session to audit its mutations.

    Listening on Session itself rather than on one factory: a session built
    anywhere else - a script, a fixture, a background job - writes to the
    same tables, and an unaudited write is the one this task exists for.
    """
    if event.contains(Session, "before_flush", _audit_flush):
        return
    event.listen(Session, "before_flush", _audit_flush)


def _audit_error(context):
    original = context.original_exception
    db_log.error(
        "db_error",
        extra={
            "error": type(original).__name__,
            # The driver's code, not its message, and not the statement: a
            # message quotes the offending value back, which is how personal
            # data ends up in an error log.
            "sqlstate": getattr(original, "pgcode", None)
            or getattr(original, "sqlstate", None),
        },
    )


def register_engine() -> None:
    """Report database errors on every engine, for the same reason as above."""
    if event.contains(Engine, "handle_error", _audit_error):
        return
    event.listen(Engine, "handle_error", _audit_error)


def record_statement(operation: str, table: str, params=None) -> None:
    """Audit a raw statement issued through db.query_guard.run_query.

    A raw UPDATE never reaches the flush hook above, so the one function
    allowed to issue raw SQL reports its own writes.
    """
    db_log.info(
        "statement_executed",
        extra={
            "operation": operation,
            "entity": table,
            "params": scrub(params or {}),
            "actor_id": current_actor_id(),
        },
    )
