"""اختبارات واجهة نقطة البيع."""

from __future__ import annotations

from datetime import date
from sqlalchemy.orm import Session

from app.models.party import Partner, PartnerType, Product


def _product(db: Session, sku: str, cost: str, price: str) -> Product:
    product = Product(sku=sku, name=f"صنف {sku}", sale_price=price, cost_price=cost)
    db.add(product)
    db.commit()
    return product


def _cash_account_id(client: TestClient, headers: dict[str, str]) -> int:
    accounts = client.get("/api/v1/accounts", headers=headers).json()
    return {row["code"]: row["id"] for row in accounts}["1101"]


def test_pos_cash_sale_updates_stock_and_ledger(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    product = _product(db_session, "SKU-POS-1", "100.00", "150.00")
    # توريد مخزون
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
                    "quantity": "10",
                    "unit_price": "100.00",
                }
            ],
            "post_immediately": True,
        },
    )

    cash_id = _cash_account_id(client, auth_headers)
    sale = client.post(
        "/api/v1/pos/sales",
        headers=auth_headers,
        json={
            "invoice_date": str(date.today()),
            "lines": [{"product_id": product.id, "quantity": "3"}],
            "tenders": [{"account_id": cash_id, "method": "cash", "amount": "450.00"}],
        },
    )
    assert sale.status_code == 201, sale.text
    body = sale.json()
    assert body["total"] == "450.00"
    assert body["status"] == "posted"

    db_session.expire_all()
    stored = db_session.query(Product).filter(Product.id == product.id).one()
    assert float(stored.quantity) == 7.0

    trial = client.get("/api/v1/reports/trial-balance", headers=auth_headers).json()
    assert trial["balanced"] is True


def test_pos_sale_requires_tender_sum_equal_to_total(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    product = _product(db_session, "SKU-POS-2", "100.00", "150.00")
    cash_id = _cash_account_id(client, auth_headers)
    response = client.post(
        "/api/v1/pos/sales",
        headers=auth_headers,
        json={
            "lines": [{"product_id": product.id, "quantity": "1"}],
            "tenders": [{"account_id": cash_id, "method": "cash", "amount": "10.00"}],
        },
    )
    assert response.status_code == 400
    assert "يساوي" in response.json()["detail"]


def test_pos_sale_without_stock_is_rejected(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    product = _product(db_session, "SKU-POS-3", "100.00", "150.00")
    cash_id = _cash_account_id(client, auth_headers)
    response = client.post(
        "/api/v1/pos/sales",
        headers=auth_headers,
        json={
            "lines": [{"product_id": product.id, "quantity": "1"}],
            "tenders": [{"account_id": cash_id, "method": "cash", "amount": "150.00"}],
        },
    )
    assert response.status_code == 400


def test_pos_credit_sale_creates_receivable_and_receipt(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    customer = Partner(code="P-POS-1", name="عميل POS", type=PartnerType.CUSTOMER)
    db_session.add(customer)
    db_session.commit()

    product = _product(db_session, "SKU-POS-4", "100.00", "150.00")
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
    cash_id = _cash_account_id(client, auth_headers)

    sale = client.post(
        "/api/v1/pos/sales",
        headers=auth_headers,
        json={
            "partner_id": customer.id,
            "lines": [{"product_id": product.id, "quantity": "1"}],
            "tenders": [{"account_id": cash_id, "method": "cash", "amount": "150.00"}],
        },
    )
    assert sale.status_code == 201, sale.text
    body = sale.json()
    assert body["partner_id"] == customer.id
    assert float(body["paid_total"]) == 150.0

    trial = client.get("/api/v1/reports/trial-balance", headers=auth_headers).json()
    assert trial["balanced"] is True

    aging = client.get(
        "/api/v1/reports/aging",
        headers=auth_headers,
        params={"party_type": "customer"},
    ).json()
    assert aging["grand_total"] == "0.00"


def test_pos_cashier_cannot_create_manually(client: TestClient, cashier_token: str) -> None:
    response = client.post(
        "/api/v1/journals",
        headers={"Authorization": f"Bearer {cashier_token}"},
        json={},
    )
    assert response.status_code in (403, 422)


def test_z_report_lists_sales_of_the_day(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    product = _product(db_session, "SKU-POS-5", "100.00", "150.00")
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
                    "quantity": "2",
                    "unit_price": "100.00",
                }
            ],
            "post_immediately": True,
        },
    )
    cash_id = _cash_account_id(client, auth_headers)
    client.post(
        "/api/v1/pos/sales",
        headers=auth_headers,
        json={
            "lines": [{"product_id": product.id, "quantity": "1"}],
            "tenders": [{"account_id": cash_id, "method": "cash", "amount": "150.00"}],
        },
    )

    report = client.get(
        "/api/v1/pos/z-report", headers=auth_headers, params={"report_date": str(date.today())}
    ).json()
    assert report["invoice_count"] == 1
    assert float(report["total_sales"]) == 150.0
    assert float(report["total_collected"]) == 150.0
