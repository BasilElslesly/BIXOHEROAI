"""أدوات التعامل مع المبالغ المالية بدقة (Decimal فقط — لا float)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

MONEY_EXPONENT = Decimal("0.01")
ZERO = Decimal("0.00")


def to_decimal(value: object | None) -> Decimal:
    """تحويل أي مدخل إلى Decimal بدقة منزلتين."""
    if value is None:
        return ZERO
    if isinstance(value, Decimal):
        return value.quantize(MONEY_EXPONENT, rounding=ROUND_HALF_UP)
    if isinstance(value, float):
        # float في المدخلات غير مقبول محاسبيًا، لكننا نحوّله بأقل خسارة ممكنة
        return Decimal(str(value)).quantize(MONEY_EXPONENT, rounding=ROUND_HALF_UP)
    return Decimal(str(value)).quantize(MONEY_EXPONENT, rounding=ROUND_HALF_UP)


def round_money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_EXPONENT, rounding=ROUND_HALF_UP)


def line_total(quantity: Decimal, unit_price: Decimal, discount: Decimal = ZERO) -> Decimal:
    """إجمالي السطر بعد الخصم (الخصم مبلغ وليس نسبة)."""
    gross = round_money(to_decimal(quantity) * to_decimal(unit_price))
    return round_money(gross - to_decimal(discount))


def percent_of(amount: Decimal, rate: Decimal) -> Decimal:
    """حساب نسبة مئوية بدقة منزلتين."""
    return round_money(to_decimal(amount) * to_decimal(rate) / Decimal(100))
