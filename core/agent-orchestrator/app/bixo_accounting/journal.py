"""Double-entry journal validation and trial balance."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date as Date

from .money import D, q


class UnbalancedEntry(ValueError):
    """Raised when debits and credits differ or a line is invalid."""


@dataclass(frozen=True)
class Line:
    account: str
    debit: object = "0"
    credit: object = "0"

    def amounts(self) -> tuple:
        return q(self.debit), q(self.credit)


@dataclass(frozen=True)
class Entry:
    entry_date: Date
    memo: str
    lines: tuple = field(default_factory=tuple)

    def totals(self) -> tuple:
        debit = sum((q(line.debit) for line in self.lines), D(0))
        credit = sum((q(line.credit) for line in self.lines), D(0))
        return q(debit), q(credit)


def validate_entry(entry: Entry) -> None:
    """Reject entries with no lines, negative sides, both sides, or imbalance."""
    if len(entry.lines) < 2:
        raise UnbalancedEntry("entry needs at least two lines")
    for line in entry.lines:
        debit, credit = line.amounts()
        if debit < 0 or credit < 0:
            raise UnbalancedEntry("debit/credit cannot be negative; use the opposite side")
        if debit > 0 and credit > 0:
            raise UnbalancedEntry("a line cannot be both debit and credit")
        if debit == 0 and credit == 0:
            raise UnbalancedEntry("a line must have a debit or a credit")
    debit, credit = entry.totals()
    if debit != credit:
        raise UnbalancedEntry(f"entry is unbalanced: debit={debit} credit={credit}")


def is_balanced(entry: Entry) -> bool:
    try:
        validate_entry(entry)
    except UnbalancedEntry:
        return False
    return True


def trial_balance(entries) -> dict:
    """Return per-account debit, credit and signed balance plus the grand total."""
    totals: dict = defaultdict(lambda: {"debit": D(0), "credit": D(0)})
    for entry in entries:
        validate_entry(entry)
        for line in entry.lines:
            debit, credit = line.amounts()
            bucket = totals[line.account]
            bucket["debit"] += debit
            bucket["credit"] += credit
    result = {}
    debit_total = D(0)
    credit_total = D(0)
    for account, bucket in sorted(totals.items()):
        debit = q(bucket["debit"])
        credit = q(bucket["credit"])
        result[account] = {"debit": debit, "credit": credit, "balance": q(debit - credit)}
        debit_total += debit
        credit_total += credit
    result["__totals__"] = {
        "debit": q(debit_total),
        "credit": q(credit_total),
        "balanced": q(debit_total) == q(credit_total),
    }
    return result
