"""خدمة الفواتير: حساب الإجماليات وترحيلها محاسبيًا مع حركات المخزون."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.money import ZERO, round_money, to_decimal
from app.models.accounting import Account, Journal, JournalStatus, JournalType
from app.models.party import (
    InventoryMove,
    InventoryMoveType,
    Invoice,
    InvoiceStatus,
    InvoiceType,
    Payment,
    PaymentStatus,
    Product,
)
from app.services import inventory, settings_service
from app.services.posting import LineInput, create_journal


class InvoiceError(Exception):
    """خطأ في معالجة الفاتورة."""


def resolve_account(db: Session, code: str) -> Account:
    account = db.query(Account).filter(Account.code == code).first()
    if account is None:
        raise InvoiceError(f"الحساب {code} غير موجود في دليل الحسابات")
    if not account.is_postable:
        raise InvoiceError(f"الحساب {code} غير قابل للترحيل")
    return account


def line_amount(quantity: Decimal, unit_price: Decimal, discount: Decimal) -> Decimal:
    return round_money(to_decimal(quantity) * to_decimal(unit_price) - to_decimal(discount))


def recalculate_totals(invoice: Invoice) -> Invoice:
    """إعادة حساب إجماليات الفاتورة من سطورها (بلا ضرائب)."""
    subtotal = ZERO
    discount_total = ZERO
    for line in invoice.lines:
        net = line_amount(line.quantity, line.unit_price, line.discount)
        line.line_total = net
        subtotal += net
        discount_total += to_decimal(line.discount)

    invoice.discount_total = round_money(discount_total)
    invoice.subtotal = round_money(subtotal)
    invoice.total = round_money(subtotal)
    return invoice


def post_invoice(db: Session, invoice: Invoice, *, user_id: int | None = None) -> Journal:
    """ترحيل فاتورة: قيد محاسبي + حركات مخزون + تحديث الحالة."""
    if invoice.status != InvoiceStatus.DRAFT:
        raise InvoiceError("لا يمكن ترحيل فاتورة مرحَّلة أو ملغاة")
    if not invoice.lines:
        raise InvoiceError("الفاتورة لا تحتوي على سطور")

    recalculate_totals(invoice)
    mapping = settings_service.get_mapping(db)
    is_sale = invoice.type in {InvoiceType.SALES, InvoiceType.SALES_RETURN}
    partner_required = invoice.partner_id is not None

    lines: list[LineInput] = []
    cost_lines: list[tuple[Product, Decimal]] = []

    for line in invoice.lines:
        product = db.get(Product, line.product_id) if line.product_id else None
        quantity = to_decimal(line.quantity)
        if is_sale and product is not None and not product.is_service:
            # تكلفة الوحدة تُثبت دائمًا على متوسط التكلفة؛ سطور مرتجع المبيعات
            # تحتاجها لإعادة المخزون بنفس التكلفة، لكنها لا تدخل cost_lines.
            line.unit_cost = to_decimal(product.cost_price)
            if invoice.type == InvoiceType.SALES:
                cost_lines.append((product, quantity))
        elif not is_sale and product is not None and not product.is_service:
            line.unit_cost = to_decimal(line.unit_price)

    net_amount = round_money(invoice.total)

    if is_sale:
        clearing_account = resolve_account(
            db, mapping["account.receivable"] if partner_required else mapping["account.cash"]
        )
        if invoice.type == InvoiceType.SALES:
            lines.append(
                LineInput(
                    clearing_account.id,
                    debit=invoice.total,
                    partner_id=invoice.partner_id,
                    description=f"فاتورة مبيعات {invoice.number}",
                )
            )
            lines.append(
                LineInput(
                    resolve_account(db, mapping["account.sales"]).id,
                    credit=net_amount,
                    description=f"إيراد مبيعات {invoice.number}",
                )
            )
        else:  # مرتجع مبيعات — يُقيَّد في حساب المردودات (حساب مقابل للإيراد)
            lines.append(
                LineInput(
                    resolve_account(db, mapping["account.sales_returns"]).id,
                    debit=net_amount,
                    description=f"مرتجع مبيعات {invoice.number}",
                )
            )
            lines.append(
                LineInput(
                    clearing_account.id,
                    credit=invoice.total,
                    partner_id=invoice.partner_id,
                    description=f"مرتجع مبيعات {invoice.number}",
                )
            )
    else:
        clearing_account = resolve_account(
            db, mapping["account.payable"] if partner_required else mapping["account.cash"]
        )
        # تكلفة/شراء المخزون والمشتريات
        inventory_account = resolve_account(db, mapping["account.inventory"])
        expense_account = resolve_account(db, mapping["account.purchase_expense"])
        stock_net = ZERO
        stock_value = ZERO
        service_net = ZERO
        for line in invoice.lines:
            product = db.get(Product, line.product_id) if line.product_id else None
            net = line_amount(line.quantity, line.unit_price, line.discount)
            if product is None or product.is_service:
                service_net += net
            else:
                stock_net += net
                stock_value += round_money(to_decimal(line.quantity) * to_decimal(product.cost_price))
        if invoice.type == InvoiceType.PURCHASE:
            if stock_net > 0:
                lines.append(
                    LineInput(
                        inventory_account.id,
                        debit=stock_net,
                        description=f"شراء مخزون {invoice.number}",
                    )
                )
            if service_net > 0:
                lines.append(
                    LineInput(
                        expense_account.id,
                        debit=service_net,
                        description=f"مشتريات خدمات {invoice.number}",
                    )
                )
            lines.append(
                LineInput(
                    clearing_account.id,
                    credit=invoice.total,
                    partner_id=invoice.partner_id,
                    description=f"فاتورة مشتريات {invoice.number}",
                )
            )
        else:  # مرتجع مشتريات
            # المخزون يخرج بمتوسط التكلفة الحالي (نفس أساس inventory.issue)
            # وفارق سعر المرتجع عن المتوسط يُسوَّى في حساب فروق أسعار المشتريات.
            if stock_value > 0:
                lines.append(
                    LineInput(
                        inventory_account.id,
                        credit=stock_value,
                        description=f"مرتجع مشتريات {invoice.number}",
                    )
                )
            variance = round_money(stock_net - stock_value)
            if variance > 0:
                lines.append(
                    LineInput(
                        expense_account.id,
                        credit=variance,
                        description=f"فارق سعر مرتجع مشتريات {invoice.number}",
                    )
                )
            elif variance < 0:
                lines.append(
                    LineInput(
                        expense_account.id,
                        debit=-variance,
                        description=f"فارق سعر مرتجع مشتريات {invoice.number}",
                    )
                )
            if service_net > 0:
                lines.append(
                    LineInput(
                        expense_account.id,
                        credit=service_net,
                        description=f"مرتجع خدمات {invoice.number}",
                    )
                )
            lines.append(
                LineInput(
                    clearing_account.id,
                    debit=invoice.total,
                    partner_id=invoice.partner_id,
                    description=f"مرتجع مشتريات {invoice.number}",
                )
            )

    # تكلفة البضاعة المباعة (بيع فقط)
    if invoice.type == InvoiceType.SALES and cost_lines:
        cogs_account = resolve_account(db, mapping["account.cogs"])
        inventory_account = resolve_account(db, mapping["account.inventory"])
        total_cost = ZERO
        for product, quantity in cost_lines:
            total_cost += round_money(quantity * to_decimal(product.cost_price))
        if total_cost > 0:
            lines.append(
                LineInput(cogs_account.id, debit=total_cost, description=f"تكلفة مبيعات {invoice.number}")
            )
            lines.append(
                LineInput(
                    inventory_account.id,
                    credit=total_cost,
                    description=f"تكلفة مبيعات {invoice.number}",
                )
            )
    elif invoice.type == InvoiceType.SALES_RETURN:
        # مرتجع مبيعات: إعادة البضاعة للمخزون وعكس تكلفة البضاعة المباعة
        inventory_account = resolve_account(db, mapping["account.inventory"])
        cogs_account = resolve_account(db, mapping["account.cogs"])
        total_cost = ZERO
        for line in invoice.lines:
            product = db.get(Product, line.product_id) if line.product_id else None
            if product is not None and not product.is_service:
                total_cost += round_money(to_decimal(line.quantity) * to_decimal(line.unit_cost))
        if total_cost > 0:
            lines.append(
                LineInput(inventory_account.id, debit=total_cost, description=f"إرجاع مخزون {invoice.number}")
            )
            lines.append(
                LineInput(
                    cogs_account.id,
                    credit=total_cost,
                    description=f"عكس تكلفة مبيعات {invoice.number}",
                )
            )

    journal = create_journal(
        db,
        entry_date=invoice.invoice_date,
        journal_type=JournalType.SALES if is_sale else JournalType.PURCHASE,
        lines=lines,
        description=f"{invoice.number} — {invoice.partner_name or invoice.reference or ''}".strip(),
        source="invoice",
        reference=invoice.number,
        created_by_id=user_id,
    )

    # حركات المخزون
    try:
        for line in invoice.lines:
            product = db.get(Product, line.product_id) if line.product_id else None
            if product is None or product.is_service:
                continue
            quantity = to_decimal(line.quantity)
            if is_sale and invoice.type == InvoiceType.SALES:
                inventory.issue(
                    db,
                    product,
                    quantity=quantity,
                    move_type=InventoryMoveType.SALE,
                    move_date=invoice.invoice_date,
                    reference_type="invoice",
                    reference_id=invoice.id,
                    user_id=user_id,
                )
            elif is_sale:  # مرتجع مبيعات
                inventory.restore(
                    db,
                    product,
                    quantity=quantity,
                    unit_cost=to_decimal(line.unit_cost),
                    move_date=invoice.invoice_date,
                    reference_type="invoice",
                    reference_id=invoice.id,
                    user_id=user_id,
                )
            elif invoice.type == InvoiceType.PURCHASE:
                inventory.receive(
                    db,
                    product,
                    quantity=quantity,
                    unit_cost=to_decimal(line.unit_price),
                    move_type=InventoryMoveType.PURCHASE,
                    move_date=invoice.invoice_date,
                    reference_type="invoice",
                    reference_id=invoice.id,
                    user_id=user_id,
                )
            else:  # مرتجع مشتريات
                inventory.issue(
                    db,
                    product,
                    quantity=quantity,
                    move_type=InventoryMoveType.PURCHASE_RETURN,
                    move_date=invoice.invoice_date,
                    reference_type="invoice",
                    reference_id=invoice.id,
                    user_id=user_id,
                )
    except inventory.InventoryError as exc:
        raise InvoiceError(str(exc)) from exc

    invoice.status = InvoiceStatus.POSTED
    invoice.posted_at = datetime.now(UTC)
    invoice.journal_id = journal.id
    if not partner_required:
        # بيع/شراء نقدي بلا شريك: يُسوَّى فورًا من الخزنة أو البنك
        invoice.paid_total = invoice.total
    db.flush()
    return journal


def _reverse_invoice_stock(db: Session, invoice: Invoice, *, user_id: int | None) -> None:
    """عكس حركات المخزون الأصلية للفاتورة بنفس تكلفتها المسجلة.

    الإلغاء يجب أن يعيد الكمية والحالة كما كانت قبل الترحيل، وإلا انفصل
    رصيد المخزون الدفتري عن الكمية الفعلية.
    """
    moves = db.scalars(
        select(InventoryMove).where(
            InventoryMove.reference_type.in_(("invoice", "pos")),
            InventoryMove.reference_id == invoice.id,
        )
    ).all()
    for move in moves:
        product = db.get(Product, move.product_id)
        if product is None:
            continue
        qty = abs(to_decimal(move.quantity))
        if qty == 0:
            continue
        if to_decimal(move.quantity) > 0:
            inventory.issue(
                db,
                product,
                quantity=qty,
                unit_cost=to_decimal(move.unit_cost),
                move_type=InventoryMoveType.ADJUSTMENT_OUT,
                move_date=move.move_date,
                reference_type="invoice_cancel",
                reference_id=invoice.id,
                user_id=user_id,
            )
        else:
            inventory.receive(
                db,
                product,
                quantity=qty,
                unit_cost=to_decimal(move.unit_cost),
                move_type=InventoryMoveType.ADJUSTMENT_IN,
                move_date=move.move_date,
                reference_type="invoice_cancel",
                reference_id=invoice.id,
                user_id=user_id,
            )


def cancel_invoice(db: Session, invoice: Invoice, *, user_id: int | None = None) -> Journal:
    """إلغاء فاتورة مرحَّلة: عكس القيد + عكس المخزون + إلغاء المدفوعات المرتبطة."""
    if invoice.status != InvoiceStatus.POSTED:
        raise InvoiceError("يمكن إلغاء الفواتير المرحَّلة فقط")
    if invoice.journal_id is None:
        raise InvoiceError("الفاتورة غير مرتبطة بقيد")
    journal = db.get(Journal, invoice.journal_id)
    if journal is None:
        raise InvoiceError("القيد المرتبط بالفاتورة غير موجود")

    from app.services.posting import reverse_journal

    # 1) عكس المدفوعات المرتبطة (وإنشاء قيودها العكسية) قبل القيد الأساسي
    reversed_journals: set[int] = set()
    payments = db.scalars(
        select(Payment).where(
            Payment.invoice_id == invoice.id,
            Payment.status == PaymentStatus.POSTED,
        )
    ).all()
    for payment in payments:
        journal_id = payment.journal_id
        if journal_id and journal_id != journal.id and journal_id not in reversed_journals:
            payment_journal = db.get(Journal, journal_id)
            if (
                payment_journal is not None
                and payment_journal.status == JournalStatus.POSTED
                and not payment_journal.is_reversal
            ):
                reverse_journal(
                    db,
                    payment_journal,
                    reason=f"إلغاء الفاتورة {invoice.number} — عكس دفعة {payment.number}",
                    created_by_id=user_id,
                )
                reversed_journals.add(journal_id)
        payment.status = PaymentStatus.CANCELLED
    invoice.paid_total = ZERO

    # 2) عكس القيد المحاسبي الأساسي
    reversal = reverse_journal(
        db,
        journal,
        reason=f"إلغاء الفاتورة {invoice.number}",
        created_by_id=user_id,
    )

    # 3) عكس حركات المخزون بنفس التكلفة المسجلة
    _reverse_invoice_stock(db, invoice, user_id=user_id)

    invoice.status = InvoiceStatus.CANCELLED
    db.flush()
    return reversal
