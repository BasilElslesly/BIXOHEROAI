"""VAT and invoice arithmetic with explicit inclusive/exclusive handling."""

from __future__ import annotations

from .money import D, q


def vat_split(amount: object, rate: object, *, inclusive: bool = False) -> dict:
    """Split an amount into net, vat and gross. Rate is a fraction (0.14 = 14%)."""
    value = D(amount)
    ratio = D(rate)
    if value < 0:
        raise ValueError("amount cannot be negative; use a credit note")
    if not D(0) <= ratio <= D(1):
        raise ValueError("rate must be between 0 and 1")
    if inclusive:
        net = q(value / (D(1) + ratio))
        vat = q(value - net)
        gross = q(value)
    else:
        net = q(value)
        vat = q(net * ratio)
        gross = q(net + vat)
    return {"net": net, "vat": vat, "gross": gross}


def invoice_totals(lines, *, inclusive: bool = False) -> dict:
    """Total invoice lines: each line is qty, unit_price, discount(0-1), tax_rate."""
    net = D(0)
    vat = D(0)
    for line in lines:
        quantity = D(line.get("qty", 0))
        price = D(line.get("unit_price", 0))
        discount = D(line.get("discount", 0))
        rate = D(line.get("tax_rate", 0))
        if quantity < 0 or price < 0 or not D(0) <= discount < D(1):
            raise ValueError("invalid invoice line quantity, price or discount")
        split = vat_split(q(quantity * price * (D(1) - discount)), rate, inclusive=inclusive)
        net += split["net"]
        vat += split["vat"]
    return {"net": q(net), "vat": q(vat), "gross": q(net + vat)}
