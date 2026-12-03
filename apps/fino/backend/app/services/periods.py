"""الفترات المحاسبية: إنشاء تلقائي شهري، تحقق الإغلاق، ومنع الترحيل في فترة مغلقة."""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import FinoError
from app.models.accounting import Period, PeriodStatus


class PeriodError(FinoError):
    """خطأ متعلق بالفترة المحاسبية."""


def _month_bounds(target: date) -> tuple[date, date]:
    start = target.replace(day=1)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1, day=1)
    else:
        end = start.replace(month=start.month + 1, day=1)
    return start, date.fromordinal(end.toordinal() - 1)


def find_period(db: Session, target: date) -> Period | None:
    return db.scalar(
        select(Period).where(Period.start_date <= target).where(Period.end_date >= target)
    )


def ensure_period(db: Session, target: date) -> Period:
    """إرجاع الفترة التي تحتوي التاريخ، أو إنشاؤها شهريًا عند الحاجة."""
    period = find_period(db, target)
    if period is not None:
        return period
    start, end = _month_bounds(target)
    code = start.strftime("%Y-%m")
    period = Period(code=code, name=start.strftime("%B %Y"), start_date=start, end_date=end)
    db.add(period)
    db.flush()
    return period


def assert_period_open(db: Session, target: date) -> Period:
    """التأكد من أن التاريخ يقع في فترة مفتوحة، وإلا رمي خطأ."""
    period = ensure_period(db, target)
    if period.status == PeriodStatus.CLOSED:
        raise PeriodError(
            f"الفترة المحاسبية {period.code} ({period.name}) مغلقة — لا يمكن التسجيل بتاريخ {target}"
        )
    return period


def close_period(db: Session, period_id: int, user_id: int | None) -> Period:
    period = db.get(Period, period_id)
    if period is None:
        raise PeriodError("الفترة غير موجودة")
    if period.status == PeriodStatus.CLOSED:
        raise PeriodError("الفترة مغلقة بالفعل")
    period.status = PeriodStatus.CLOSED
    period.closed_at = datetime.now(UTC)
    period.closed_by_id = user_id
    return period


def reopen_period(db: Session, period_id: int, user_id: int | None) -> Period:
    period = db.get(Period, period_id)
    if period is None:
        raise PeriodError("الفترة غير موجودة")
    period.status = PeriodStatus.OPEN
    period.closed_at = None
    period.closed_by_id = user_id
    return period
