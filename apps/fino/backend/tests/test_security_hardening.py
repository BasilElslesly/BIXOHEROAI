"""اختبارات إصلاحات المراجعة الأمنية (VIRA) — 2026-11-20."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_login_rate_limit_blocks_after_repeated_failures(client: TestClient) -> None:
    """بعد عدة محاولات فاشلة يُمنع تسجيل الدخول مؤقتًا (429)."""
    from app.core.rate_limit import login_limiter

    login_limiter.reset("testclient|rate-limit-user")
    statuses = []
    for _ in range(7):
        response = client.post(
            "/api/v1/auth/login", json={"username": "rate-limit-user", "password": "wrong-pass"}
        )
        statuses.append(response.status_code)
    assert 429 in statuses, statuses
    login_limiter.purge_expired()


def test_login_failure_message_is_generic(client: TestClient) -> None:
    """لا يُكشف وجود الحساب من اختلاف الرسالة (تعداد المستخدمين)."""
    unknown = client.post(
        "/api/v1/auth/login", json={"username": "no-such-user-at-all", "password": "wrong-pass"}
    )
    assert unknown.status_code == 401
    assert unknown.json()["detail"] == "بيانات الاعتماد غير صحيحة"


def test_account_mapping_rejects_unknown_account(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.put(
        "/api/v1/settings/account-mapping/account.cash", params={"value": "NOPE"}, headers=auth_headers
    )
    assert response.status_code == 400
    assert "NOPE" in response.json()["detail"]


def test_account_mapping_accepts_existing_account(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.put(
        "/api/v1/settings/account-mapping/account.cash", params={"value": "1101"}, headers=auth_headers
    )
    assert response.status_code == 200
    assert response.json()["account.cash"] == "1101"


def test_negative_limit_returns_422_not_500(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.get("/api/v1/products", headers=auth_headers, params={"limit": -1})
    assert response.status_code == 422


def test_invalid_date_returns_422_not_500(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.get("/api/v1/invoices", headers=auth_headers, params={"date_from": "not-a-date"})
    assert response.status_code == 422


def test_logout_accepts_token_in_body(client: TestClient) -> None:
    login = client.post(
        "/api/v1/auth/login", json={"username": "test_admin", "password": "TestPassw0rd!"}
    ).json()
    response = client.post(
        "/api/v1/auth/logout", json={"refresh_token": login["refresh_token"]}
    )
    assert response.status_code == 204
    replay = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": login["refresh_token"]}
    )
    assert replay.status_code == 401


def test_spoofed_forwarded_for_is_not_trusted(client: TestClient) -> None:
    """عنوان X-Forwarded-For المزوّر لا يُسجَّل افتراضيًا."""
    from app.core.config import settings

    response = client.post(
        "/api/v1/auth/login",
        json={"username": "test_admin", "password": "wrong-pass"},
        headers={"X-Forwarded-For": "8.8.8.8"},
    )
    assert response.status_code == 401

    logs = client.get(
        "/api/v1/audit-logs",
        headers={"Authorization": "Bearer " + _admin_token(client)},
        params={"action": "auth.login_failed"},
    ).json()
    assert logs
    ip_values = {row["ip_address"] for row in logs}
    if settings.trust_proxy_headers:
        assert "8.8.8.8" in ip_values
    else:
        assert "8.8.8.8" not in ip_values


def _admin_token(client: TestClient) -> str:
    return client.post(
        "/api/v1/auth/login", json={"username": "test_admin", "password": "TestPassw0rd!"}
    ).json()["access_token"]
