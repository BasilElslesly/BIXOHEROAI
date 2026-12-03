"""واجهة نقطة البيع (POS): بيع سريع متعدد وسائل الدفع مع ترحيل فوري."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, require_cashier
from app.core.money import round_money, to_decimal
from app.models.accounting import Account, CashFlowCategory, JournalType
from app.models.party import (
    InventoryMoveType,
    Invoice,
    InvoiceLine,
    InvoiceStatus,
    InvoiceType,
    Partner,
    Payment,
    PaymentMethod,
    PaymentStatus,
    PaymentType,
    Product,
)
from app.schemas import InvoiceRead
from app.services import audit, inventory, invoicing, numbering, settings_service
from app.services.posting import LineInput, PostingError, create_journal

pos_router = APIRouter(prefix="/pos", tags=["نقاط البيع"])


class PosLine(BaseModel):
    product_id: int
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal | None = None
    discount: Decimal = Decimal("0.00")


class PosTender(BaseModel):
    account_id: int
    method: PaymentMethod = PaymentMethod.CASH
    amount: Decimal = Field(gt=0)
    reference: str | None = None


class PosSaleRequest(BaseModel):
    invoice_date: date | None = None
    partner_id: int | None = None
    lines: list[PosLine] = Field(min_length=1)
    tenders: list[PosTender] = Field(default_factory=list)
    notes: str | None = None


@pos_router.post("/sales", response_model=InvoiceRead, status_code=status.HTTP_201_CREATED)
def create_pos_sale(payload: PosSaleRequest, db: DbSession, user=Depends(require_cashier)) -> Invoice:
    """بيع فوري: فاتورة + قيد ترحيل + حركات مخزون + تحصيل mediums الدفع."""
    sale_date = payload.invoice_date or date.today()

    partner: Partner | None = None
    if payload.partner_id is not None:
        partner = db.get(Partner, payload.partner_id)
        if partner is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="العميل غير موجود")

    mapping = settings_service.get_mapping(db)

    invoice = Invoice(
        number=numbering.next_invoice_number(db, InvoiceType.SALES, sale_date),
        type=InvoiceType.SALES,
        status=InvoiceStatus.DRAFT,
        partner_id=partner.id if partner else None,
        partner_name=partner.name if partner else "عميل نقدي",
        invoice_date=sale_date,
        notes=payload.notes,
        created_by_id=user.id,
    )
    db.add(invoice)

    for pos_line in payload.lines:
        product = db.get(Product, pos_line.product_id)
        if product is None:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="الصنف غير موجود")
        if not product.is_active:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"الصنف {product.sku} غير نشط",
            )
        unit_price = (
            to_decimal(pos_line.unit_price)
            if pos_line.unit_price is not None
            else to_decimal(product.sale_price)
        )
        invoice.lines.append(
            InvoiceLine(
                product_id=product.id,
                description=product.name,
                quantity=to_decimal(pos_line.quantity),
                unit_price=unit_price,
                discount=to_decimal(pos_line.discount),
            )
        )
    invoicing.recalculate_totals(invoice)
    db.flush()

    # —— بناء القيد: الجزء المدين حسب وسيلة الدفع أو الذمم المدينة
    gross_total = round_money(invoice.total)
    tender_total = round_money(
        sum((to_decimal(t.amount) for t in payload.tenders), Decimal("0.00"))
    )

    if payload.tenders and tender_total != gross_total:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"إجمالي الوسائل المدفوعة ({tender_total}) "
                f"لا يساوي إجمالي الفاتورة ({gross_total})"
            ),
        )

    lines: list[LineInput] = []
    tender_accounts: list[tuple[Account, Decimal]] = []
    for tender in payload.tenders:
        account = db.get(Account, tender.account_id)
        if account is None or not account.is_postable:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="حساب وسيلة الدفع غير صالح")
        tender_accounts.append((account, to_decimal(tender.amount)))

    if partner is None:
        # بيع نقدي: المدين هو وسيلة الدفع نفسها (صندوق/بنك/شبكة)
        if tender_accounts:
            for account, amount in tender_accounts:
                lines.append(
                    LineInput(
                        account.id,
                        debit=amount,
                        cash_flow_category=CashFlowCategory.CUSTOMER_RECEIPTS,
                        description=f"بيع نقدي — {invoice.number}",
                    )
                )
        else:
            cash_account = db.query(Account).filter(Account.code == mapping["account.cash"]).first()
            if cash_account is None:
                db.rollback()
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="حساب الصندوق غير مُعرّف")
            lines.append(
                LineInput(
                    cash_account.id,
                    debit=gross_total,
                    cash_flow_category=CashFlowCategory.CUSTOMER_RECEIPTS,
                    description=f"بيع نقدي — {invoice.number}",
                )
            )
    else:
        # بيع آجل: يُقيَّد الذمم المدينة، والدفعات المقدمة تُحصل بقيد تحصيل مستقل
        receivable = db.query(Account).filter(Account.code == mapping["account.receivable"]).first()
        if receivable is None:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="حساب الذمم المدينة غير مُعرّف")
        receivable_amount = gross_total
        if receivable_amount > 0:
            lines.append(
                LineInput(
                    receivable.id,
                    debit=receivable_amount,
                    partner_id=partner.id,
                    description=f"فاتورة مبيعات {invoice.number}",
                )
            )

    net_amount = round_money(gross_total)
    sales_account = db.query(Account).filter(Account.code == mapping["account.sales"]).first()
    if sales_account is None:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="حساب المبيعات غير مُعرّف")
    lines.append(
        LineInput(sales_account.id, credit=net_amount, description=f"مبيعات {invoice.number}")
    )
    # تكلفة البضاعة المباعة
    cogs_total = Decimal("0.00")
    for line in invoice.lines:
        product = db.get(Product, line.product_id)
        if product is None or product.is_service:
            continue
        line.unit_cost = to_decimal(product.cost_price)
        cogs_total += round_money(to_decimal(line.quantity) * to_decimal(product.cost_price))
    if cogs_total > 0:
        cogs_account = db.query(Account).filter(Account.code == mapping["account.cogs"]).first()
        inventory_account = db.query(Account).filter(Account.code == mapping["account.inventory"]).first()
        if cogs_account is None or inventory_account is None:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="حسابات التكلفة غير مُعرّفة")
        lines.append(
            LineInput(cogs_account.id, debit=cogs_total, description=f"تكلفة مبيعات {invoice.number}")
        )
        lines.append(
            LineInput(inventory_account.id, credit=cogs_total, description=f"تكلفة مبيعات {invoice.number}")
        )

    try:
        journal = create_journal(
            db,
            entry_date=sale_date,
            journal_type=JournalType.SALES,
            lines=lines,
            description=f"بيع POS {invoice.number} — {invoice.partner_name}",
            source="pos",
            reference=invoice.number,
            created_by_id=user.id,
        )
    except PostingError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    # —— حركات المخزون
    try:
        for line in invoice.lines:
            product = db.get(Product, line.product_id)
            if product is None or product.is_service:
                continue
            inventory.issue(
                db,
                product,
                quantity=to_decimal(line.quantity),
                move_type=InventoryMoveType.SALE,
                move_date=sale_date,
                reference_type="pos",
                reference_id=invoice.id,
                user_id=user.id,
            )
    except inventory.InventoryError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    invoice.status = InvoiceStatus.POSTED
    invoice.journal_id = journal.id
    db.flush()

    # —— تحصيل الدفعات المقدمة من عميل آجل (قيد تحصيل مستقل: مدين الخزنة/الدائن ذمم العميل)
    receipt_journal = None
    if partner is not None and tender_total > 0:
        receivable = db.query(Account).filter(Account.code == mapping["account.receivable"]).first()
        try:
            receipt_journal = create_journal(
                db,
                entry_date=sale_date,
                journal_type=JournalType.CASH,
                lines=[
                    LineInput(
                        account.id,
                        debit=amount,
                        cash_flow_category=CashFlowCategory.CUSTOMER_RECEIPTS,
                        description=f"تحصيل POS {invoice.number}",
                    )
                    for account, amount in tender_accounts
                ]
                + [
                    LineInput(
                        receivable.id,
                        credit=tender_total,
                        partner_id=partner.id,
                        description=f"تحصيل من {partner.name}",
                    )
                ],
                description=f"تحصيل مبيعات POS {invoice.number}",
                source="pos",
                reference=invoice.number,
                created_by_id=user.id,
            )
        except PostingError as exc:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    # —— سجلات التحصيل
    for tender in payload.tenders:
        payment = Payment(
            number=numbering.next_payment_number(db, sale_date),
            type=PaymentType.RECEIPT,
            status=PaymentStatus.POSTED,
            partner_id=partner.id if partner else None,
            invoice_id=invoice.id,
            account_id=tender.account_id,
            payment_date=sale_date,
            amount=to_decimal(tender.amount),
            method=tender.method,
            reference=tender.reference,
            journal_id=receipt_journal.id if receipt_journal is not None else journal.id,
            created_by_id=user.id,
        )
        db.add(payment)
    db.flush()
    if partner is not None:
        invoice.paid_total = round_money(to_decimal(invoice.paid_total) + tender_total)
    else:
        # بيع نقدي: الفاتورة مسوّاة بكامل قيمتها لحظة البيع
        invoice.paid_total = gross_total
    db.flush()

    audit.record(
        db,
        action="pos.sale",
        user_id=user.id,
        username=user.username,
        entity_type="invoice",
        entity_id=invoice.id,
        details={"number": invoice.number, "total": str(invoice.total)},
    )
    db.commit()
    db.refresh(invoice)
    return invoice


@pos_router.get("/products")
def pos_products(
    db: DbSession,
    _: CurrentUser,
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict]:
    """بحث سريع عن الأصناف لواجهة البيع."""
    stmt = select(Product).where(Product.is_active.is_(True)).order_by(Product.name).limit(limit)
    if q:
        pattern = f"%{q}%"
        stmt = stmt.where(Product.name.ilike(pattern) | Product.sku.ilike(pattern))
    products = db.scalars(stmt).all()
    return [
        {
            "id": p.id,
            "sku": p.sku,
            "name": p.name,
            "unit": p.unit,
            "sale_price": to_decimal(p.sale_price),
            "quantity": to_decimal(p.quantity),
            "is_service": p.is_service,
        }
        for p in products
    ]


@pos_router.get("/z-report")
def z_report(db: DbSession, _: CurrentUser, report_date: date | None = Query(default=None)) -> dict:
    """تقرير اليوم (Z-Report): المبيعات والتحصيلات حسب الوسيلة."""
    from app.models.party import Payment as PaymentModel
    from app.services import reports

    target = report_date or date.today()
    invoices = db.scalars(
        select(Invoice)
        .where(Invoice.status == InvoiceStatus.POSTED)
        .where(Invoice.type == InvoiceType.SALES)
        .where(Invoice.invoice_date == target)
    ).all()
    payments = db.scalars(
        select(PaymentModel).where(PaymentModel.payment_date == target)
    ).all()

    by_method: dict[str, Decimal] = {}
    for payment in payments:
        key = payment.method.value
        by_method[key] = round_money(by_method.get(key, Decimal("0.00")) + to_decimal(payment.amount))

    total_sales = round_money(sum((to_decimal(inv.total) for inv in invoices), Decimal("0.00")))
    return {
        "date": target,
        "invoice_count": len(invoices),
        "total_sales": total_sales,
        "total_collected": round_money(sum(by_method.values(), Decimal("0.00"))),
        "by_method": {key: str(value) for key, value in by_method.items()},
        "gross_profit": reports.sales_summary(db, target, target)["gross_profit"],
    }
