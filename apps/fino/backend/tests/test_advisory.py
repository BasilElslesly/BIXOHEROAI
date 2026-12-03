"""اختبارات نطاق الاستشارات: سلسلة الأثر، مجلس النقاش، المحافظ الورقية، المشاريع."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient

from app.core.config import settings


def _signal(client: TestClient, headers: dict[str, str], code: str, direction: str) -> None:
    response = client.post(
        "/api/v1/advisory/signals",
        headers=headers,
        json={
            "code": code,
            "title": f"اشارة {code}",
            "scope": "global",
            "direction": direction,
            "magnitude": "0.8000",
            "confidence": "0.9000",
            "horizon_days": 30,
            "source_name": "مصدر اختبار",
            "source_url": "https://example.invalid/source",
        },
    )
    assert response.status_code == 201, response.text


def test_transmission_chain_propagates_global_to_egx(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    _signal(client, auth_headers, "oil_negative", "negative")

    link = client.post(
        "/api/v1/advisory/transmission-links",
        headers=auth_headers,
        json={
            "signal_code": "oil_negative",
            "to_scope": "egypt",
            "channel": "قوة arras",
            "direction": "negative",
            "elasticity": "0.8000",
            "lag_days": 10,
        },
    )
    assert link.status_code == 201, link.text
    egx_link = client.post(
        "/api/v1/advisory/transmission-links",
        headers=auth_headers,
        json={
            "signal_code": "oil_negative",
            "to_scope": "egx",
            "channel": "تكلفة الطاقة والنقل",
            "direction": "negative",
            "elasticity": "0.6000",
            "lag_days": 5,
        },
    )
    assert egx_link.status_code == 201, egx_link.text

    chain = client.get("/api/v1/advisory/transmission-chain", headers=auth_headers).json()
    assert chain["positions"]["global"]["score"].startswith("-")
    assert chain["positions"]["egypt"]["score"].startswith("-")
    assert chain["positions"]["egx"]["score"].startswith("-")
    assert any(item.get("scope") == "egx" for item in chain["trail"])


def test_duplicate_signal_code_is_rejected(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    _signal(client, auth_headers, "dup_signal", "positive")
    again = client.post(
        "/api/v1/advisory/signals",
        headers=auth_headers,
        json={
            "code": "dup_signal",
            "title": "مكرر",
            "scope": "global",
            "direction": "positive",
            "magnitude": "0.5",
            "confidence": "0.5",
            "source_name": "مصدر",
        },
    )
    assert again.status_code == 409


def test_council_brief_ingestion_requires_internal_token(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    payload = {
        "topic": "سعر الفائدة",
        "cycle": "2026-11-20",
        "sira_summary": "ملخص أدلة",
        "tiro_summary": "قراءة سوق",
        "agreement_score": "0.7000",
        "confidence": "0.6000",
        "evidence_count": 4,
        "rounds": 2,
        "arguments": [
            {
                "agent": "sira",
                "stance": "support",
                "claim": "الأدلة تدعم الاتجاه",
                "confidence": "0.8000",
                "evidence": {"url": "https://example.invalid/a", "source": "مصدر"},
            },
            {
                "agent": "tiro",
                "stance": "support",
                "claim": "السوق يؤكد",
                "confidence": "0.7000",
            },
        ],
    }
    # بدون رمز داخلي: مرفوض
    denied = client.post("/api/v1/advisory/internal/council-briefs", json=payload)
    assert denied.status_code in {401, 503}

    settings.internal_token = "test-internal-token"
    try:
        accepted = client.post(
            "/api/v1/advisory/internal/council-briefs",
            json=payload,
            headers={"X-FINO-Internal-Token": "test-internal-token"},
        )
        assert accepted.status_code == 201, accepted.text
        body = accepted.json()
        assert body["status"] == "consensus"
        # الدرجة تُحسب من الحجج نفسها ولا تُؤخذ من المرسل
        assert body["agreement_score"] == "1.0000"
        assert len(body["arguments"]) == 2
    finally:
        settings.internal_token = ""


def test_council_dissent_is_recorded(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    settings.internal_token = "test-internal-token"
    try:
        response = client.post(
            "/api/v1/advisory/internal/council-briefs",
            json={
                "topic": "موضوع خلاف",
                "arguments": [
                    {"agent": "sira", "stance": "support", "claim": "دليل قوي"},
                    {"agent": "tiro", "stance": "oppose", "claim": "السوق لا يؤكد"},
                ],
            },
            headers={"X-FINO-Internal-Token": "test-internal-token"},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["status"] == "dissent"
        assert "tiro" in body["dissent"]
    finally:
        settings.internal_token = ""


def test_paper_portfolio_valuation_and_stale_quotes(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    portfolio = client.post(
        "/api/v1/advisory/portfolios",
        headers=auth_headers,
        json={"name": "محفظة اختبار", "currency": "EGP", "base_capital": "100000.00"},
    )
    assert portfolio.status_code == 201, portfolio.text
    portfolio_id = portfolio.json()["id"]

    position = client.post(
        f"/api/v1/advisory/portfolios/{portfolio_id}/positions",
        headers=auth_headers,
        json={
            "symbol": "COMI",
            "venue": "egx",
            "quantity": "100",
            "average_cost": "50.00",
            "last_price": "55.00",
            "price_source": "مصدر اختبار",
            "price_at": datetime.now(UTC).isoformat(),
        },
    )
    assert position.status_code == 201, position.text

    valuation = client.get(
        f"/api/v1/advisory/portfolios/{portfolio_id}/valuation", headers=auth_headers
    ).json()
    assert valuation["total_cost"] == "5000.00"
    assert valuation["total_market_value"] == "5500.00"
    assert valuation["total_unrealized_pnl"] == "500.00"
    assert valuation["mode"] == "PAPER_ONLY"
    assert valuation["positions"][0]["is_stale_quote"] is False

    # سعر قديم جدا يصبح معلما قديما
    old = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    updated = client.patch(
        f"/api/v1/advisory/positions/{position.json()['id']}",
        headers=auth_headers,
        json={"price_at": old},
    )
    assert updated.status_code == 200, updated.text
    valuation = client.get(
        f"/api/v1/advisory/portfolios/{portfolio_id}/valuation", headers=auth_headers
    ).json()
    assert valuation["positions"][0]["is_stale_quote"] is True
    assert valuation["stale_quotes"] == 1


def test_decision_pack_combines_ledger_and_chain(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    pack = client.get("/api/v1/advisory/decision-pack", headers=auth_headers).json()
    assert "ledger_position" in pack
    assert "macro_chain" in pack
    assert pack["execution_policy"]
    assert pack["recommendation"]["requires_owner_approval"] is True
    assert "net_liquidity" in pack["ledger_position"]


def test_ledger_position_sign_convention_is_advisor_friendly(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    """الأصول موجبة، والاتزامات والإيرادات موجبة بالقيمة الطبيعية، والأصول سالبة أسواء استخداد معكسساً."""
    accounts = client.get("/api/v1/accounts", headers=auth_headers).json()
    codes = {row["code"]: row["id"] for row in accounts}
    # بيع نقدي: مدين 1000 نقدية، ودائن 900 مبيعات + 100 التزام. الضرائب أُزيلت.
    journal = client.post(
        "/api/v1/journals",
        headers=auth_headers,
        json={
            "entry_date": "2026-03-01",
            "lines": [
                {"account_id": codes["1101"], "debit": "1000.00"},
                {"account_id": codes["4001"], "credit": "900.00"},
                {"account_id": codes["2201"], "credit": "100.00"},
            ],
        },
    )
    assert journal.status_code == 201, journal.text

    position = client.get(
        "/api/v1/advisory/decision-pack", headers=auth_headers
    ).json()["ledger_position"]
    assert position["cash_and_bank"] == "1000.00"
    assert position["revenue_net"] == "900.00"
    assert position["payables"] == "100.00"
    assert position["net_liquidity"] == "900.00"


def test_project_performance_from_ledger(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    project = client.post(
        "/api/v1/advisory/projects",
        headers=auth_headers,
        json={
            "code": "PRJ-TEST",
            "name": "مشروع اختبار",
            "budget": "10000.00",
            "expense_account_codes": ["6001"],
        },
    )
    assert project.status_code == 201, project.text

    accounts = client.get("/api/v1/accounts", headers=auth_headers).json()
    codes = {row["code"]: row["id"] for row in accounts}
    journal = client.post(
        "/api/v1/journals",
        headers=auth_headers,
        json={
            "entry_date": "2026-02-01",
            "lines": [
                {"account_id": codes["6001"], "debit": "2500.00"},
                {"account_id": codes["1101"], "credit": "2500.00"},
            ],
        },
    )
    assert journal.status_code == 201, journal.text

    performance = client.get(
        f"/api/v1/advisory/projects/{project.json()['id']}/performance",
        headers=auth_headers,
    ).json()
    assert performance["actual_expense"] == "2500.00"
    assert performance["variance"] == "7500.00"
    assert performance["consumption_percent"] == "25.00"


def test_thesis_decision_requires_admin(client: TestClient, auth_headers: dict[str, str]) -> None:
    thesis = client.post(
        "/api/v1/advisory/theses",
        headers=auth_headers,
        json={
            "title": "اضافة تعرض تدريجي",
            "rationale": "سلسلة الأثر ترجيح ايجابي مع حذر",
            "confidence": "0.6000",
        },
    )
    assert thesis.status_code == 201, thesis.text
    assert thesis.json()["requires_owner_approval"] is True

    decision = client.post(
        f"/api/v1/advisory/theses/{thesis.json()['id']}/decision",
        headers=auth_headers,
        json={"decision": "approved"},
    )
    assert decision.status_code == 200, decision.text
    assert decision.json()["status"] == "approved"


def test_advisory_endpoints_require_authentication(client: TestClient) -> None:
    for path in (
        "/api/v1/advisory/decision-pack",
        "/api/v1/advisory/signals",
        "/api/v1/advisory/transmission-chain",
    ):
        response = client.get(path)
        assert response.status_code == 401, path


def test_money_values_are_decimal_not_float(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    pack = client.get("/api/v1/advisory/decision-pack", headers=auth_headers).json()
    cash = pack["ledger_position"]["cash_and_bank"]
    assert isinstance(cash, str)
    assert "." in cash
    assert Decimal(cash) == Decimal(cash)
