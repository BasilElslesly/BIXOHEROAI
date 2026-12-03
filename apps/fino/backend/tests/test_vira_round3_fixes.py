"""اختبارات إصلاحات الجولة الثالثة من المراجعة الأمنية (VIRA)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.rate_limit import should_log_audit


def test_double_reversal_is_blocked(client: TestClient, auth_headers: dict[str, str]) -> None:
    """لا يجوز عكس القيد مرتين (N10-R1)."""
    accounts = client.get("/api/v1/accounts", headers=auth_headers).json()
    codes = {row["code"]: row["id"] for row in accounts}
    journal = client.post(
        "/api/v1/journals",
        headers=auth_headers,
        json={
            "entry_date": "2026-08-01",
            "lines": [
                {"account_id": codes["1101"], "debit": "40.00"},
                {"account_id": codes["4001"], "credit": "40.00"},
            ],
        },
    )
    assert journal.status_code == 201, journal.text
    journal_id = journal.json()["id"]

    first = client.post(f"/api/v1/journals/{journal_id}/reverse", headers=auth_headers)
    assert first.status_code == 200, first.text

    second = client.post(f"/api/v1/journals/{journal_id}/reverse", headers=auth_headers)
    assert second.status_code == 400
    assert "معكوس" in second.json()["detail"]


def test_financial_audit_events_include_ip(client: TestClient, auth_headers: dict[str, str]) -> None:
    """أحداث التدقيق المالي تسجّل عنوان IP (N10-R2)."""
    accounts = client.get("/api/v1/accounts", headers=auth_headers).json()
    codes = {row["code"]: row["id"] for row in accounts}
    journal = client.post(
        "/api/v1/journals",
        headers=auth_headers,
        json={
            "entry_date": "2026-08-02",
            "lines": [
                {"account_id": codes["1101"], "debit": "15.00"},
                {"account_id": codes["4001"], "credit": "15.00"},
            ],
        },
    )
    assert journal.status_code == 201

    logs = client.get(
        "/api/v1/audit-logs", headers=auth_headers, params={"action": "journal.create"}
    ).json()
    assert logs
    assert any(row["ip_address"] for row in logs), "حدث التدقيق بلا عنوان IP"


def test_audit_throttle_limits_repeated_events() -> None:
    """خنق كتابة أحداث التدقيق المتكررة (N10-R3)."""
    key = "rate_limited|test-ip"
    assert should_log_audit(key) is True
    assert should_log_audit(key) is False
    # مفتاح مختلف يُسمح به
    assert should_log_audit("rate_limited|other-ip") is True


def test_logout_requires_refresh_token_in_body(client: TestClient) -> None:
    """الخروج بدون جسم الطلب لا يُعيد 204 صامتًا بلا إبطال (N10-R4)."""
    login = client.post(
        "/api/v1/auth/login", json={"username": "test_admin", "password": "TestPassw0rd!"}
    ).json()
    response = client.post("/api/v1/auth/logout")
    assert response.status_code == 422
    # الرمز ما زال صالحًا (لم يُبطَل خطأً)
    refreshed = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": login["refresh_token"]}
    )
    assert refreshed.status_code == 200
