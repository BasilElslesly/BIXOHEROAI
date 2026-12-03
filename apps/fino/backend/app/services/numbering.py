"""ترقيم المستندات التسلسلي (Journal / Invoice / Payment)."""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.accounting import Journal
from app.models.party import Invoice, InvoiceType, Payment


def _next_sequence(db: Session, model, column, prefix: str) -> str:
    like = f"{prefix}%"
    current = db.scalar(select(func.max(column)).where(column.like(like)))
    sequence = 1
    if current:
        tail = str(current).rsplit("-", 1)[-1]
        if tail.isdigit():
            sequence = int(tail) + 1
    return f"{prefix}{sequence:05d}"


def next_journal_number(db: Session, entry_date: date | None = None) -> str:
    year = (entry_date or date.today()).year
    return _next_sequence(db, Journal, Journal.number, f"JV-{year}-")


def next_invoice_number(db: Session, invoice_type: InvoiceType, entry_date: date | None = None) -> str:
    prefix_map = {
        InvoiceType.SALES: "INV-S",
        InvoiceType.PURCHASE: "INV-P",
        InvoiceType.SALES_RETURN: "RET-S",
        InvoiceType.PURCHASE_RETURN: "RET-P",
    }
    prefix = prefix_map.get(invoice_type, "INV")
    year = (entry_date or date.today()).year
    return _next_sequence(db, Invoice, Invoice.number, f"{prefix}-{year}-")


def next_payment_number(db: Session, entry_date: date | None = None) -> str:
    year = (entry_date or date.today()).year
    return _next_sequence(db, Payment, Payment.number, f"PAY-{year}-")
