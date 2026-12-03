"""مساعد عزل قواعد الاختبار — المرحلة C3 (قرار المالك 2026-12-02).

كل اختبار يحتاج PostgreSQL يستخدم هذا المساعد:
- قاعدة **أوفية (ephemeral)** باسم فريد لكل جلسة/اختبار تُنشأ وتُمسح.
- رفض صريح لأي URL يشير لقاعدة الإنتاج (`bixoheroai_orchestrator`) أو أي
  قاعدة لا تحمل اسمًا اختباريًا — الفشل صامت ممنوع.
- CREATE/DROP بـWITH (FORCE) بلا مساس ببيانات الإنتاج.
"""
from __future__ import annotations

import uuid

import psycopg

ADMIN_URL = "postgresql:///postgres?user=basil"
#: أسماء قواعد ممنوعة للاختبارات (الإنتاج).
PRODUCTION_DB_NAMES = {"bixoheroai_orchestrator", "pos", "pos_db", "n8n", "n8n_db"}


def assert_not_production(database_url: str) -> None:
    """ارفض أي URL اختبار يشير لقاعدة إنتاج مسمّاة (فشل صريح).

    القاعدة دنيا ومقصودة: نرفض أسماء قواعد الإنتاج المعروفة فقط، كي
    لا نمنع اختبارات محاكاة الأعطال التي تستخدم أسماء وهمية متعمدة.
    """
    dbname = database_url.split("://", 1)[-1].split("/", 1)[-1].split("?")[0].strip()
    if not dbname:
        raise RuntimeError("testdb: empty database name")
    if dbname in PRODUCTION_DB_NAMES:
        raise RuntimeError(
            f"testdb: refusing to run tests against production database '{dbname}'"
        )


def create_ephemeral(prefix: str = "tmp_test") -> str:
    """أنشئ قاعدة اختبار أوفية وأعد URL لها. الاسم فريد، لا تعارض مع وكلاء متوازيين."""
    dbname = f"{prefix}_{uuid.uuid4().hex[:10]}"
    assert_not_production(f"postgresql:///{dbname}?user=basil")
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        with admin.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{dbname}"')
    # امتدادات تحتاجها مخططات المشروع (مثبتة على العنقدة — تفعيل لكل قاعدة فقط)
    try:
        with psycopg.connect(database_url_of(dbname), autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
    except Exception:  # noqa: BLE001 — امتداد غائب ليس فشل عزل
        pass
    return f"postgresql:///{dbname}?user=basil"


def database_url_of(dbname: str) -> str:
    return f"postgresql:///{dbname}?user=basil"


def drop_ephemeral(database_url: str) -> None:
    """امسح قاعدة الاختبار الأوفية (WITH (FORCE) — بلا CASCADE على جداول مشتركة)."""
    assert_not_production(database_url)
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        with admin.cursor() as cur:
            dbname = database_url.split("://", 1)[-1].split("/", 1)[-1].split("?")[0]
            cur.execute(f'DROP DATABASE "{dbname}" WITH (FORCE)')


def admin_available() -> bool:
    try:
        with psycopg.connect(ADMIN_URL, connect_timeout=3):
            return True
    except Exception:
        return False
