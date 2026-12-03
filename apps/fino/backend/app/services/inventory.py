"""خدمة المخزون: التكلفة المتحركة (Moving Weighted Average) وربط الحركات بالقيود."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.money import ZERO, round_money, to_decimal
from app.models.party import InventoryMove, InventoryMoveType, Product

QTY_EXPONENT = Decimal("0.001")
COST_EXPONENT = Decimal("0.0001")


class InventoryError(Exception):
    """خطأ في حركة مخزون (كمية غير كافية أو تكلفة غير صالحة)."""


def _quantize_qty(value: Decimal) -> Decimal:
    return value.quantize(QTY_EXPONENT)


def current_stock_value(product: Product) -> Decimal:
    """قيمة المخزون الحالية = الكمية × متوسط التكلفة."""
    return round_money(to_decimal(product.quantity) * to_decimal(product.cost_price))


def receive(
    db: Session,
    product: Product,
    *,
    quantity: Decimal,
    unit_cost: Decimal,
    move_type: InventoryMoveType = InventoryMoveType.PURCHASE,
    move_date: date | None = None,
    reference_type: str | None = None,
    reference_id: int | None = None,
    user_id: int | None = None,
    notes: str | None = None,
) -> InventoryMove:
    """استلام بضاعة: زيادة الكمية وتحديث متوسط التكلفة."""
    qty = _quantize_qty(to_decimal(quantity))
    cost = to_decimal(unit_cost)
    if qty <= 0:
        raise InventoryError("كمية الاستلام يجب أن تكون أكبر من صفر")
    if cost < 0:
        raise InventoryError("تكلفة الوحدة لا يمكن أن تكون سالبة")

    new_qty = _quantize_qty(to_decimal(product.quantity) + qty)
    new_value = current_stock_value(product) + round_money(qty * cost)
    new_average = (new_value / new_qty).quantize(COST_EXPONENT) if new_qty > 0 else ZERO

    move = InventoryMove(
        product_id=product.id,
        move_date=move_date or date.today(),
        move_type=move_type,
        quantity=qty,
        unit_cost=cost.quantize(COST_EXPONENT),
        value=round_money(qty * cost),
        reference_type=reference_type,
        reference_id=reference_id,
        notes=notes,
        created_by_id=user_id,
    )
    db.add(move)
    product.quantity = new_qty
    product.cost_price = new_average
    db.flush()
    return move


def issue(
    db: Session,
    product: Product,
    *,
    quantity: Decimal,
    unit_cost: Decimal | None = None,
    move_type: InventoryMoveType = InventoryMoveType.SALE,
    move_date: date | None = None,
    reference_type: str | None = None,
    reference_id: int | None = None,
    user_id: int | None = None,
    notes: str | None = None,
    allow_negative: bool = False,
) -> InventoryMove:
    """صرف بضاعة: انخفاض الكمية وتكلفة التكلفة المعروضة (Weighted Average)."""
    qty = _quantize_qty(to_decimal(quantity))
    if qty <= 0:
        raise InventoryError("كمية الصرف يجب أن تكون أكبر من صفر")
    if not allow_negative and qty > to_decimal(product.quantity):
        raise InventoryError(
            f"الكمية المتاحة من الصنف {product.sku} ({product.quantity}) أقل من المطلوب ({qty})"
        )

    cost = to_decimal(unit_cost) if unit_cost is not None else to_decimal(product.cost_price)

    move = InventoryMove(
        product_id=product.id,
        move_date=move_date or date.today(),
        move_type=move_type,
        quantity=-qty,
        unit_cost=cost.quantize(COST_EXPONENT),
        value=-round_money(qty * cost),
        reference_type=reference_type,
        reference_id=reference_id,
        notes=notes,
        created_by_id=user_id,
    )
    db.add(move)
    product.quantity = _quantize_qty(to_decimal(product.quantity) - qty)
    db.flush()
    return move


def restore(
    db: Session,
    product: Product,
    *,
    quantity: Decimal,
    unit_cost: Decimal,
    move_type: InventoryMoveType = InventoryMoveType.SALES_RETURN,
    move_date: date | None = None,
    reference_type: str | None = None,
    reference_id: int | None = None,
    user_id: int | None = None,
) -> InventoryMove:
    """إرجاع بضاعة للمخزون بنفس تكلفة الشراء الأصلية."""
    return receive(
        db,
        product,
        quantity=quantity,
        unit_cost=unit_cost,
        move_type=move_type,
        move_date=move_date,
        reference_type=reference_type,
        reference_id=reference_id,
        user_id=user_id,
    )


def revalue_average(db: Session, product: Product) -> Decimal:
    """إعادة احتساب متوسط التكلفة من الحركات (للمراجعة والتسوية)."""
    from sqlalchemy import select

    moves = db.scalars(
        select(InventoryMove).where(InventoryMove.product_id == product.id)
    ).all()
    quantity = ZERO
    value = ZERO
    for move in moves:
        quantity += to_decimal(move.quantity)
        value += to_decimal(move.value)
    average = (value / quantity).quantize(COST_EXPONENT) if quantity > 0 else ZERO
    product.cost_price = average
    db.flush()
    return average


def touch_moves(db: Session, move: InventoryMove, journal_line_id: int | None) -> None:
    """ربط حركة المخزون بسطر القيد بعد الترحيل."""
    move.journal_line_id = journal_line_id
    move.created_at = move.created_at or datetime.now(UTC)
    db.flush()
