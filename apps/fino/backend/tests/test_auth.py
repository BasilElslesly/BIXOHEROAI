"""اختبارات المصادقة والصلاحيات."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.db.session import SessionLocal
from app.models.system import User


def test_health_is_public(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_login_success_and_me(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login", json={"username": "test_admin", "password": "TestPassw0rd!"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["role"] == "admin"
    assert body["refresh_token"]

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["username"] == "test_admin"


def test_login_with_wrong_password_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login", json={"username": "test_admin", "password": "wrong-password"}
    )
    assert response.status_code == 401
    assert "refresh_token" not in response.json()


def test_protected_endpoint_requires_token(client: TestClient) -> None:
    response = client.get("/api/v1/accounts")
    assert response.status_code == 401


def test_tampered_token_is_rejected(client: TestClient, admin_token: str) -> None:
    tampered = admin_token[:-3] + "aaa"
    response = client.get("/api/v1/accounts", headers={"Authorization": f"Bearer {tampered}"})
    assert response.status_code == 401


def test_refresh_rotates_token(client: TestClient) -> None:
    login = client.post(
        "/api/v1/auth/login", json={"username": "test_admin", "password": "TestPassw0rd!"}
    )
    refresh_token = login.json()["refresh_token"]

    refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert refreshed.status_code == 200
    assert refreshed.json()["access_token"] != login.json()["access_token"]

    # الرمز القديم يجب أن يُبطَل بعد التدوير
    replay = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert replay.status_code == 401


def test_disabled_user_cannot_login(client: TestClient) -> None:
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "test_cashier").first()
        user.is_active = False
        db.commit()
    try:
        response = client.post(
            "/api/v1/auth/login", json={"username": "test_cashier", "password": "TestPassw0rd!"}
        )
        # رسالة موحّدة مع بقية حالات الفشل حتى لا يُكشف وجود الحساب
        assert response.status_code == 401
        assert response.json()["detail"] == "بيانات الاعتماد غير صحيحة"
    finally:
        with SessionLocal() as db:
            user = db.query(User).filter(User.username == "test_cashier").first()
            user.is_active = True
            db.commit()


def test_cashier_cannot_manage_users(client: TestClient, cashier_token: str) -> None:
    response = client.get(
        "/api/v1/users", headers={"Authorization": f"Bearer {cashier_token}"}
    )
    assert response.status_code == 403


def test_admin_can_manage_users(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.get("/api/v1/users", headers=auth_headers)
    assert response.status_code == 200
    assert any(row["username"] == "test_admin" for row in response.json())


def test_password_hashing_is_not_reversible() -> None:
    from app.core.security import hash_password, verify_password

    hashed = hash_password("secret-password")
    assert "secret-password" not in hashed
    assert verify_password("secret-password", hashed)
    assert not verify_password("other-password", hashed)
