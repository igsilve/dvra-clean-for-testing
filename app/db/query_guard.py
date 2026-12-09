"""Query-level access control for raw database execution.

A role check at the route only covers the path that happens to run it. Any
statement reaching the database directly is checked here against the caller,
the table and the operation, so a later or internal code path cannot touch a
table its principal has no policy entry for.

The policy is the authority for which tables exist and which operations are
allowed on them; nothing in it is derived from request data.
"""

from __future__ import annotations

from typing import Any, Mapping

from db.audit_trail import record_statement
from db.models import User, UserRole
from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

SELECT = "select"
INSERT = "insert"
UPDATE = "update"
DELETE = "delete"

# (role, table) -> permitted operations. A pair that is absent is denied; the
# lookup never falls back to a default.
QUERY_POLICY: Mapping[tuple[UserRole, str], frozenset[str]] = {
    (UserRole.CUSTOMER, "orders"): frozenset({SELECT, INSERT, UPDATE}),
    (UserRole.CUSTOMER, "order_items"): frozenset({SELECT, INSERT}),
    (UserRole.CUSTOMER, "menu_items"): frozenset({SELECT}),
    (UserRole.CUSTOMER, "discount_coupons"): frozenset({SELECT}),
    (UserRole.EMPLOYEE, "orders"): frozenset({SELECT, UPDATE}),
    (UserRole.EMPLOYEE, "order_items"): frozenset({SELECT}),
    (UserRole.EMPLOYEE, "menu_items"): frozenset({SELECT, INSERT, UPDATE, DELETE}),
    (UserRole.CHEF, "orders"): frozenset({SELECT, UPDATE}),
    (UserRole.CHEF, "order_items"): frozenset({SELECT}),
    (UserRole.CHEF, "menu_items"): frozenset({SELECT, INSERT, UPDATE, DELETE}),
    (UserRole.CHEF, "discount_coupons"): frozenset({SELECT, INSERT, UPDATE, DELETE}),
}


class QueryNotPermitted(HTTPException):
    def __init__(self, detail: str = "Operation not permitted") -> None:
        super().__init__(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def require_query_permission(caller: User, table: str, operation: str) -> None:
    """Deny unless policy names this principal, table and operation."""
    if caller is None:
        raise QueryNotPermitted()

    try:
        role = UserRole(caller.role)
    except ValueError:
        # An unrecognised role is not a reason to proceed.
        raise QueryNotPermitted() from None

    permitted = QUERY_POLICY.get((role, table))
    if permitted is None or operation not in permitted:
        raise QueryNotPermitted()


class StatementNotParameterized(ValueError):
    """Raised when a statement carries a literal instead of a bound parameter."""


def _require_parameterized(statement: str) -> None:
    """Reject any statement that is not a static template.

    This is the one place in the application that accepts SQL text, so it is
    the one place a future caller could hand an f-string. A parameterized
    template never needs a quoted literal or a comment, so their presence
    means a value was built into the SQL rather than bound beside it.
    """
    for marker in ("'", '"', "--", "/*", ";"):
        if marker in statement:
            raise StatementNotParameterized(
                f"statement contains {marker!r}; bind the value as a parameter "
                "instead of writing it into the SQL"
            )


def run_query(
    db: Session,
    caller: User,
    *,
    table: str,
    operation: str,
    statement: str,
    params: dict[str, Any] | None = None,
):
    """Execute ``statement`` only after the policy check passes."""
    require_query_permission(caller, table, operation)
    _require_parameterized(statement)
    # A raw statement bypasses the ORM unit of work, so the flush hook in
    # db/audit_trail.py never sees it; this is the only place it can be
    # issued from, so it reports itself.
    record_statement(operation, table, params)
    return db.execute(text(statement), params or {})
