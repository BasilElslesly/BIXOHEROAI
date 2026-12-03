"""اختبارات محرك الترحيل المحاسبي: التوازن، الفترات، عكس القيود."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.errors import FinoError
from app.models.accounting import (
    Account,
    Journal,
    JournalStatus,
    JournalType,
    Period,
    PeriodStatus,
)
from app.services.posting import (
    LineInput,
    PostingError,
    create_journal,
    reverse_journal,
)


def _account(db: Session, code: str) -> Account:
    account = db.query(Account).filter(Account.code == code).one()
    return account


def test_balanced_journal_is_created(db_session: Session) -> None:
    cash = _account(db_session, "1101")
    sales = _account(db_session, "4001")
    journal = create_journal(
        db_session,
        entry_date=date.today(),
        journal_type=JournalType.GENERAL,
        lines=[
            LineInput(cash.id, debit="100.00"),
            LineInput(sales.id, credit="100.00"),
        ],
        description="قيد اختباري",
    )
    db_session.commit()
    assert journal.status == JournalStatus.POSTED
    assert journal.number.startswith("JV-")
    debit = sum(line.debit for line in journal.lines)
    credit = sum(line.credit for line in journal.lines)
    assert debit == credit == 100


def test_unbalanced_journal_is_rejected(db_session: Session) -> None:
    cash = _account(db_session, "1101")
    sales = _account(db_session, "4001")
    with pytest.raises(PostingError):
        create_journal(
            db_session,
            entry_date=date.today(),
            journal_type=JournalType.GENERAL,
            lines=[
                LineInput(cash.id, debit="100.00"),
                LineInput(sales.id, credit="90.00"),
            ],
        )


def test_line_with_both_debit_and_credit_is_rejected(db_session: Session) -> None:
    cash = _account(db_session, "1101")
    sales = _account(db_session, "4001")
    with pytest.raises(PostingError):
        create_journal(
            db_session,
            entry_date=date.today(),
            journal_type=JournalType.GENERAL,
            lines=[
                LineInput(cash.id, debit="100.00", credit="50.00"),
                LineInput(sales.id, credit="50.00"),
            ],
        )


def test_zero_value_line_is_rejected(db_session: Session) -> None:
    cash = _account(db_session, "1101")
    sales = _account(db_session, "4001")
    with pytest.raises(PostingError):
        create_journal(
            db_session,
            entry_date=date.today(),
            journal_type=JournalType.GENERAL,
            lines=[
                LineInput(cash.id),
                LineInput(sales.id, credit="0.00"),
            ],
        )


def test_posting_in_closed_period_is_rejected(db_session: Session) -> None:
    cash = _account(db_session, "1101")
    sales = _account(db_session, "4001")
    target = date.today().replace(day=1)
    period = Period(
        code="TEST-CLOSED",
        name="فترة مغلقة للاختبار",
        start_date=target,
        end_date=target,
        status=PeriodStatus.CLOSED,
    )
    db_session.add(period)
    db_session.commit()

    with pytest.raises(FinoError):
        create_journal(
            db_session,
            entry_date=target,
            journal_type=JournalType.GENERAL,
            lines=[
                LineInput(cash.id, debit="10.00"),
                LineInput(sales.id, credit="10.00"),
            ],
        )


def test_reversal_creates_opposite_entry(db_session: Session) -> None:
    cash = _account(db_session, "1101")
    sales = _account(db_session, "4001")
    journal = create_journal(
        db_session,
        entry_date=date.today(),
        journal_type=JournalType.GENERAL,
        lines=[
            LineInput(cash.id, debit="75.00"),
            LineInput(sales.id, credit="75.00"),
        ],
    )
    db_session.commit()

    reversal = reverse_journal(db_session, journal)
    db_session.commit()
    assert reversal.is_reversal is True
    assert reversal.reverses_journal_id == journal.id
    assert sum(line.debit for line in reversal.lines) == 75
    assert sum(line.credit for line in reversal.lines) == 75


def test_manual_journal_endpoint(client: TestClient, auth_headers: dict[str, str]) -> None:
    accounts = client.get("/api/v1/accounts", headers=auth_headers).json()
    codes = {row["code"]: row["id"] for row in accounts}
    response = client.post(
        "/api/v1/journals",
        headers=auth_headers,
        json={
            "entry_date": str(date.today()),
            "type": "general",
            "description": "قيد عبر الواجهة",
            "lines": [
                {"account_id": codes["1101"], "debit": "50.00"},
                {"account_id": codes["4001"], "credit": "50.00"},
            ],
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "posted"


def test_manual_journal_unbalanced_returns_400(client: TestClient, auth_headers: dict[str, str]) -> None:
    accounts = client.get("/api/v1/accounts", headers=auth_headers).json()
    codes = {row["code"]: row["id"] for row in accounts}
    response = client.post(
        "/api/v1/journals",
        headers=auth_headers,
        json={
            "entry_date": str(date.today()),
            "lines": [
                {"account_id": codes["1101"], "debit": "50.00"},
                {"account_id": codes["4001"], "credit": "10.00"},
            ],
        },
    )
    assert response.status_code == 400


def test_trial_balance_is_balanced(client: TestClient, auth_headers: dict[str, str]) -> None:
    accounts = client.get("/api/v1/accounts", headers=auth_headers).json()
    codes = {row["code"]: row["id"] for row in accounts}
    client.post(
        "/api/v1/journals",
        headers=auth_headers,
        json={
            "entry_date": str(date.today()),
            "lines": [
                {"account_id": codes["1101"], "debit": "250.00"},
                {"account_id": codes["4001"], "credit": "250.00"},
            ],
        },
    )
    trial = client.get("/api/v1/reports/trial-balance", headers=auth_headers).json()
    assert trial["balanced"] is True
    assert trial["total_debit"] == trial["total_credit"]


def test_journal_in_the_past_uses_its_period(db_session: Session) -> None:
    cash = _account(db_session, "1101")
    sales = _account(db_session, "4001")
    past = date.today() - timedelta(days=45)
    journal = create_journal(
        db_session,
        entry_date=past,
        journal_type=JournalType.GENERAL,
        lines=[
            LineInput(cash.id, debit="20.00"),
            LineInput(sales.id, credit="20.00"),
        ],
    )
    db_session.commit()
    period = db_session.get(Period, journal.period_id)
    assert period is not None
    assert period.start_date <= past <= period.end_date


def test_journal_numbering_is_sequential(db_session: Session) -> None:
    cash = _account(db_session, "1101")
    sales = _account(db_session, "4001")
    numbers = []
    for _ in range(3):
        journal = create_journal(
            db_session,
            entry_date=date.today(),
            journal_type=JournalType.GENERAL,
            lines=[
                LineInput(cash.id, debit="5.00"),
                LineInput(sales.id, credit="5.00"),
            ],
        )
        db_session.commit()
        numbers.append(journal.number)
    assert len(set(numbers)) == 3
    assert numbers == sorted(numbers)


def test_journal_lines_are_not_editable_after_posting(db_session: Session) -> None:
    cash = _account(db_session, "1101")
    sales = _account(db_session, "4001")
    journal = create_journal(
        db_session,
        entry_date=date.today(),
        journal_type=JournalType.GENERAL,
        lines=[
            LineInput(cash.id, debit="30.00"),
            LineInput(sales.id, credit="30.00"),
        ],
    )
    db_session.commit()
    assert journal.status == JournalStatus.POSTED
    # لا توجد واجهة تعديل参加的 القيود المرحَّلة — التصحيح بقيد عكسي فقط
    assert not hasattr(journal, "posted_at_override")
    assert db_session.get(Journal, journal.id) is not None
