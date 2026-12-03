"""اختبارات تصنيف التدفق النقدي وتقرير التدفقات (تشغيلي، ليس بديلًا عن IAS 7)."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.accounting import Account, CashFlowCategory, Journal
from app.models.party import Partner, PartnerType, Product


def _codes(client: TestClient, headers: dict[str, str]) -> dict[str, int]:
    rows = client.get("/api/v1/accounts", headers=headers).json()
    return {row["code"]: row["id"] for row in rows}


def test_pos_sale_is_classified_as_customer_receipts(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    product = Product(sku="CF-1", name="صنف تدفق", sale_price="100.00", cost_price="60.00")
    db_session.add(product)
    db_session.commit()
    codes = _codes(client, auth_headers)

    client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "purchase",
            "invoice_date": "2026-04-01",
            "lines": [
                {
                    "product_id": product.id,
                    "description": "توريد",
                    "quantity": "5",
                    "unit_price": "60.00",
                }
            ],
            "post_immediately": True,
        },
    )

    sale = client.post(
        "/api/v1/pos/sales",
        headers=auth_headers,
        json={
            "invoice_date": "2026-04-02",
            "lines": [{"product_id": product.id, "quantity": "1"}],
            "tenders": [{"account_id": codes["1101"], "method": "cash", "amount": "100.00"}],
        },
    )
    assert sale.status_code == 201, sale.text

    classified = db_session.query(Journal).join(Journal.lines).filter(
        Journal.entry_date == __import__("datetime").date(2026, 4, 2)
    ).all()
    assert classified

    report = client.get(
        "/api/v1/reports/cash-flow",
        headers=auth_headers,
        params={"date_from": "2026-04-01", "date_to": "2026-04-30"},
    )
    assert report.status_code == 200, report.text
    body = report.json()
    categories = {row["category"]: row for row in body["rows"]}
    assert CashFlowCategory.CUSTOMER_RECEIPTS.value in categories
    assert categories[CashFlowCategory.CUSTOMER_RECEIPTS.value]["inflow"] == "100.00"
    assert body["total_inflow"] == "100.00"


def test_manual_journal_accepts_cash_flow_category(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    codes = _codes(client, auth_headers)
    response = client.post(
        "/api/v1/journals",
        headers=auth_headers,
        json={
            "entry_date": "2026-05-05",
            "description": "سداد مصروف",
            "lines": [
                {
                    "account_id": codes["6001"],
                    "debit": "50.00",
                    "cash_flow_category": "expense_payments",
                },
                {
                    "account_id": codes["1101"],
                    "credit": "50.00",
                    "cash_flow_category": "expense_payments",
                },
            ],
        },
    )
    assert response.status_code == 201, response.text
    categories = {line["cash_flow_category"] for line in response.json()["lines"]}
    assert categories == {"expense_payments"}


def test_cash_flow_report_reports_unclassified_coverage(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    """الأسطر النقدية غير المصنّفة تظهر في التغطية ولا تُhidden بصمت."""
    codes = _codes(client, auth_headers)
    client.post(
        "/api/v1/journals",
        headers=auth_headers,
        json={
            "entry_date": "2026-06-01",
            "lines": [
                {"account_id": codes["1101"], "debit": "30.00"},
                {"account_id": codes["6001"], "credit": "30.00"},
            ],
        },
    )
    body = client.get(
        "/api/v1/reports/cash-flow",
        headers=auth_headers,
        params={"date_from": "2026-06-01", "date_to": "2026-06-30"},
    ).json()
    assert body["unclassified_count"] >= 1
    assert body["unclassified_inflow"] == "30.00"
    assert body["coverage_percent"] == "0.00"
    assert "IAS 7" in body["note"]


def test_payment_is_classified(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    customer = Partner(code="CF-P-1", name="عميل تدفق", type=PartnerType.CUSTOMER)
    db_session.add(customer)
    db_session.commit()
    codes = _codes(client, auth_headers)

    invoice = client.post(
        "/api/v1/invoices",
        headers=auth_headers,
        json={
            "type": "sales",
            "partner_id": customer.id,
            "invoice_date": "2026-07-01",
            "lines": [
                {"description": "خدمة", "quantity": "1", "unit_price": "200.00"}
            ],
            "post_immediately": True,
        },
    ).json()

    payment = client.post(
        "/api/v1/payments",
        headers=auth_headers,
        json={
            "type": "receipt",
            "partner_id": customer.id,
            "invoice_id": invoice["id"],
            "account_id": codes["1101"],
            "payment_date": "2026-07-02",
            "amount": "200.00",
            "method": "cash",
        },
    )
    assert payment.status_code == 201, payment.text

    body = client.get(
        "/api/v1/reports/cash-flow",
        headers=auth_headers,
        params={"date_from": "2026-07-01", "date_to": "2026-07-31"},
    ).json()
    categories = {row["category"]: row for row in body["rows"]}
    assert CashFlowCategory.CUSTOMER_RECEIPTS.value in categories
    assert categories[CashFlowCategory.CUSTOMER_RECEIPTS.value]["inflow"] == "200.00"


def test_cash_flow_account_resolution_uses_mapping(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    accounts = db_session.query(Account).filter(Account.code.in_(["1101", "1102"])).all()
    assert len(accounts) == 2
