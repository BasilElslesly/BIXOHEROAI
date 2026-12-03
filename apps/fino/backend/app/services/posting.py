"""محرك الترحيل المحاسبي (Double-Entry) — قلب FINO.

قواعد ثابتة:
- كل قيد متوازن: مجموع المدين = مجموع الدائن.
- لا سطر يحمل مدينًا ودائنًا معًا، ولا سطر بقيمة صفرية.
- القيود المُرحَّلة غير قابلة للتعديل: التصحيح يتم بقيد عكسي فقط.
- لا ترحيل داخل فترة محاسبية مغلقة.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import FinoError
from app.core.money import ZERO, round_money, to_decimal
from app.models.accounting import (
    Account,
    CashFlowCategory,
    Journal,
    JournalLine,
    JournalStatus,
    JournalType,
    Period,
)
from app.services import numbering, periods


class PostingError(FinoError):
    """خطأ في عملية الترحيل (يُترجم إلى 400 في طبقة الـ API)."""


class LineInput:
    """سطر قيد قادم من طبقة الـ API."""

    def __init__(
        self,
        account_id: int,
        debit: Decimal | float | str = ZERO,
        credit: Decimal | float | str = ZERO,
        *,
        partner_id: int | None = None,
        product_id: int | None = None,
        cash_flow_category: CashFlowCategory | None = None,
        description: str | None = None,
    ) -> None:
        self.account_id = account_id
        self.debit = to_decimal(debit)
        self.credit = to_decimal(credit)
        self.partner_id = partner_id
        self.product_id = product_id
        self.cash_flow_category = cash_flow_category
        self.description = description


def _validate_lines(db: Session, lines: Iterable[LineInput]) -> list[LineInput]:
    prepared = list(lines)
    if len(prepared) < 2:
        raise PostingError("القيد يجب أن يحتوي على سطرين على الأقل")

    account_ids = {line.account_id for line in prepared}
    accounts = {acc.id: acc for acc in db.scalars(select(Account).where(Account.id.in_(account_ids))).all()}
    missing = account_ids - set(accounts)
    if missing:
        raise PostingError(f"حسابات غير موجودة: {sorted(missing)}")
    for account in accounts.values():
        if not account.is_postable:
            raise PostingError(f"الحساب {account.code} غير قابل للترحيل")
        if not account.is_active:
            raise PostingError(f"الحساب {account.code} غير نشط")

    total_debit = ZERO
    total_credit = ZERO
    for line in prepared:
        if line.debit < 0 or line.credit < 0:
            raise PostingError("لا يُسمح بمبالغ سالبة في سطور القيد")
        if line.debit > 0 and line.credit > 0:
            raise PostingError("السطر لا يمكن أن يكون مدينًا ودائنًا في آن واحد")
        if line.debit == 0 and line.credit == 0:
            raise PostingError("يوجد سطر بقيمة صفر")
        total_debit += line.debit
        total_credit += line.credit

    if round_money(total_debit) != round_money(total_credit):
        raise PostingError(
            f"القيد غير متوازن: المدين {round_money(total_debit)} مقابل الدائن {round_money(total_credit)}"
        )
    return prepared


def create_journal(
    db: Session,
    *,
    entry_date: date,
    journal_type: JournalType,
    lines: Iterable[LineInput],
    description: str | None = None,
    source: str = "manual",
    reference: str | None = None,
    created_by_id: int | None = None,
    status: JournalStatus = JournalStatus.POSTED,
    reverses_journal_id: int | None = None,
    is_reversal: bool = False,
    _attempts: int = 3,
) -> Journal:
    """إنشاء وترحيل قيد يومي مع كل فحوص السلامة.

    عند تعارض الترقيم مع عملية متزامنة تُعاد المحاولة داخل savepoint
    حتى لا يضيع عمل الفاعل.
    """
    prepared = _validate_lines(db, lines)
    period = periods.assert_period_open(db, entry_date)

    for attempt in range(_attempts):
        number = numbering.next_journal_number(db, entry_date)
        try:
            with db.begin_nested():
                journal = Journal(
                    number=number,
                    type=journal_type,
                    status=status,
                    entry_date=entry_date,
                    period_id=period.id,
                    description=description,
                    source=source,
                    reference=reference,
                    created_by_id=created_by_id,
                    reverses_journal_id=reverses_journal_id,
                    is_reversal=is_reversal,
                )
                db.add(journal)
                db.flush()

                for index, line in enumerate(prepared, start=1):
                    db.add(
                        JournalLine(
                            journal_id=journal.id,
                            line_no=index,
                            account_id=line.account_id,
                            partner_id=line.partner_id,
                            product_id=line.product_id,
                            debit=line.debit,
                            credit=line.credit,
                            cash_flow_category=line.cash_flow_category,
                            description=line.description,
                        )
                    )

                if status == JournalStatus.POSTED:
                    journal.posted_at = datetime.now(UTC)
                db.flush()
            return journal
        except IntegrityError:
            # التراجع إلى نقطة الحفظ (savepoint) يُلغي الإدخال الفاشل فقط،
            # ولا يُبطل عمل الفاعل داخل نفس الجلسة.
            db.expire_all()
            if attempt == _attempts - 1:
                raise PostingError("تعذر تخصيص رقم قيد فريد بعد عدة محاولات") from None
    raise PostingError("تعذر إنشاء القيد")


def create_journal_safe(db: Session, **kwargs: Any) -> Journal:
    """إنشاء قيد مع إعادة محاولة عند تعارض الترقيم المتزامن."""
    for _ in range(3):
        try:
            return create_journal(db, **kwargs)
        except IntegrityError:
            db.rollback()
            raise PostingError("تعارض في ترقيم القيد، أعد المحاولة") from None
    raise PostingError("تعذر إنشاء القيد بعد عدة محاولات")


def post_draft(db: Session, journal: Journal, created_by_id: int | None = None) -> Journal:
    """ترحيل قيد مسودة (مع إعادة التحقق من التوازن والفترة)."""
    if journal.status == JournalStatus.POSTED:
        raise PostingError("القيد مُرحَّل بالفعل")
    lines = [
        LineInput(
            line.account_id,
            line.debit,
            line.credit,
            partner_id=line.partner_id,
            product_id=line.product_id,
            cash_flow_category=line.cash_flow_category,
            description=line.description,
        )
        for line in journal.lines
    ]
    _validate_lines(db, lines)
    period = periods.assert_period_open(db, journal.entry_date)
    journal.period_id = period.id
    journal.status = JournalStatus.POSTED
    journal.posted_at = datetime.now(UTC)
    db.flush()
    return journal


def reverse_journal(
    db: Session,
    journal: Journal,
    *,
    entry_date: date | None = None,
    reason: str | None = None,
    created_by_id: int | None = None,
) -> Journal:
    """إنشاء قيد عكسي لقيد مُرحَّل (لا حذف ولا تعديل للتاريخ)."""
    if journal.status != JournalStatus.POSTED:
        raise PostingError("يمكن عكس القيود المُرحَّلة فقط")
    existing_reversal = db.scalar(
        select(Journal).where(
            Journal.reverses_journal_id == journal.id,
            Journal.status == JournalStatus.POSTED,
        )
    )
    if existing_reversal is not None:
        raise PostingError(
            f"القيد معكوس مسبقًا بالقيد {existing_reversal.number} — لا يجوز التصحيح مرتين"
        )
    reverse_date = entry_date or max(journal.entry_date, date.today())
    lines = [
        LineInput(
            line.account_id,
            debit=line.credit,
            credit=line.debit,
            partner_id=line.partner_id,
            product_id=line.product_id,
            cash_flow_category=line.cash_flow_category,
            description=line.description,
        )
        for line in journal.lines
    ]
    return create_journal(
        db,
        entry_date=reverse_date,
        journal_type=JournalType.ADJUSTMENT,
        lines=lines,
        description=reason or f"قيد عكسي للقيد {journal.number}",
        source="reversal",
        reference=journal.number,
        created_by_id=created_by_id,
        status=JournalStatus.POSTED,
        reverses_journal_id=journal.id,
        is_reversal=True,
    )


def journal_totals(db: Session, journal: Journal) -> tuple[Decimal, Decimal]:
    debit = sum((to_decimal(line.debit) for line in journal.lines), ZERO)
    credit = sum((to_decimal(line.credit) for line in journal.lines), ZERO)
    return round_money(debit), round_money(credit)


def get_period_for(db: Session, entry_date: date) -> Period | None:
    return periods.find_period(db, entry_date)
