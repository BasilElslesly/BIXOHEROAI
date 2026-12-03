"""التقارير المالية: ميزان المراجعة، المركز المالي، قائمة الدخل، كشف الحساب، أعمار الذمم، تقييم المخزون."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.money import ZERO, round_money, to_decimal
from app.models.accounting import (
    Account,
    AccountType,
    Journal,
    JournalLine,
    JournalStatus,
)
from app.models.party import Invoice, InvoiceStatus, InvoiceType, Partner, Product
from app.services import settings_service


def _posted_lines_query(db: Session, start: date | None = None, end: date | None = None):
    stmt = (
        select(JournalLine)
        .join(Journal, Journal.id == JournalLine.journal_id)
        .where(Journal.status == JournalStatus.POSTED)
    )
    if start is not None:
        stmt = stmt.where(Journal.entry_date >= start)
    if end is not None:
        stmt = stmt.where(Journal.entry_date <= end)
    return stmt


def account_balances(
    db: Session, start: date | None = None, end: date | None = None
) -> dict[int, dict[str, Decimal]]:
    """أرصدة كل حساب (مدين/دائن) من القيود المُرحَّلة."""
    balances: dict[int, dict[str, Decimal]] = defaultdict(lambda: {"debit": ZERO, "credit": ZERO})
    for line in db.scalars(_posted_lines_query(db, start, end)).all():
        entry = balances[line.account_id]
        entry["debit"] += to_decimal(line.debit)
        entry["credit"] += to_decimal(line.credit)
    return balances


def trial_balance(db: Session, as_of: date | None = None) -> dict[str, Any]:
    """ميزان المراجعة حتى تاريخ معيّن."""
    balances = account_balances(db, end=as_of)
    accounts = db.scalars(select(Account).order_by(Account.code)).all()
    rows = []
    total_debit = ZERO
    total_credit = ZERO
    for account in accounts:
        entry = balances.get(account.id)
        if not entry:
            continue
        debit = round_money(entry["debit"])
        credit = round_money(entry["credit"])
        if debit == 0 and credit == 0:
            continue
        balance = round_money(debit - credit)
        rows.append(
            {
                "account_id": account.id,
                "code": account.code,
                "name": account.name,
                "type": account.type.value,
                "debit": debit,
                "credit": credit,
                "balance": balance,
            }
        )
        total_debit += debit
        total_credit += credit
    return {
        "as_of": as_of or date.today(),
        "rows": rows,
        "total_debit": round_money(total_debit),
        "total_credit": round_money(total_credit),
        "balanced": round_money(total_debit) == round_money(total_credit),
    }


def balance_sheet(db: Session, as_of: date | None = None) -> dict[str, Any]:
    """المركز المالي (الميزانية العمومية) حتى تاريخ."""
    balances = account_balances(db, end=as_of)
    accounts = {acc.id: acc for acc in db.scalars(select(Account)).all()}

    assets: list[dict[str, Any]] = []
    liabilities: list[dict[str, Any]] = []
    equity: list[dict[str, Any]] = []

    total_assets = ZERO
    total_liabilities = ZERO
    total_equity = ZERO

    for account in accounts.values():
        entry = balances.get(account.id)
        if not entry:
            continue
        debit = round_money(entry["debit"])
        credit = round_money(entry["credit"])
        if account.type == AccountType.ASSET:
            amount = round_money(debit - credit)
            if amount == 0:
                continue
            assets.append({"code": account.code, "name": account.name, "amount": amount})
            total_assets += amount
        elif account.type == AccountType.LIABILITY:
            amount = round_money(credit - debit)
            if amount == 0:
                continue
            liabilities.append({"code": account.code, "name": account.name, "amount": amount})
            total_liabilities += amount
        elif account.type == AccountType.EQUITY:
            amount = round_money(credit - debit)
            if amount == 0:
                continue
            equity.append({"code": account.code, "name": account.name, "amount": amount})
            total_equity += amount

    revenue, expense = income_statement(db, start=None, end=as_of)
    net_income = round_money(revenue["net_revenue"] - expense["net_expense"])
    total_equity = round_money(total_equity + net_income)

    return {
        "as_of": as_of or date.today(),
        "assets": assets,
        "liabilities": liabilities,
        "equity": equity,
        "total_assets": round_money(total_assets),
        "total_liabilities": round_money(total_liabilities),
        "total_equity": total_equity,
        "total_liabilities_and_equity": round_money(total_liabilities + total_equity),
        "balanced": round_money(total_assets) == round_money(total_liabilities + total_equity),
        "net_income": net_income,
    }


def income_statement(
    db: Session, start: date | None = None, end: date | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """قائمة الدخل: الإيرادات والمصروفات وصافي الربح."""
    balances = account_balances(db, start, end)
    accounts = {acc.id: acc for acc in db.scalars(select(Account)).all()}

    revenue_rows: list[dict[str, Any]] = []
    expense_rows: list[dict[str, Any]] = []
    net_revenue = ZERO
    net_expense = ZERO

    for account in accounts.values():
        entry = balances.get(account.id)
        if not entry:
            continue
        debit = round_money(entry["debit"])
        credit = round_money(entry["credit"])
        if account.type == AccountType.REVENUE:
            amount = round_money(credit - debit)
            if amount == 0:
                continue
            revenue_rows.append({"code": account.code, "name": account.name, "amount": amount})
            net_revenue += amount
        elif account.type == AccountType.EXPENSE:
            amount = round_money(debit - credit)
            if amount == 0:
                continue
            expense_rows.append({"code": account.code, "name": account.name, "amount": amount})
            net_expense += amount

    revenue = {
        "rows": revenue_rows,
        "net_revenue": round_money(net_revenue),
        "start": start,
        "end": end,
    }
    expense = {
        "rows": expense_rows,
        "net_expense": round_money(net_expense),
        "start": start,
        "end": end,
    }
    return revenue, expense


def general_ledger(
    db: Session, account_id: int, start: date | None = None, end: date | None = None
) -> dict[str, Any]:
    """كشف حساب مع رصيد متحرك."""
    account = db.get(Account, account_id)
    if account is None:
        raise ValueError("الحساب غير موجود")
    stmt = _posted_lines_query(db, start, end).where(JournalLine.account_id == account_id)
    stmt = stmt.order_by(Journal.entry_date, Journal.number, JournalLine.line_no)

    running = ZERO
    rows: list[dict[str, Any]] = []
    total_debit = ZERO
    total_credit = ZERO
    for line in db.scalars(stmt).all():
        debit = to_decimal(line.debit)
        credit = to_decimal(line.credit)
        running = round_money(running + debit - credit)
        total_debit += debit
        total_credit += credit
        journal = line.journal
        rows.append(
            {
                "date": journal.entry_date,
                "journal_number": journal.number,
                "journal_type": journal.type.value,
                "description": line.description or journal.description,
                "debit": debit,
                "credit": credit,
                "balance": running,
                "partner_id": line.partner_id,
            }
        )
    return {
        "account": {"id": account.id, "code": account.code, "name": account.name, "type": account.type.value},
        "rows": rows,
        "total_debit": round_money(total_debit),
        "total_credit": round_money(total_credit),
        "closing_balance": running,
        "start": start,
        "end": end,
    }


def _aging_buckets(due: date | None, reference: date) -> str:
    if due is None:
        return "غير محدد"
    days = (reference - due).days
    if days <= 0:
        return "غير مستحق"
    if days <= 30:
        return "1-30 يوم"
    if days <= 60:
        return "31-60 يوم"
    if days <= 90:
        return "61-90 يوم"
    return "أكثر من 90 يوم"


BUCKET_ORDER = ["غير مستحق", "1-30 يوم", "31-60 يوم", "61-90 يوم", "أكثر من 90 يوم", "غير محدد"]


def partner_aging(
    db: Session, *, party_type: str = "customer", as_of: date | None = None
) -> dict[str, Any]:
    """أعمار الذمم (العملاء) أو الدائنون (الموردون) من الفواتير غير المسددة."""
    reference = as_of or date.today()
    if party_type == "customer":
        mapping_key = "account.receivable"
        invoice_types = {InvoiceType.SALES, InvoiceType.SALES_RETURN}
    else:
        mapping_key = "account.payable"
        invoice_types = {InvoiceType.PURCHASE, InvoiceType.PURCHASE_RETURN}

    mapping = settings_service.get_mapping(db)
    receivable_account = db.query(Account).filter(Account.code == mapping[mapping_key]).first()

    invoices = db.scalars(
        select(Invoice).where(Invoice.status == InvoiceStatus.POSTED)
    ).all()

    per_partner: dict[int, dict[str, Any]] = {}
    totals = {bucket: ZERO for bucket in BUCKET_ORDER}

    for invoice in invoices:
        if invoice.type not in invoice_types or invoice.partner_id is None:
            continue
        outstanding = round_money(to_decimal(invoice.total) - to_decimal(invoice.paid_total))
        if outstanding == 0:
            continue
        partner = db.get(Partner, invoice.partner_id)
        bucket = _aging_buckets(invoice.due_date, reference)
        entry = per_partner.setdefault(
            invoice.partner_id,
            {
                "partner_id": invoice.partner_id,
                "partner_name": partner.name if partner else invoice.partner_name or "",
                "total": ZERO,
                "buckets": {key: ZERO for key in BUCKET_ORDER},
            },
        )
        entry["total"] = round_money(entry["total"] + outstanding)
        entry["buckets"][bucket] = round_money(entry["buckets"][bucket] + outstanding)
        totals[bucket] = round_money(totals[bucket] + outstanding)

    rows = sorted(per_partner.values(), key=lambda item: item["total"], reverse=True)
    return {
        "as_of": reference,
        "party_type": party_type,
        "account_code": receivable_account.code if receivable_account else None,
        "rows": rows,
        "totals": totals,
        "grand_total": round_money(sum(totals.values(), ZERO)),
    }


def inventory_valuation(db: Session) -> dict[str, Any]:
    """تقييم المخزون بالتكلفة المتحركة."""
    products = db.scalars(select(Product).where(Product.is_active.is_(True)).order_by(Product.sku)).all()
    rows = []
    total_value = ZERO
    total_quantity = ZERO
    for product in products:
        value = round_money(to_decimal(product.quantity) * to_decimal(product.cost_price))
        if product.is_service:
            continue
        rows.append(
            {
                "product_id": product.id,
                "sku": product.sku,
                "name": product.name,
                "unit": product.unit,
                "quantity": to_decimal(product.quantity),
                "average_cost": to_decimal(product.cost_price),
                "value": value,
            }
        )
        total_value += value
        total_quantity += to_decimal(product.quantity)
    return {
        "rows": rows,
        "total_value": round_money(total_value),
        "total_quantity": total_quantity,
    }


def sales_summary(db: Session, start: date | None = None, end: date | None = None) -> dict[str, Any]:
    """ملخص المبيعات: عدد الفواتير، الإجماليات، الضريبة، وتكلفة البضاعة المباعة."""
    invoices = db.scalars(
        select(Invoice).where(Invoice.status == InvoiceStatus.POSTED)
    ).all()
    selected = [
        inv
        for inv in invoices
        if inv.type in {InvoiceType.SALES, InvoiceType.SALES_RETURN}
        and (start is None or inv.invoice_date >= start)
        and (end is None or inv.invoice_date <= end)
    ]
    total_sales = ZERO
    total_returns = ZERO
    for inv in selected:
        if inv.type == InvoiceType.SALES:
            total_sales += to_decimal(inv.total)
        else:
            total_returns += to_decimal(inv.total)

    _revenue, expense = income_statement(db, start, end)
    cogs = ZERO
    for row in expense["rows"]:
        if row["code"] == settings_service.get_mapping(db)["account.cogs"]:
            cogs = row["amount"]
    gross_profit = round_money(total_sales - total_returns - cogs)
    return {
        "start": start,
        "end": end,
        "invoice_count": len(selected),
        "total_sales": round_money(total_sales),
        "total_returns": round_money(total_returns),
        "cogs": cogs,
        "gross_profit": gross_profit,
    }


def dashboard_summary(db: Session) -> dict[str, Any]:
    """ملخص لوحة التحكم."""
    today = date.today()
    month_start = today.replace(day=1)
    sales = sales_summary(db, month_start, today)
    trial = trial_balance(db)
    mapping = settings_service.get_mapping(db)
    cash_codes = [mapping["account.cash"], mapping["account.bank"]]
    cash_accounts = db.scalars(select(Account).where(Account.code.in_(cash_codes))).all()
    balances = account_balances(db)
    cash_balance = ZERO
    for account in cash_accounts:
        entry = balances.get(account.id)
        if entry:
            cash_balance += to_decimal(entry["debit"]) - to_decimal(entry["credit"])
    low_stock = db.scalars(
        select(Product).where(Product.is_active.is_(True)).where(Product.quantity <= 5)
    ).all()
    return {
        "date": today,
        "month_sales": sales,
        "cash_balance": round_money(cash_balance),
        "trial_balance_balanced": trial["balanced"],
        "low_stock": [
            {"sku": p.sku, "name": p.name, "quantity": to_decimal(p.quantity)} for p in low_stock
        ],
    }


def monthly_sales_trend(db: Session, months: int = 6) -> list[dict[str, Any]]:
    """ اتجاه المبيعات الشهري لآخر عدد من الشهور."""
    today = date.today()
    result = []
    for offset in range(months - 1, -1, -1):
        year = today.year
        month = today.month - offset
        while month <= 0:
            month += 12
            year -= 1
        start = date(year, month, 1)
        end = date(year + (1 if month == 12 else 0), 1 if month == 12 else month + 1, 1)
        end = date.fromordinal(end.toordinal() - 1)
        summary = sales_summary(db, start, end)
        result.append(
            {
                "month": start.strftime("%Y-%m"),
                "total_sales": summary["total_sales"],
                "gross_profit": summary["gross_profit"],
            }
        )
    return result


def cash_flow(
    db: Session, start: date | None = None, end: date | None = None
) -> dict[str, Any]:
    """تجميع التدفقات النقدية من الحركات المصنّفة.

    **تشغيلي وليس بديلًا محاسبيًا عن IAS 7**: يُدرج فقط السطور التي تحمل تصنيف تدفق
    نقدي، وتُعرض التغطية (عدد وقيمة أسطر النقد غير المصنّفة) حتى لا يُقرأ الرقم
    كبيان نقدي رسمي.
    """
    mapping = settings_service.get_mapping(db)
    cash_codes = [mapping["account.cash"], mapping["account.bank"]]
    cash_accounts = db.scalars(select(Account).where(Account.code.in_(cash_codes))).all()
    cash_ids = {acc.id for acc in cash_accounts}

    stmt = _posted_lines_query(db, start, end).where(JournalLine.account_id.in_(cash_ids))
    lines = db.scalars(stmt).all()

    buckets: dict[str, dict[str, Decimal]] = {}
    unclassified_in = ZERO
    unclassified_out = ZERO
    unclassified_count = 0

    for line in lines:
        debit = to_decimal(line.debit)
        credit = to_decimal(line.credit)
        category = line.cash_flow_category
        if category is None:
            unclassified_count += 1
            unclassified_in += debit
            unclassified_out += credit
            continue
        key = category.value
        bucket = buckets.setdefault(key, {"inflow": ZERO, "outflow": ZERO})
        bucket["inflow"] += debit
        bucket["outflow"] += credit

    rows = []
    total_inflow = ZERO
    total_outflow = ZERO
    for key, bucket in sorted(buckets.items()):
        inflow = round_money(bucket["inflow"])
        outflow = round_money(bucket["outflow"])
        total_inflow += inflow
        total_outflow += outflow
        rows.append(
            {
                "category": key,
                "inflow": inflow,
                "outflow": outflow,
                "net": round_money(inflow - outflow),
            }
        )

    classified_total = total_inflow + total_outflow
    coverage = (
        round_money(
            (classified_total / (classified_total + unclassified_in + unclassified_out)) * Decimal("100")
        )
        if (classified_total + unclassified_in + unclassified_out) > 0
        else Decimal("100.00")
    )

    return {
        "start": start,
        "end": end,
        "rows": rows,
        "total_inflow": round_money(total_inflow),
        "total_outflow": round_money(total_outflow),
        "net_change": round_money(total_inflow - total_outflow),
        "unclassified_count": unclassified_count,
        "unclassified_inflow": round_money(unclassified_in),
        "unclassified_outflow": round_money(unclassified_out),
        "coverage_percent": coverage,
        "note": (
            "عرض تشغيلي مبني على التصنيفات المولة يدويًا في سطور القيود؛ "
            "لا يُعد بيان تدفقات نقدية معتمدًا (يتطلب مراجعة محاسب وفق IAS 7)."
        ),
    }
