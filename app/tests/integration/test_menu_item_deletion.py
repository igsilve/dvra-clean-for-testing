from db.models import MenuItem


def _menu_item(test_db, name="Chicken Burrito"):
    menu_item = MenuItem(
        name=name,
        price=10.99,
        category="",
        description="",
        image_base64="",
    )
    test_db.add(menu_item)
    test_db.commit()
    return menu_item


def test_customer_cannot_delete_a_menu_item(test_db, customer_client):
    """
    DELETE "/menu/{id}" requires a management role.

    Authenticating the caller is not enough: a customer has no privilege to
    remove menu items, and the item must still exist afterwards.
    """

    menu_item = _menu_item(test_db)

    response = customer_client.delete(f"/menu/{menu_item.id}")

    assert response.status_code == 403
    assert test_db.query(MenuItem).filter(MenuItem.id == menu_item.id).first()


def test_chef_can_delete_a_menu_item(test_db, chef_client):
    menu_item = _menu_item(test_db, name="Pollo Asado")

    response = chef_client.delete(f"/menu/{menu_item.id}")

    assert response.status_code == 204
    assert test_db.query(MenuItem).filter(MenuItem.id == menu_item.id).first() is None


def test_service_function_denies_an_unprivileged_caller(test_db):
    """The guard holds for a direct call, not only through the route."""
    from db.models import User, UserRole
    from fastapi import HTTPException

    from apis.menu.utils import delete_menu_item

    menu_item = _menu_item(test_db, name="Tamale")
    customer = User(
        username="direct-caller",
        password="x",
        first_name="Direct",
        last_name="Caller",
        phone_number="5550099",
        role=UserRole.CUSTOMER,
    )

    try:
        delete_menu_item(test_db, menu_item.id, caller=customer)
        raise AssertionError("expected the service function to deny the caller")
    except HTTPException as exc:
        assert exc.status_code == 403
