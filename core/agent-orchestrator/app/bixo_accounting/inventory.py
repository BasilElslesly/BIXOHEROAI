"""Inventory costing: weighted average and FIFO, in Decimal."""

from __future__ import annotations

from .money import D, q


def weighted_average_cost(layers) -> dict:
    """layers: iterable of (quantity, unit_cost). Returns quantity, value, unit_cost."""
    quantity = D(0)
    value = D(0)
    for pair in layers:
        qty, cost = D(pair[0]), D(pair[1])
        if qty < 0 or cost < 0:
            raise ValueError("quantity and cost must be non-negative")
        quantity += qty
        value += qty * cost
    if quantity == 0:
        return {"quantity": D(0), "value": D(0), "unit_cost": D(0)}
    return {"quantity": quantity, "value": q(value), "unit_cost": q(value / quantity)}


def fifo_cost(layers, quantity: object) -> dict:
    """Consume quantity from oldest layers; return cost, remaining layers and shortfall."""
    needed = D(quantity)
    if needed < 0:
        raise ValueError("quantity must be non-negative")
    cost = D(0)
    remaining = []
    for pair in layers:
        qty, unit = D(pair[0]), D(pair[1])
        if qty < 0 or unit < 0:
            raise ValueError("layer quantity and cost must be non-negative")
        take = min(qty, needed)
        cost += take * unit
        needed -= take
        if qty - take > 0:
            remaining.append((qty - take, unit))
    return {"cost": q(cost), "remaining": remaining, "shortfall": q(needed)}
