import pytest
from db.models import User, UserRole
from db.query_guard import (
    DELETE,
    SELECT,
    UPDATE,
    QueryNotPermitted,
    require_query_permission,
)


def _user(role):
    return User(
        username="someone",
        password="x",
        first_name="Some",
        last_name="One",
        phone_number="5550000",
        role=role,
    )


def test_permitted_operation_passes():
    require_query_permission(_user(UserRole.CUSTOMER), "orders", UPDATE)


def test_operation_outside_the_policy_entry_is_denied():
    """A customer may update their orders but must not delete menu items."""
    with pytest.raises(QueryNotPermitted):
        require_query_permission(_user(UserRole.CUSTOMER), "menu_items", DELETE)


def test_unmapped_table_is_denied_rather_than_defaulted():
    with pytest.raises(QueryNotPermitted):
        require_query_permission(_user(UserRole.CUSTOMER), "users", SELECT)


def test_unknown_role_is_denied():
    with pytest.raises(QueryNotPermitted):
        require_query_permission(_user("Administrator"), "orders", SELECT)


def test_missing_caller_is_denied():
    with pytest.raises(QueryNotPermitted):
        require_query_permission(None, "orders", SELECT)
