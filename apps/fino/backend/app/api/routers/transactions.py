"""مسارات الفواتير والمدفوعات."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, DbSession, client_ip, require_cashier
from app.core.money import round_money, to_decimal
from app.models.accounting import Account, CashFlowCategory, JournalType
from app.models.party import (
    Invoice,
    InvoiceLine,
    InvoiceStatus,
    Partner,
    Payment,
    PaymentType,
)
from app.schemas import InvoiceCreate, InvoiceRead, PaymentCreate, PaymentRead
from app.services import audit, invoicing, numbering, settings_service
from app.services.posting import LineInput, PostingError, create_journal

invoices_router = APIRouter(prefix="/invoices", tags=["الفواتير"])
payments_router = APIRouter(prefix="/payments", tags=["المدفوعات"])


@invoices_router.get("", response_model=list[InvoiceRead])
def list_invoices(
    db: DbSession,
    _: CurrentUser,
    invoice_type: str | None = Query(default=None),
    invoice_status: str | None = Query(default=None),
    partner_id: int | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[Invoice]:
    stmt = select(Invoice).order_by(Invoice.invoice_date.desc(), Invoice.id.desc())
    if invoice_type:
        stmt = stmt.where(Invoice.type == invoice_type)
    if invoice_status:
        stmt = stmt.where(Invoice.status == invoice_status)
    if partner_id is not None:
        stmt = stmt.where(Invoice.partner_id == partner_id)
    if date_from:
        stmt = stmt.where(Invoice.invoice_date >= date_from)
    if date_to:
        stmt = stmt.where(Invoice.invoice_date <= date_to)
    stmt = stmt.offset(offset).limit(limit)
    return list(db.scalars(stmt).all())


@invoices_router.get("/{invoice_id}", response_model=InvoiceRead)
def get_invoice(invoice_id: int, db: DbSession, _: CurrentUser) -> Invoice:
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="الفاتورة غير موجودة")
    return invoice


@invoices_router.post("", response_model=InvoiceRead, status_code=status.HTTP_201_CREATED)
def create_invoice(
    payload: InvoiceCreate,
    request: Request,
    db: DbSession,
    user=Depends(require_cashier),
) -> Invoice:
    """إنشاء فاتورة (مسودة) معpossibility الترحيل الفوري."""
    partner: Partner | None = None
    if payload.partner_id is not None:
        partner = db.get(Partner, payload.partner_id)
        if partner is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="العميل/المورد غير موجود")
        if not partner.is_active:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="الحساب التجاري غير نشط")

    # تخصيص رقم فريد مع إعادة محاولة عند تعارض الترقيم المتزامن
    invoice: Invoice | None = None
    for attempt in range(5):
        candidate = Invoice(
            number=numbering.next_invoice_number(db, payload.type, payload.invoice_date),
            type=payload.type,
            status=InvoiceStatus.DRAFT,
            partner_id=partner.id if partner else None,
            partner_name=partner.name if partner else "عميل نقدي",
            invoice_date=payload.invoice_date,
            due_date=payload.due_date,
            reference=payload.reference,
            notes=payload.notes,
            created_by_id=user.id,
        )
        for line in payload.lines:
            candidate.lines.append(
                InvoiceLine(
                    product_id=line.product_id,
                    description=line.description,
                    quantity=to_decimal(line.quantity),
                    unit_price=to_decimal(line.unit_price),
                    discount=to_decimal(line.discount),
                )
            )
        try:
            with db.begin_nested():
                db.add(candidate)
                invoicing.recalculate_totals(candidate)
                db.flush()
            invoice = candidate
            break
        except IntegrityError:
            db.expire_all()
            if attempt == 4:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="تعذر تخصيص رقم فاتورة فريد، أعد المحاولة",
                ) from None
    assert invoice is not None
    db.flush()

    if payload.post_immediately:
        try:
            invoicing.post_invoice(db, invoice, user_id=user.id)
        except (invoicing.InvoiceError, PostingError) as exc:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    audit.record(
        db,
        action="invoice.create",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
        entity_type="invoice",
        entity_id=invoice.id,
        details={
            "number": invoice.number,
            "type": invoice.type.value,
            "total": str(invoice.total),
            "posted": invoice.status == InvoiceStatus.POSTED,
        },
    )
    db.commit()
    db.refresh(invoice)
    return invoice


@invoices_router.post("/{invoice_id}/post", response_model=InvoiceRead)
def post_invoice(
    invoice_id: int,
    request: Request,
    db: DbSession,
    user=Depends(require_cashier),
) -> Invoice:
    """ترحيل فاتورة مسودة."""
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="الفاتورة غير موجودة")
    try:
        invoicing.post_invoice(db, invoice, user_id=user.id)
    except (invoicing.InvoiceError, PostingError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    audit.record(
        db,
        action="invoice.post",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
        entity_type="invoice",
        entity_id=invoice.id,
        details={"number": invoice.number, "total": str(invoice.total)},
    )
    db.commit()
    db.refresh(invoice)
    return invoice


@invoices_router.post("/{invoice_id}/cancel", response_model=InvoiceRead)
def cancel_invoice(
    invoice_id: int,
    request: Request,
    db: DbSession,
    user=Depends(require_cashier),
) -> Invoice:
    """إلغاء فاتورة مرحَّلة بقيد عكسي."""
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="الفاتورة غير موجودة")
    try:
        invoicing.cancel_invoice(db, invoice, user_id=user.id)
    except (invoicing.InvoiceError, PostingError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    audit.record(
        db,
        action="invoice.cancel",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
        entity_type="invoice",
        entity_id=invoice.id,
        details={"number": invoice.number},
    )
    db.commit()
    db.refresh(invoice)
    return invoice


# ---------------------------------------------------------------- المدفوعات
@payments_router.get("", response_model=list[PaymentRead])
def list_payments(
    db: DbSession,
    _: CurrentUser,
    payment_type: str | None = Query(default=None),
    partner_id: int | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[Payment]:
    stmt = select(Payment).order_by(Payment.payment_date.desc(), Payment.id.desc())
    if payment_type:
        stmt = stmt.where(Payment.type == payment_type)
    if partner_id is not None:
        stmt = stmt.where(Payment.partner_id == partner_id)
    if date_from:
        stmt = stmt.where(Payment.payment_date >= date_from)
    if date_to:
        stmt = stmt.where(Payment.payment_date <= date_to)
    stmt = stmt.offset(offset).limit(limit)
    return list(db.scalars(stmt).all())


@payments_router.post("", response_model=PaymentRead, status_code=status.HTTP_201_CREATED)
def create_payment(
    payload: PaymentCreate,
    request: Request,
    db: DbSession,
    user=Depends(require_cashier),
) -> Payment:
    """تحصيل من عميل أو سداد لمورد مع الترحيل المحاسبي الفوري."""
    account = db.get(Account, payload.account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="حساب الخزنة/البنك غير موجود")
    if not account.is_postable:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="الحساب غير قابل للترحيل")

    partner: Partner | None = None
    if payload.partner_id is not None:
        partner = db.get(Partner, payload.partner_id)
        if partner is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="العميل/المورد غير موجود")

    invoice: Invoice | None = None
    if payload.invoice_id is not None:
        invoice = db.get(Invoice, payload.invoice_id)
        if invoice is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="الفاتورة غير موجودة")
        if invoice.status != InvoiceStatus.POSTED:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="الفاتورة غير مرحَّلة")

    mapping = settings_service.get_mapping(db)
    amount = to_decimal(payload.amount)

    if payload.type == PaymentType.RECEIPT:
        clearing = db.query(Account).filter(Account.code == mapping["account.receivable"]).first()
        if clearing is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="حساب الذمم المدينة غير مُعرّف")
        lines = [
            LineInput(
                account.id,
                debit=amount,
                cash_flow_category=CashFlowCategory.CUSTOMER_RECEIPTS,
                description=f"تحصيل {payload.reference or ''}".strip(),
            ),
            LineInput(
                clearing.id,
                credit=amount,
                partner_id=partner.id if partner else None,
                description=f"تحصيل من {partner.name if partner else 'عميل نقدي'}",
            ),
        ]
    else:
        clearing = db.query(Account).filter(Account.code == mapping["account.payable"]).first()
        if clearing is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="حساب الذمم الدائنة غير مُعرّف")
        lines = [
            LineInput(
                clearing.id,
                debit=amount,
                partner_id=partner.id if partner else None,
                description=f"سداد إلى {partner.name if partner else 'مورد'}",
            ),
            LineInput(
                account.id,
                credit=amount,
                cash_flow_category=CashFlowCategory.SUPPLIER_PAYMENTS,
                description=f"سداد {payload.reference or ''}".strip(),
            ),
        ]

    payment = Payment(
        number=numbering.next_payment_number(db, payload.payment_date),
        type=payload.type,
        partner_id=partner.id if partner else None,
        invoice_id=invoice.id if invoice else None,
        account_id=account.id,
        payment_date=payload.payment_date,
        amount=amount,
        method=payload.method,
        reference=payload.reference,
        notes=payload.notes,
        created_by_id=user.id,
    )
    db.add(payment)
    db.flush()

    try:
        journal = create_journal(
            db,
            entry_date=payload.payment_date,
            journal_type=JournalType.CASH,
            lines=lines,
            description=f"{payment.number} — {partner.name if partner else 'نقدي'}",
            source="payment",
            reference=payment.number,
            created_by_id=user.id,
        )
    except PostingError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    payment.journal_id = journal.id
    if invoice is not None:
        invoice.paid_total = round_money(to_decimal(invoice.paid_total) + amount)
    audit.record(
        db,
        action="payment.create",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
        entity_type="payment",
        entity_id=payment.id,
        details={"number": payment.number, "amount": str(amount), "type": payload.type.value},
    )
    db.commit()
    db.refresh(payment)
    return payment
