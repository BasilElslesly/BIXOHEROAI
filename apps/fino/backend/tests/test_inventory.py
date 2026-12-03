"""اختبارات المخزون والتكلفة المتحركة."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.models.party import InventoryMoveType, Product
from app.services import inventory


def _product(db: Session, sku: str = "SKU-TEST-1") -> Product:
    product = Product(sku=sku, name="صنف اختبار", sale_price=Decimal("100.00"))
    db.add(product)
    db.commit()
    return product


def test_receive_updates_quantity_and_average_cost(db_session: Session) -> None:
    product = _product(db_session)
    inventory.receive(
        db_session, product, quantity=Decimal(10), unit_cost=Decimal("100.00"), move_date=date.today()
    )
    db_session.commit()
    assert product.quantity == Decimal("10.000")
    assert product.cost_price == Decimal("100.0000")

    inventory.receive(
        db_session, product, quantity=Decimal(10), unit_cost=Decimal("120.00"), move_date=date.today()
    )
    db_session.commit()
    # (10×100 + 10×120) / 20 = 110
    assert product.quantity == Decimal("20.000")
    assert product.cost_price == Decimal("110.0000")


def test_issue_uses_moving_average_cost(db_session: Session) -> None:
    product = _product(db_session, "SKU-TEST-2")
    inventory.receive(
        db_session, product, quantity=Decimal(10), unit_cost=Decimal("100.00"), move_date=date.today()
    )
    inventory.receive(
        db_session, product, quantity=Decimal(10), unit_cost=Decimal("120.00"), move_date=date.today()
    )
    db_session.commit()

    move = inventory.issue(
        db_session, product, quantity=Decimal(5), move_date=date.today()
    )
    db_session.commit()
    # 5 × 110 متوسط التكلفة
    assert move.value == Decimal("-550.00")
    assert product.quantity == Decimal("15.000")


def test_issue_beyond_stock_is_rejected(db_session: Session) -> None:
    product = _product(db_session, "SKU-TEST-3")
    inventory.receive(
        db_session, product, quantity=Decimal(2), unit_cost=Decimal("50.00"), move_date=date.today()
    )
    db_session.commit()
    with pytest.raises(inventory.InventoryError):
        inventory.issue(db_session, product, quantity=Decimal(5), move_date=date.today())


def test_return_restores_quantity_at_original_cost(db_session: Session) -> None:
    product = _product(db_session, "SKU-TEST-4")
    inventory.receive(
        db_session, product, quantity=Decimal(4), unit_cost=Decimal("80.00"), move_date=date.today()
    )
    inventory.issue(db_session, product, quantity=Decimal(2), move_date=date.today())
    db_session.commit()
    assert product.quantity == Decimal("2.000")

    inventory.restore(
        db_session,
        product,
        quantity=Decimal(2),
        unit_cost=Decimal("80.00"),
        move_type=InventoryMoveType.SALES_RETURN,
        move_date=date.today(),
    )
    db_session.commit()
    assert product.quantity == Decimal("4.000")
    assert product.cost_price == Decimal("80.0000")


def test_inventory_moves_are_recorded(db_session: Session) -> None:
    product = _product(db_session, "SKU-TEST-5")
    inventory.receive(
        db_session, product, quantity=Decimal(3), unit_cost=Decimal("70.00"), move_date=date.today()
    )
    inventory.issue(db_session, product, quantity=Decimal(1), move_date=date.today())
    db_session.commit()
    assert len(product.moves) == 2
    values = sorted(move.value for move in product.moves)
    assert values == [Decimal("-70.00"), Decimal("210.00")]


def test_stock_valuation_uses_quantity_times_average(db_session: Session) -> None:
    product = _product(db_session, "SKU-TEST-6")
    inventory.receive(
        db_session, product, quantity=Decimal(4), unit_cost=Decimal("25.50"), move_date=date.today()
    )
    db_session.commit()
    assert inventory.current_stock_value(product) == Decimal("102.00")
