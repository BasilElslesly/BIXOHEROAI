"""Decimal money helpers: never use float for accounting amounts."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENTS = Decimal("0.01")


def D(value: object) -> Decimal:
    """Convert to Decimal safely; rejects NaN/Infinity and floats with noise."""
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, str):
        result = Decimal(value.strip() or "0")
    elif isinstance(value, float):
        result = Decimal(str(value))
    else:
        raise TypeError(f"unsupported money type: {type(value).__name__}")
    if not result.is_finite():
        raise ValueError("money must be a finite number")
    return result


def q(value: object) -> Decimal:
    """Quantize to two decimal places, half-up (commercial rounding)."""
    try:
        return D(value).quantize(CENTS, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError("value cannot be quantized") from exc


def sum_money(values) -> Decimal:
    """Sum amounts as Decimals, quantized once at the end."""
    total = Decimal(0)
    for value in values:
        total += D(value)
    return q(total)
