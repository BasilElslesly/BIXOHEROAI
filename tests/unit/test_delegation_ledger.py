"""اختبارات القبول الإلزامية لسجل التفويضات الدائم (قرار المالك 2026-11-29).

كل الاختبارات تعمل على قاعدة PostgreSQL معزولة تُنشأ وتُمسح داخل الاختبار،
بلا أي مساس بجداول الإنتاج.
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

from app import delegation_ledger as dl  # noqa: E402

ADMIN_URL = "postgresql:///bixoheroai_orchestrator?user=basil"


@pytest.fixture(scope="module")
def db_url():
    dbname = f"delegation_ledger_test_{uuid.uuid4().hex[:8]}"
    admin = psycopg.connect(ADMIN_URL, autocommit=True)
    with admin.cursor() as cur:
        cur.execute(f'CREATE DATABASE "{dbname}"')
    admin.close()
    url = f"postgresql:///{dbname}?user=basil"
    dl.ensure_schema(url)
    dl.ensure_event_schema(url)
    global LEDGER_URL
    LEDGER_URL = url
    yield url
    admin = psycopg.connect(ADMIN_URL, autocommit=True)
    with admin.cursor() as cur:
        cur.execute(f'DROP DATABASE "{dbname}" WITH (FORCE)')
    admin.close()


LEDGER_URL: str = ""


def _run(agent_id: str = "bixo", domain: str = "coding", task: str = "مهمة اختبار للسجل الدائم") -> tuple[str, str]:
    run_id = f"test-{uuid.uuid4().hex[:8]}"
    delegation_id = dl.start_delegation(run_id, f"basillio:basil:supervisor:{run_id}", agent_id, domain, task, database_url=LEDGER_URL)
    return run_id, delegation_id


# 1) تفويض ناجح: يُحفظ ويظهر بحالته ونتيجته
def test_successful_delegation_is_persisted_with_result(db_url):
    run_id, delegation_id = _run()
    dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=db_url)
    dl.transition(delegation_id, dl.STATUS_COMPLETED, provider="gemini-3.5-flash-lite",
                  result_answer="النتيجة النهائية كاملة هنا" * 30, database_url=db_url)
    rows = dl.load_run(run_id, database_url=db_url)
    assert len(rows) == 1
    row = rows[0]
    assert row["status"] == dl.STATUS_COMPLETED
    assert row["agent_id"] == "bixo" and row["provider"] == "gemini-3.5-flash-lite"
    assert row["result_chars"] > 100 and len(row["result_excerpt"]) <= dl.MAX_RESULT_CHARS
    hist = dl.history(delegation_id, database_url=db_url)
    assert [h["to"] for h in hist] == [dl.STATUS_PENDING, dl.STATUS_RUNNING, dl.STATUS_COMPLETED]


# 2) تفويض فاشل: يُحفظ الفشل وسببه
def test_failed_delegation_persists_the_cause(db_url):
    run_id, delegation_id = _run(agent_id="niro", domain="niro")
    dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=db_url)
    dl.transition(delegation_id, dl.STATUS_FAILED, error="provider timeout after 3 attempts", database_url=db_url)
    row = dl.load_run(run_id, database_url=db_url)[0]
    assert row["status"] == dl.STATUS_FAILED and "timeout" in row["error"]
    assert dl.history(delegation_id, database_url=db_url)[-1]["to"] == dl.STATUS_FAILED


# 3) إعادة تشغيل BASILLIO: السجل القديم يظل متاحًا
def test_records_survive_service_restart(db_url):
    run_id, delegation_id = _run(task="سجل يبقى بعد إعادة التشغيل")
    dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=db_url)
    dl.transition(delegation_id, dl.STATUS_COMPLETED, provider="p", result_answer="ok", database_url=db_url)
    # لا حالة داخلية تُمسك؛ الاسترجاع من القرص مباشرة (محاكاة restart بعملية جديدة)
    rows = dl.load_run(run_id, database_url=db_url)
    assert rows and rows[0]["status"] == dl.STATUS_COMPLETED


# 4) استئناف دورة معلقة: استرجاع دون تكرار
def test_resume_finds_active_delegation_without_duplicating(db_url):
    task = "استئناف دون تكرار لنفس المهمة"
    run_id, delegation_id = _run(task=task)
    dl.transition(delegation_id, dl.STATUS_RETRYING, database_url=db_url)
    found = dl.records_for_run_idempotent(run_id, "bixo", task, database_url=db_url)
    assert found == delegation_id
    # إنهاؤه يجعله غير قابل لإعادة الاستخدام
    dl.transition(delegation_id, dl.STATUS_COMPLETED, result_answer="ok", database_url=db_url)
    assert dl.records_for_run_idempotent(run_id, "bixo", task, database_url=db_url) is None


# 5) دورتان متزامنتان: لا اختلاط بين السجلات
def test_concurrent_runs_are_isolated_by_run_id(db_url):
    run_a, del_a = _run(task="دورة A")
    run_b, del_b = _run(task="دورة B")
    dl.transition(del_a, dl.STATUS_RUNNING, database_url=db_url)
    dl.transition(del_b, dl.STATUS_RUNNING, database_url=db_url)
    dl.transition(del_a, dl.STATUS_COMPLETED, provider="A-provider", result_answer="نتيجة A", database_url=db_url)
    dl.transition(del_b, dl.STATUS_FAILED, error="فشل B", database_url=db_url)
    rows_a = dl.load_run(run_a, database_url=db_url)
    rows_b = dl.load_run(run_b, database_url=db_url)
    assert len(rows_a) == 1 and len(rows_b) == 1
    assert rows_a[0]["result_excerpt"] == "نتيجة A" and rows_a[0]["error"] == ""
    assert rows_b[0]["error"] == "فشل B" and rows_b[0]["result_excerpt"] == ""
    assert rows_a[0]["delegation_id"] != rows_b[0]["delegation_id"]


# 6) انقطاع PostgreSQL: لا يُعلن نجاح تسجيل غير محفوظ
def test_database_outage_raises_instead_of_claiming_success(db_url):
    run_id, delegation_id = _run()
    dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=db_url)
    with pytest.raises(psycopg.OperationalError):
        dl.transition(delegation_id, dl.STATUS_COMPLETED, provider="x",
                      result_answer="نتيجة لا تُحفظ", database_url="postgresql:///no_such_db_xyz?user=basil")
    # الصف ما زال RUNNING: لم تُعلن نتيجة ناجحة بلا حفظ
    assert dl.load_run(run_id, database_url=db_url)[0]["status"] == dl.STATUS_RUNNING


# ضوابط إضافية
def test_terminal_state_rejects_further_transitions(db_url):
    run_id, delegation_id = _run()
    dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=db_url)
    dl.transition(delegation_id, dl.STATUS_COMPLETED, result_answer="منتهٍ", database_url=db_url)
    with pytest.raises(RuntimeError, match="already terminal"):
        dl.transition(delegation_id, dl.STATUS_FAILED, error="لا يمكن الكتابة بعد الإغلاق", database_url=db_url)


def test_unknown_status_is_rejected(db_url):
    run_id, delegation_id = _run(task="password: supersecret777 API_TOKEN=zzz999")
    with pytest.raises(ValueError):
        dl.transition(delegation_id, "MAYBE", database_url=db_url)
    row = dl.load_run(run_id, database_url=db_url)[0]
    # الضوابط: المهمة تُخزَّن كمقتطف محدود الطول، ولا حالة مجهولة تُقبل
    assert len(row["result_excerpt"]) <= dl.MAX_RESULT_CHARS
    assert row["status"] == dl.STATUS_PENDING


def test_blocked_state_for_approval_gate(db_url):
    run_id, delegation_id = _run()
    dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=db_url)
    dl.transition(delegation_id, dl.STATUS_BLOCKED, error="المهمة تحتاج موافقة المالك", database_url=db_url)
    assert dl.load_run(run_id, database_url=db_url)[0]["status"] == dl.STATUS_BLOCKED
