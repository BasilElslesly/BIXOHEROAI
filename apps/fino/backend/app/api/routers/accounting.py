"""مسارات القيود والفترات والتقارير ولوحة التحكم."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, client_ip, require_accountant, require_admin
from app.models.accounting import Journal, Period
from app.schemas import JournalCreate, JournalRead, PeriodCreate, PeriodRead
from app.services import audit, periods, reports
from app.services.posting import LineInput, PostingError, create_journal

journals_router = APIRouter(prefix="/journals", tags=["القيود اليومية"])
periods_router = APIRouter(prefix="/periods", tags=["الفترات المحاسبية"])
reports_router = APIRouter(prefix="/reports", tags=["التقارير المالية"])
dashboard_router = APIRouter(prefix="/dashboard", tags=["لوحة التحكم"])


@journals_router.get("", response_model=list[JournalRead])
def list_journals(
    db: DbSession,
    _: CurrentUser,
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    journal_type: str | None = Query(default=None),
    source: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[Journal]:
    stmt = select(Journal).order_by(Journal.entry_date.desc(), Journal.id.desc())
    if date_from:
        stmt = stmt.where(Journal.entry_date >= date_from)
    if date_to:
        stmt = stmt.where(Journal.entry_date <= date_to)
    if journal_type:
        stmt = stmt.where(Journal.type == journal_type)
    if source:
        stmt = stmt.where(Journal.source == source)
    stmt = stmt.offset(offset).limit(limit)
    return list(db.scalars(stmt).all())


@journals_router.get("/{journal_id}", response_model=JournalRead)
def get_journal(journal_id: int, db: DbSession, _: CurrentUser) -> Journal:
    journal = db.get(Journal, journal_id)
    if journal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="القيد غير موجود")
    return journal


@journals_router.post("", response_model=JournalRead, status_code=status.HTTP_201_CREATED)
def create_manual_journal(
    payload: JournalCreate,
    request: Request,
    db: DbSession,
    user=Depends(require_accountant),
) -> Journal:
    """إنشاء قيد يدوي متوازن."""
    lines = [
        LineInput(
            line.account_id,
            debit=line.debit,
            credit=line.credit,
            partner_id=line.partner_id,
            product_id=line.product_id,
            cash_flow_category=line.cash_flow_category,
            description=line.description,
        )
        for line in payload.lines
    ]
    try:
        journal = create_journal(
            db,
            entry_date=payload.entry_date,
            journal_type=payload.type,
            lines=lines,
            description=payload.description,
            source="manual",
            created_by_id=user.id,
        )
    except PostingError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    audit.record(
        db,
        action="journal.create",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
        entity_type="journal",
        entity_id=journal.id,
        details={"number": journal.number, "date": str(journal.entry_date)},
    )
    db.commit()
    db.refresh(journal)
    return journal


@journals_router.post("/{journal_id}/reverse", response_model=JournalRead)
def reverse_journal(
    journal_id: int,
    request: Request,
    db: DbSession,
    user=Depends(require_accountant),
) -> Journal:
    """إنشاء قيد عكسي (لا حذف ولا تعديل للقيود السابقة)."""
    from app.services.posting import reverse_journal as _reverse

    journal = db.get(Journal, journal_id)
    if journal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="القيد غير موجود")
    try:
        reversal = _reverse(db, journal, created_by_id=user.id)
    except PostingError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    audit.record(
        db,
        action="journal.reverse",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
        entity_type="journal",
        entity_id=reversal.id,
        details={"reverses": journal.number},
    )
    db.commit()
    db.refresh(reversal)
    return reversal


# ------------------------------------------------------------------ الفترات
@periods_router.get("", response_model=list[PeriodRead])
def list_periods(db: DbSession, _: CurrentUser) -> list[Period]:
    return list(db.scalars(select(Period).order_by(Period.start_date.desc())).all())


@periods_router.post("", response_model=PeriodRead, status_code=status.HTTP_201_CREATED)
def create_period(payload: PeriodCreate, db: DbSession, user=Depends(require_accountant)) -> Period:
    if db.query(Period).filter(Period.code == payload.code).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="رمز الفترة مستخدم بالفعل")
    period = Period(**payload.model_dump())
    db.add(period)
    db.flush()
    audit.record(
        db,
        action="period.create",
        user_id=user.id,
        username=user.username,
        entity_type="period",
        entity_id=period.id,
        details={"code": period.code},
    )
    db.commit()
    db.refresh(period)
    return period


@periods_router.post("/{period_id}/close", response_model=PeriodRead)
def close_period(period_id: int, db: DbSession, user=Depends(require_admin)) -> Period:
    try:
        period = periods.close_period(db, period_id, user.id)
    except periods.PeriodError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    audit.record(
        db,
        action="period.close",
        user_id=user.id,
        username=user.username,
        entity_type="period",
        entity_id=period.id,
    )
    db.commit()
    db.refresh(period)
    return period


@periods_router.post("/{period_id}/reopen", response_model=PeriodRead)
def reopen_period(period_id: int, db: DbSession, user=Depends(require_admin)) -> Period:
    try:
        period = periods.reopen_period(db, period_id, user.id)
    except periods.PeriodError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    audit.record(
        db,
        action="period.reopen",
        user_id=user.id,
        username=user.username,
        entity_type="period",
        entity_id=period.id,
    )
    db.commit()
    db.refresh(period)
    return period


# ------------------------------------------------------------------ التقارير
@reports_router.get("/trial-balance")
def trial_balance(db: DbSession, _: CurrentUser, as_of: date | None = Query(default=None)) -> dict:
    return reports.trial_balance(db, as_of)


@reports_router.get("/balance-sheet")
def balance_sheet(db: DbSession, _: CurrentUser, as_of: date | None = Query(default=None)) -> dict:
    return reports.balance_sheet(db, as_of)


@reports_router.get("/income-statement")
def income_statement(
    db: DbSession,
    _: CurrentUser,
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> dict:
    revenue, expense = reports.income_statement(db, date_from, date_to)
    from app.core.money import round_money

    return {
        "revenue": revenue,
        "expense": expense,
        "gross_result": round_money(revenue["net_revenue"] - expense["net_expense"]),
    }


@reports_router.get("/general-ledger")
def general_ledger(
    db: DbSession,
    _: CurrentUser,
    account_id: int = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> dict:
    try:
        return reports.general_ledger(db, account_id, date_from, date_to)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@reports_router.get("/aging")
def aging(
    db: DbSession,
    _: CurrentUser,
    party_type: str = Query(default="customer", pattern="^(customer|supplier)$"),
    as_of: date | None = Query(default=None),
) -> dict:
    return reports.partner_aging(db, party_type=party_type, as_of=as_of)


@reports_router.get("/inventory-valuation")
def inventory_valuation(db: DbSession, _: CurrentUser) -> dict:
    return reports.inventory_valuation(db)


@reports_router.get("/sales-summary")
def sales_summary(
    db: DbSession,
    _: CurrentUser,
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> dict:
    return reports.sales_summary(db, date_from, date_to)


@reports_router.get("/cash-flow")
def cash_flow(
    db: DbSession,
    _: CurrentUser,
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> dict:
    return reports.cash_flow(db, date_from, date_to)


@reports_router.get("/monthly-trend")
def monthly_trend(db: DbSession, _: CurrentUser, months: int = Query(default=6, ge=1, le=24)) -> list[dict]:
    return reports.monthly_sales_trend(db, months)


@dashboard_router.get("/summary")
def dashboard_summary(db: DbSession, _: CurrentUser) -> dict:
    return reports.dashboard_summary(db)
