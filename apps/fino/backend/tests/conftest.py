"""إعدادات الاختبارات: قاعدة SQLite مؤقتة لكل جلسة + تهيئة البيانات المرجعية."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

# يجب ضبط البيئة قبل استيراد التطبيق (الإعدادات تُقرأ مرة واحدة عند الاستيراد)
_TMP_DIR = Path(tempfile.mkdtemp(prefix="fino-tests-"))
os.environ.setdefault("FINO_DATABASE_URL", f"sqlite+pysqlite:///{_TMP_DIR / 'fino-test.db'}")
os.environ.setdefault("FINO_ENVIRONMENT", "test")
os.environ.setdefault("FINO_SECRET_KEY", "test-secret-key-for-unit-tests-only-0123456789")

from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.db.seed import seed_reference_data
from app.db.session import Base, SessionLocal, engine
from app.main import app
from app.models.system import User, UserRole


@pytest.fixture(scope="session", autouse=True)
def _database() -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_reference_data(db)
        if db.query(User).filter(User.username == "test_admin").first() is None:
            db.add(
                User(
                    username="test_admin",
                    full_name="مدير الاختبار",
                    role=UserRole.ADMIN,
                    password_hash=hash_password("TestPassw0rd!"),
                )
            )
            db.add(
                User(
                    username="test_cashier",
                    full_name="كاشير الاختبار",
                    role=UserRole.CASHIER,
                    password_hash=hash_password("TestPassw0rd!"),
                )
            )
        db.commit()


@pytest.fixture()
def db_session():
    """جلسة نظيفة: تُحذف بيانات العمل بين الاختبارات مع بقاء حسابات المستخدمين والبيانات المرجعية."""
    from app.models.accounting import Journal, JournalLine, Period
    from app.models.party import (
        Category,
        InventoryMove,
        Invoice,
        InvoiceLine,
        Partner,
        Payment,
        Product,
    )
    from app.models.system import AuditLog, Setting

    with SessionLocal() as session:
        yield session
        session.query(InventoryMove).delete()
        session.query(Payment).delete()
        session.query(InvoiceLine).delete()
        session.query(Invoice).delete()
        session.query(JournalLine).delete()
        session.query(Journal).delete()
        session.query(Period).delete()
        session.query(Product).delete()
        session.query(Partner).delete()
        session.query(Category).delete()
        session.query(AuditLog).delete()
        session.query(Setting).delete()
        session.commit()
    with SessionLocal() as session:
        seed_reference_data(session)


@pytest.fixture()
def client(_database) -> TestClient:
    return TestClient(app)


@pytest.fixture()
def admin_token(client: TestClient) -> str:
    response = client.post(
        "/api/v1/auth/login", json={"username": "test_admin", "password": "TestPassw0rd!"}
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


@pytest.fixture()
def cashier_token(client: TestClient) -> str:
    response = client.post(
        "/api/v1/auth/login", json={"username": "test_cashier", "password": "TestPassw0rd!"}
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


@pytest.fixture()
def auth_headers(admin_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {admin_token}"}
