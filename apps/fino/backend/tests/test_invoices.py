"""اختبارات الفواتير (بيع/شراء) وتأثيرها على القروض والمخزون والتقارير."""

from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.party import Partner, PartnerType, Product


def _product(db: Session, sku: str, cost: str, price: str) -> Product:
    product = Product(
        sku=sku,
        name=f"صنف {sku}",
        sale_price=price,
        cost_price=cost,
    )
    db.add(product)
    db.commit()
    return product


def _partner(db: Session, code: str, name: str, partner_type: str = "customer") -> Partner:
    partner = Partner(code=code, name=name, type=PartnerType(partner_type))
    db.add(partner)
    db.commit()
    return partner


def test_purchase_invoice_increases_stock_and_average_cost(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    supplier = _partner(db_session, "P-T-1", "مورد اختبار", "supplier")
    product = _product(db_session, "SKU-BUY-1", "100.00", "150.00")

    response = client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "purchase",
            "partner_id": supplier.id,
            "invoice_date": str(date.today()),
            "lines": [
                {
                    "product_id": product.id,
                    "description": "شراء اختباري",
                    "quantity": "10",
                    "unit_price": "100.00",
                }
            ],
            "post_immediately": True,
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "posted"
    assert body["subtotal"] == "1000.00"
    assert body["total"] == "1000.00"

    db_session.expire_all()
    stored = db_session.query(Product).filter(Product.id == product.id).one()
    assert float(stored.quantity) == 10.0
    assert float(stored.cost_price) == 100.0


def test_sales_invoice_generates_balanced_ledger(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    customer = _partner(db_session, "P-T-2", "عميل اختبار")
    product = _product(db_session, "SKU-SELL-1", "100.00", "150.00")

    # توريد أولي شراء
    client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "purchase",
            "invoice_date": str(date.today()),
            "lines": [
                {
                    "product_id": product.id,
                    "description": "توريد",
                    "quantity": "5",
                    "unit_price": "100.00",
                }
            ],
            "post_immediately": True,
        },
    )

    sale = client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "sales",
            "partner_id": customer.id,
            "invoice_date": str(date.today()),
            "lines": [
                {
                    "product_id": product.id,
                    "description": "بيع",
                    "quantity": "2",
                    "unit_price": "150.00",
                }
            ],
            "post_immediately": True,
        },
    )
    assert sale.status_code == 201, sale.text
    assert sale.json()["total"] == "300.00"

    trial = client.get("/api/v1/reports/trial-balance", headers=auth_headers).json()
    assert trial["balanced"] is True

    income = client.get(
        "/api/v1/reports/income-statement",
        headers=auth_headers,
        params={"date_from": str(date.today()), "date_to": str(date.today())},
    ).json()
    assert float(income["revenue"]["net_revenue"]) == 300.0
    assert float(income["expense"]["net_expense"]) == 200.0  # تكلفة البضاعة المباعة
    assert float(income["gross_result"]) == 100.0


def test_sales_without_stock_is_rejected(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    product = _product(db_session, "SKU-NOSTOCK-1", "100.00", "150.00")
    response = client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "sales",
            "invoice_date": str(date.today()),
            "lines": [
                {
                    "product_id": product.id,
                    "description": "بيع بلا مخزون",
                    "quantity": "1",
                    "unit_price": "150.00",
                }
            ],
            "post_immediately": True,
        },
    )
    assert response.status_code == 400
    assert "المخزون" in response.json()["detail"] or "الكمية" in response.json()["detail"]


def test_invoice_can_be_cancelled_with_reversal(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    customer = _partner(db_session, "P-T-3", "عميل إلغاء")
    response = client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "sales",
            "partner_id": customer.id,
            "invoice_date": str(date.today()),
            "lines": [
                {"description": "خدمة", "quantity": "1", "unit_price": "500.00"}
            ],
            "post_immediately": True,
        },
    )
    assert response.status_code == 201
    invoice_id = response.json()["id"]

    cancel = client.post(f"/api/v1/invoices/{invoice_id}/cancel", headers=auth_headers)
    assert cancel.status_code == 200, cancel.text
    assert cancel.json()["status"] == "cancelled"

    trial = client.get("/api/v1/reports/trial-balance", headers=auth_headers).json()
    assert trial["balanced"] is True
    # صافي رصيد ذمم العميل يساوي صفرًا بعد القيد العكسي
    receivable_row = next(row for row in trial["rows"] if row["code"] == "1201")
    assert float(receivable_row["balance"]) == 0.0


def test_draft_invoice_is_not_in_ledger(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "sales",
            "invoice_date": str(date.today()),
            "lines": [
                {"description": "مسودة", "quantity": "1", "unit_price": "100.00"}
            ],
            "post_immediately": False,
        },
    )
    assert response.status_code == 201
    assert response.json()["status"] == "draft"

    trial = client.get("/api/v1/reports/trial-balance", headers=auth_headers).json()
    assert float(trial["total_debit"]) == 0.0


def test_payment_reduces_receivable(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    customer = _partner(db_session, "P-T-4", "عميل دفع")
    invoice = client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "sales",
            "partner_id": customer.id,
            "invoice_date": str(date.today()),
            "lines": [
                {"description": "بضاعة", "quantity": "1", "unit_price": "200.00"}
            ],
            "post_immediately": True,
        },
    ).json()

    accounts = client.get("/api/v1/accounts", headers=auth_headers).json()
    codes = {row["code"]: row["id"] for row in accounts}

    payment = client.post(
        "/api/v1/payments",
        headers=auth_headers,
        json={
            "type": "receipt",
            "partner_id": customer.id,
            "invoice_id": invoice["id"],
            "account_id": codes["1101"],
            "payment_date": str(date.today()),
            "amount": "200.00",
            "method": "cash",
        },
    )
    assert payment.status_code == 201, payment.text
    assert payment.json()["number"].startswith("PAY-")

    refreshed = client.get(f"/api/v1/invoices/{invoice['id']}", headers=auth_headers).json()
    assert float(refreshed["paid_total"]) == 200.0

    trial = client.get("/api/v1/reports/trial-balance", headers=auth_headers).json()
    assert trial["balanced"] is True


def test_sales_return_restores_inventory_and_reverses_cogs(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    """مرتجع المبيعات يجب أن يعيد المخزون (مدين) ويعكس تكلفة البضاعة (دائن).

    هذه الحالة كانت معطوبة: كان المرتجع يُقيَّد كبيع (مدين COGS / دائن مخزون)،
    فينقص رصيد المخزون الدفتري بينما تزيد كميته الفعلية.
    """
    product = _product(db_session, "SKU-RET-1", "100.00", "150.00")

    purchase = client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "purchase",
            "invoice_date": str(date.today()),
            "lines": [
                {"product_id": product.id, "description": "شراء", "quantity": "5", "unit_price": "100.00"}
            ],
            "post_immediately": True,
        },
    )
    assert purchase.status_code == 201, purchase.text

    sale = client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "sales",
            "invoice_date": str(date.today()),
            "lines": [
                {"product_id": product.id, "description": "بيع", "quantity": "3", "unit_price": "150.00"}
            ],
            "post_immediately": True,
        },
    )
    assert sale.status_code == 201, sale.text

    returned = client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "sales_return",
            "invoice_date": str(date.today()),
            "lines": [
                {"product_id": product.id, "description": "مرتجع", "quantity": "1", "unit_price": "150.00"}
            ],
            "post_immediately": True,
        },
    )
    assert returned.status_code == 201, returned.text

    trial = client.get("/api/v1/reports/trial-balance", headers=auth_headers).json()
    assert trial["balanced"] is True

    valuation = client.get("/api/v1/reports/inventory-valuation", headers=auth_headers).json()
    assert float(valuation["total_quantity"]) == 3.0
    assert float(valuation["total_value"]) == 300.0

    balance = client.get("/api/v1/reports/balance-sheet", headers=auth_headers).json()
    assets = {row["code"]: float(row["amount"]) for row in balance["assets"]}
    assert assets["1301"] == 300.0, f'رصيد المخزون الدفتري {assets["1301"]} لا يطابق التقييم 300'

    income = client.get(
        "/api/v1/reports/income-statement",
        headers=auth_headers,
        params={"date_from": str(date.today()), "date_to": str(date.today())},
    ).json()
    assert float(income["revenue"]["net_revenue"]) == 300.0  # 450 - 150
    assert float(income["expense"]["net_expense"]) == 200.0  # COGS 300 - 100
    assert float(income["gross_result"]) == 100.0


def test_cancel_invoice_reverses_stock_and_payments(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    """إلغاء فاتورة مرحَّلة يجب أن يعكس القيد والمخزون والمدفوعات معًا."""
    supplier = _partner(db_session, "P-CAN-1", "مورد إلغاء", "supplier")
    customer = _partner(db_session, "P-CAN-2", "عميل إلغاء")
    product = _product(db_session, "SKU-CAN-1", "100.00", "150.00")

    purchase = client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "purchase",
            "partner_id": supplier.id,
            "invoice_date": str(date.today()),
            "lines": [{"product_id": product.id, "description": "شراء", "quantity": "5", "unit_price": "100.00"}],
            "post_immediately": True,
        },
    )
    assert purchase.status_code == 201, purchase.text

    sale = client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "sales",
            "invoice_date": str(date.today()),
            "lines": [{"product_id": product.id, "description": "بيع نقدي", "quantity": "2", "unit_price": "150.00"}],
            "post_immediately": True,
        },
    )
    assert sale.status_code == 201, sale.text
    sale_body = sale.json()
    assert sale_body["paid_total"] == "300.00"  # بيع نقدي مسوّى

    cancelled = client.post(f"/api/v1/invoices/{sale_body['id']}/cancel", headers=auth_headers)
    assert cancelled.status_code == 200, cancelled.text

    refreshed = client.get(f"/api/v1/invoices/{sale_body['id']}", headers=auth_headers).json()
    assert refreshed["status"] == "cancelled"
    assert refreshed["paid_total"] == "0.00"

    valuation = client.get("/api/v1/reports/inventory-valuation", headers=auth_headers).json()
    assert float(valuation["total_quantity"]) == 5.0
    assert float(valuation["total_value"]) == 500.0

    balance = client.get("/api/v1/reports/balance-sheet", headers=auth_headers).json()
    assets = {row["code"]: float(row["amount"]) for row in balance["assets"]}
    assert assets["1301"] == 500.0

    # بيع آجل + تحصيل ثم إلغاء: يجب إلغاء الدفعة وعكس قيدها
    credit = client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "sales",
            "partner_id": customer.id,
            "invoice_date": str(date.today()),
            "lines": [{"product_id": product.id, "description": "بيع آجل", "quantity": "1", "unit_price": "150.00"}],
            "post_immediately": True,
        },
    ).json()
    accounts = client.get("/api/v1/accounts", headers=auth_headers).json()
    cash_id = {row["code"]: row["id"] for row in accounts}["1101"]
    payment = client.post(
        "/api/v1/payments",
        headers=auth_headers,
        json={
            "type": "receipt",
            "partner_id": customer.id,
            "invoice_id": credit["id"],
            "account_id": cash_id,
            "payment_date": str(date.today()),
            "amount": "150.00",
            "method": "cash",
        },
    )
    assert payment.status_code == 201, payment.text

    cancelled_credit = client.post(f"/api/v1/invoices/{credit['id']}/cancel", headers=auth_headers)
    assert cancelled_credit.status_code == 200, cancelled_credit.text

    refreshed_credit = client.get(f"/api/v1/invoices/{credit['id']}", headers=auth_headers).json()
    assert refreshed_credit["paid_total"] == "0.00"
    payments = client.get("/api/v1/payments", headers=auth_headers).json()
    assert all(row["status"] == "cancelled" for row in payments if row["invoice_id"] == credit["id"])

    trial = client.get("/api/v1/reports/trial-balance", headers=auth_headers).json()
    assert trial["balanced"] is True
    valuation = client.get("/api/v1/reports/inventory-valuation", headers=auth_headers).json()
    assert float(valuation["total_quantity"]) == 5.0


def test_purchase_return_uses_average_cost_and_posts_price_variance(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    """مرتجع المشتريات يخرج بمتوسط التكلفة، والفارق يُسوَّى في فروق الأسعار.

    بدونه ينفصل رصيد حساب المخزون عن قيمة المخزون الفعلية عند اختلاف سعر المرتجع
    عن المتوسط (مثال: شراء 100 ثم 200 ثم إرجاع بسعر 100).
    """
    supplier = _partner(db_session, "P-VAR-1", "مورد فروق", "supplier")
    product = _product(db_session, "SKU-VAR-1", "100.00", "150.00")

    for unit_price in ("100.00", "200.00"):
        response = client.post(
            "/api/v1/invoices",
            headers=auth_headers,
            json={
                "type": "purchase",
                "partner_id": supplier.id,
                "invoice_date": str(date.today()),
                "lines": [
                    {
                        "product_id": product.id,
                        "description": "شراء",
                        "quantity": "10",
                        "unit_price": unit_price,
                    }
                ],
                "post_immediately": True,
            },
        )
        assert response.status_code == 201, response.text

    returned = client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "purchase_return",
            "partner_id": supplier.id,
            "invoice_date": str(date.today()),
            "lines": [
                {"product_id": product.id, "description": "مرتجع", "quantity": "2", "unit_price": "100.00"}
            ],
            "post_immediately": True,
        },
    )
    assert returned.status_code == 201, returned.text

    trial = client.get("/api/v1/reports/trial-balance", headers=auth_headers).json()
    assert trial["balanced"] is True

    valuation = client.get("/api/v1/reports/inventory-valuation", headers=auth_headers).json()
    assert float(valuation["total_quantity"]) == 18.0
    assert float(valuation["total_value"]) == 2700.0

    balance = client.get("/api/v1/reports/balance-sheet", headers=auth_headers).json()
    assets = {row["code"]: float(row["amount"]) for row in balance["assets"]}
    assert assets["1301"] == 2700.0, f'المخزون الدفتري {assets["1301"]} لا يساوي تقييمه 2700'

    income = client.get("/api/v1/reports/income-statement", headers=auth_headers).json()
    assert float(income["expense"]["net_expense"]) == 100.0  # خسارة فروق أسعار عند الإرجاع بسعر أقل من المتوسط
