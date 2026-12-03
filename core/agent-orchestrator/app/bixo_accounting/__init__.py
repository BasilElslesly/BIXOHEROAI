"""Small, verified double-entry accounting primitives for BIXO-built projects.

Pure functions only: no I/O, no framework, no database. Projects import these
to keep money handling, journal validation, VAT and inventory costing correct,
and ``python -m bixo_accounting.audit`` checks a SQLite ledger for balance.
"""

from .inventory import fifo_cost, weighted_average_cost
from .journal import (
    Entry,
    Line,
    UnbalancedEntry,
    is_balanced,
    trial_balance,
    validate_entry,
)
from .money import D, q, sum_money
from .vat import invoice_totals, vat_split

__all__ = [
    "D",
    "Entry",
    "Line",
    "UnbalancedEntry",
    "fifo_cost",
    "invoice_totals",
    "is_balanced",
    "q",
    "sum_money",
    "trial_balance",
    "validate_entry",
    "vat_split",
    "weighted_average_cost",
]
