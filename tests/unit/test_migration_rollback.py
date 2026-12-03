"""اختبار Migration V2 وخطة التراجع (شرط المالك، المرحلة 4 — بند 3).

- لا DROP ... CASCADE: التراجع بترتيب الاعتماديات (الأبناء أولًا).
- بيانات قائمة لا تُمس: basillio_delegations تبقى سليمة بعد التراجع.
- إعادة التطبيق تعمل بعد التراجع (migration idempotent).
"""
from __future__ import annotations

import sys
import uuid
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app import basillio_planner_schema as bps  # noqa: E402
from app import delegation_ledger as dl  # noqa: E402
from app import delegation_verification as dv  # noqa: E402

from tests.unit import testdb as _testdb

ADMIN_URL = _testdb.ADMIN_URL

#: ترتيب التراجع المعتمد: الأبناء ثم الآباء — بلا CASCADE
ROLLBACK_ORDER = (
    "verification_evidence",          # ← delegation_verifications(id)
    "delegation_revisions",           # ← delegation_verifications(id)
    "delegation_retry_counters",      # ← basillio_delegations(delegation_id)
    "delegation_verifications",       # ← basillio_delegations(delegation_id)
)


@pytest.fixture()
def db_url():
    dbname = f"migration_rollback_test_{uuid.uuid4().hex[:8]}"
    admin = psycopg.connect(ADMIN_URL, autocommit=True)
    with admin.cursor() as cur:
        cur.execute(f'CREATE DATABASE "{dbname}"')
    admin.close()
    url = f"postgresql:///{dbname}?user=basil"
    dl.ensure_schema(url)
    dl.ensure_event_schema(url)
    dv.ensure_schema(url)
    yield url
    admin = psycopg.connect(ADMIN_URL, autocommit=True)
    with admin.cursor() as cur:
        cur.execute(f'DROP DATABASE "{dbname}" WITH (FORCE)')
    admin.close()


def _tables(db_url: str) -> set[str]:
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema='public'")
            return {r[0] for r in cur.fetchall()}


def test_rollback_without_cascade_in_dependency_order(db_url):
    # بيانات قائمة قبل التراجع
    run_id = "mr-1"
    delegation_id = dl.start_delegation(run_id, "t:mr", "bixo", "coding", "مهمة التراجع",
                                        database_url=db_url)
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO delegation_verifications (delegation_id, run_id,"
                " verifier_agent, executor_agent, task_kind) "
                "VALUES (%s, %s, 'niro', 'bixo', 'coding')",
                (delegation_id, run_id))
        conn.commit()

    # التراجع بالترتيب: كل DROP تحذف اعتمادياته أولًا — بلا CASCADE
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            for table in ROLLBACK_ORDER:
                cur.execute(f"DROP TABLE IF EXISTS {table}")
        conn.commit()

    tables = _tables(db_url)
    assert not ({"delegation_verifications", "verification_evidence",
                 "delegation_revisions", "delegation_retry_counters"} & tables)
    # بيانات قائمة سليمة: صف التفويض وأحداثه لم يُمسّا
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM basillio_delegations WHERE delegation_id=%s",
                        (delegation_id,))
            assert cur.fetchone()[0] == 1
            cur.execute("SELECT count(*) FROM basillio_delegation_events WHERE delegation_id=%s",
                        (delegation_id,))
            assert cur.fetchone()[0] >= 1  # أحداث الإصلاح 1 سليمة


def test_reapply_after_rollback_is_clean(db_url):
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            for table in ROLLBACK_ORDER:
                cur.execute(f"DROP TABLE IF EXISTS {table}")
        conn.commit()
    # إعادة التطبيق بعد التراجع تعمل (idempotent) والتراجع ممكن ثانية
    assert dv.ensure_schema(db_url) is True
    assert dv.ensure_schema(db_url) is True
    assert set(ROLLBACK_ORDER) <= _tables(db_url)


def test_v2_event_constraint_migration_applies_and_reverts(dsn_tmp=None):
    """V2 (توسيع أحداث الإغلاق): تُطبَّق وتُتراجع بلا CASCADE وبلا فقد بيانات."""
    dbname = f"migration_v2_test_{uuid.uuid4().hex[:8]}"
    admin = psycopg.connect(ADMIN_URL, autocommit=True)
    with admin.cursor() as cur:
        cur.execute(f'CREATE DATABASE "{dbname}"')
    admin.close()
    url = f"postgresql:///{dbname}?user=basil"
    try:
        applied = psycopg.connect(url)
        with applied as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")  # صلاحية الاتصال
        applied.close()
        # تطبيق V1+V2 عبر آلية النسخ
        import asyncio

        applied_result = asyncio.run(bps.ensure_basillio_plan_schema(url))
        assert "V2__plan_closure_event" in applied_result
        # الحدث الجديد مقبول فعلًا
        with psycopg.connect(url) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT plan_id FROM basillio_plans LIMIT 0")
                cur.execute(
                    "INSERT INTO basillio_task_events(plan_id, actor, event, detail) "
                    "VALUES (gen_random_uuid(), 'test', 'plan_closure_blocked', '{}')")
            conn.commit()
        # التراجع: حذف أحداث V2 المضافة أولًا (خطوة تراجع موثقة) ثم استعادة
        # قيد V1 الأصلي — بلا CASCADE
        with psycopg.connect(url) as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM basillio_task_events WHERE event='plan_closure_blocked'")
            conn.commit()
        with psycopg.connect(url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "ALTER TABLE basillio_task_events "
                    "DROP CONSTRAINT IF EXISTS basillio_task_events_event_check")
                cur.execute(
                    """ALTER TABLE basillio_task_events
                       ADD CONSTRAINT basillio_task_events_event_check CHECK (event IN
                        ('plan_created','plan_approved','plan_paused','plan_resumed','plan_cancelled',
                         'plan_completed','plan_failed',
                         'task_created','dep_added','dep_rejected',
                         'task_ready','task_started','task_succeeded','task_failed',
                         'task_waiting_approval','task_cancelled','task_skipped','task_retried',
                         'execution_claimed','heartbeat','lease_recovered',
                         'stale_result_rejected','result_verified'))""")
                cur.execute("DELETE FROM basillio_schema_migrations WHERE version='V2__plan_closure_event'")
            conn.commit()
        with pytest.raises(psycopg.errors.CheckViolation):
            with psycopg.connect(url) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO basillio_task_events(plan_id, actor, event, detail) "
                        "VALUES (gen_random_uuid(), 'test', 'plan_closure_blocked', '{}')")
                conn.commit()
    finally:
        admin = psycopg.connect(ADMIN_URL, autocommit=True)
        with admin.cursor() as cur:
            cur.execute(f'DROP DATABASE "{dbname}" WITH (FORCE)')
        admin.close()
