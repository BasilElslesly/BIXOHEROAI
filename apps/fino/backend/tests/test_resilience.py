"""اختبارات المتانة: عكس القيود، تعارض الترقيم المتزامن، وحدود القوائم."""

from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.party import Product
from app.services import numbering


def _accounts(client: TestClient, headers: dict[str, str]) -> dict[str, int]:
    rows = client.get("/api/v1/accounts", headers=headers).json()
    return {row["code"]: row["id"] for row in rows}


def test_reverse_journal_endpoint_works(client: TestClient, auth_headers: dict[str, str]) -> None:
    """عكس قيد مُرحَّل يعمل ويعطي قيدًا معاكسًا (اكتشاف VIRA N1)."""
    codes = _accounts(client, auth_headers)
    created = client.post(
        "/api/v1/journals",
        headers=auth_headers,
        json={
            "entry_date": "2026-03-01",
            "description": "قيد قبل العكس",
            "lines": [
                {"account_id": codes["1101"], "debit": "120.00"},
                {"account_id": codes["4001"], "credit": "120.00"},
            ],
        },
    )
    assert created.status_code == 201, created.text
    journal_id = created.json()["id"]

    reversal = client.post(f"/api/v1/journals/{journal_id}/reverse", headers=auth_headers)
    assert reversal.status_code == 200, reversal.text
    body = reversal.json()
    assert body["is_reversal"] is True
    assert body["reverses_journal_id"] == journal_id
    debit = sum(Decimal(line["debit"]) for line in body["lines"])
    credit = sum(Decimal(line["credit"]) for line in body["lines"])
    assert debit == credit == Decimal("120.00")


def test_journal_number_collision_is_retried(
    db_session: Session, monkeypatch, auth_headers: dict[str, str]
) -> None:
    """عند تعارض رقم القيد تُعاد المحاولة دون فقدان عمل الفاعل (تراجع إلى savepoint)."""
    from app.models.accounting import Account
    from app.services.posting import LineInput, create_journal

    codes = {acc.code: acc.id for acc in db_session.query(Account).all()}
    existing = create_journal(
        db_session,
        entry_date=__import__("datetime").date.today(),
        journal_type=__import__(
            "app.models.accounting", fromlist=["JournalType"]
        ).JournalType.GENERAL,
        lines=[
            LineInput(codes["1101"], debit="10.00"),
            LineInput(codes["4001"], credit="10.00"),
        ],
    )
    db_session.commit()
    duplicate_number = existing.number

    calls = {"count": 0}
    original = numbering.next_journal_number

    def flaky(db, entry_date=None):
        calls["count"] += 1
        if calls["count"] == 1:
            return duplicate_number  # تعارض مقصود
        return original(db, entry_date)

    monkeypatch.setattr(numbering, "next_journal_number", flaky)

    # عمل سابق في نفس الجلسة يجب ألا يضيع عند إعادة المحاولة
    product = Product(sku="SAVEPOINT-1", name="صنف اختبار الحفظ")
    db_session.add(product)
    db_session.flush()

    journal = create_journal(
        db_session,
        entry_date=__import__("datetime").date.today(),
        journal_type=__import__(
            "app.models.accounting", fromlist=["JournalType"]
        ).JournalType.GENERAL,
        lines=[
            LineInput(codes["1101"], debit="20.00"),
            LineInput(codes["4001"], credit="20.00"),
        ],
    )
    db_session.commit()

    assert calls["count"] >= 2
    assert journal.number != duplicate_number
    # المنتج أُضيف قبل إعادة المحاولة ولا يزال موجودًا
    assert db_session.query(Product).filter(Product.sku == "SAVEPOINT-1").one() is not None


def test_tax_domain_is_removed(client: TestClient, auth_headers: dict[str, str]) -> None:
    """الضرائب أُزيلت بقرار المالك: لا مسار /taxes ولا حقول ضريبة في المنتجات."""
    response = client.get("/api/v1/taxes", headers=auth_headers)
    assert response.status_code == 404

    created = client.post(
        "/api/v1/products",
        headers=auth_headers,
        json={"sku": "NO-TAX-1", "name": "صنف بلا ضريبة", "sale_price": "10.00", "cost_price": "5.00"},
    )
    assert created.status_code == 201, created.text
    assert "tax_id" not in created.json()
    assert "tax_total" not in created.json()


def test_lists_support_pagination(client: TestClient, auth_headers: dict[str, str]) -> None:
    """قوائم الدليل والتصنيفات تدعم limit/offset."""
    accounts = client.get("/api/v1/accounts", headers=auth_headers, params={"limit": 3}).json()
    assert len(accounts) <= 3
    page2 = client.get("/api/v1/accounts", headers=auth_headers, params={"limit": 3, "offset": 3}).json()
    assert len(page2) <= 3
    assert {row["id"] for row in accounts}.isdisjoint({row["id"] for row in page2})


def test_journal_concurrent_numbering_is_unique(db_session: Session) -> None:
    """أرقام القيود المتتابعة فريدة ولا تتكرر."""
    from app.models.accounting import Account, Journal
    from app.services.posting import LineInput, create_journal

    codes = {acc.code: acc.id for acc in db_session.query(Account).all()}
    numbers = []
    for _ in range(5):
        journal = create_journal(
            db_session,
            entry_date=__import__("datetime").date.today(),
            journal_type=__import__(
                "app.models.accounting", fromlist=["JournalType"]
            ).JournalType.GENERAL,
            lines=[
                LineInput(codes["1101"], debit="5.00"),
                LineInput(codes["4001"], credit="5.00"),
            ],
        )
        db_session.commit()
        numbers.append(journal.number)
    assert len(set(numbers)) == len(numbers)
    assert db_session.query(Journal).count() == len(numbers)
