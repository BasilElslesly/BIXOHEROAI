"""سجل التفويضات الدائم: Postgres مصدر الحقيقة، ContextVar وسيلة وصول محلية.

المواصفة (قرار المالك 2026-11-29):
- كل تفويض له ``delegation_id`` ويرتبط بدورة BASILLIO عبر ``run_id``.
- انتقالات الحالة تُسجَّل كلها (history) لا الحالة الأخيرة فقط:
  PENDING → RUNNING → COMPLETED | FAILED | CANCELLED | BLOCKED | RETRYING
- ``delegations`` ContextVar تبقى كما هي لسريعة الوصول داخل الدورة، لكن
  Postgres هو المرجع الدائم والمسترجع بعد إعادة التشغيل.
- لا تُعلن نتيجة ناجحة إلا بعد تأكيدها من التنفيذ الفعلي، ولا نجاح حفظ
  بلا كتابة مؤكدة (التزام فشل يُرفع كاستثناء).
- لا أسرار ولا محتوى غير ضروري: المهمة تُخزَّن كمقطع أول (كحد أقصى) بلا
  اعتمادات، والنتيجة كحجم ونص أول محدود.
- عزل الدورات: كل استعلام/كتابة مرتبط بـrun_id؛ دورتان متزامنتان لا
  تتشاركان صفًّا ولا عدّادًا.
"""
from __future__ import annotations

import logging
import psycopg
# أُعيد من شرط مراجعة VIRA (2026-12-01): تُستخدم Any في تلميحات إرجاع الدوال؛
# غيابها ينكسر صامتًا لو استُدعي get_type_hints (FastAPI/pydantic) رغم
# from __future__ import annotations.
from typing import Any

logger = logging.getLogger("bixo.delegation_ledger")

MAX_TASK_CHARS = 2000
MAX_RESULT_CHARS = 600
MAX_ERROR_CHARS = 1000

STATUS_PENDING = "PENDING"
STATUS_RUNNING = "RUNNING"
STATUS_COMPLETED = "COMPLETED"
STATUS_FAILED = "FAILED"
STATUS_CANCELLED = "CANCELLED"
STATUS_BLOCKED = "BLOCKED"
STATUS_RETRYING = "RETRYING"

# انتقالات طبقة التحقق (V2-5 في وثيقة التحقق المستقل — معتمدة من المالك):
# RUNNING → COMPLETED ثم الحكم يأتي من طبقة التحقق حصرًا؛ لا اعتماد ذاتي.
STATUS_COMPLETED_VERIFIED = "COMPLETED_VERIFIED"
STATUS_FAILED_TO_VERIFY = "FAILED_TO_VERIFY"
STATUS_NEEDS_HUMAN = "NEEDS_HUMAN"
STATUS_PROVIDER_FAILED = "PROVIDER_FAILED"   # فشل اتصال مزود — لا يُحسب رفض جودة (V2-3)
STATUS_TIMED_OUT = "TIMED_OUT"
STATUS_EXECUTOR_FAILED = "EXECUTOR_FAILED"
STATUSES = (
    STATUS_PENDING, STATUS_RUNNING, STATUS_COMPLETED, STATUS_FAILED,
    STATUS_CANCELLED, STATUS_BLOCKED, STATUS_RETRYING,
    STATUS_COMPLETED_VERIFIED, STATUS_FAILED_TO_VERIFY, STATUS_NEEDS_HUMAN,
    STATUS_PROVIDER_FAILED, STATUS_TIMED_OUT, STATUS_EXECUTOR_FAILED,
)
TERMINAL_STATUSES = frozenset({
    STATUS_COMPLETED, STATUS_FAILED, STATUS_CANCELLED, STATUS_BLOCKED,
    STATUS_COMPLETED_VERIFIED, STATUS_FAILED_TO_VERIFY, STATUS_NEEDS_HUMAN,
    STATUS_PROVIDER_FAILED, STATUS_TIMED_OUT, STATUS_EXECUTOR_FAILED,
})

#: الانتقالات المسموحة **فقط** من COMPLETED — يقودها حكم طبقة التحقق، لا المنفّذ
#: ولا BASILLIO (V2-5 قاعدة 2: تحديث باتجاه واحد verification → delegation).
VERIFICATION_DRIVEN_FROM_COMPLETED = frozenset({
    STATUS_COMPLETED_VERIFIED, STATUS_FAILED_TO_VERIFY, STATUS_NEEDS_HUMAN,
})
#: نهايات صالحة لإغلاق حاوية (خطة/مجموعة مهام) وفق حارس الإغلاق V2-5.
CLOSABLE_FINAL_STATUSES = frozenset({STATUS_COMPLETED_VERIFIED, STATUS_NEEDS_HUMAN, STATUS_BLOCKED})

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS basillio_delegations (
    id             BIGSERIAL PRIMARY KEY,
    delegation_id  UUID NOT NULL UNIQUE,
    run_id         TEXT NOT NULL,
    thread_id      TEXT NOT NULL DEFAULT '',
    agent_id       TEXT NOT NULL,
    domain         TEXT NOT NULL,
    task_excerpt   TEXT NOT NULL DEFAULT '',
    status         TEXT NOT NULL,
    provider       TEXT NOT NULL DEFAULT '',
    result_chars   INTEGER,
    result_excerpt TEXT NOT NULL DEFAULT '',
    error          TEXT NOT NULL DEFAULT '',
    attempt        INTEGER NOT NULL DEFAULT 1,
                model          TEXT NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_basillio_delegations_run
    ON basillio_delegations (run_id, created_at);
CREATE INDEX IF NOT EXISTS idx_basillio_delegations_agent
    ON basillio_delegations (agent_id, created_at);
"""


def _settings_url() -> str:
    from app.config import get_settings

    return get_settings().database_url or ""


def ensure_schema(database_url: str = "") -> bool:
    """ينشئ الجدول والفهارس إن لم توجد. لا يعدّل أي جدول قائم."""
    url = database_url or _settings_url()
    if not url:
        return False
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(SCHEMA_SQL)
            # توسيع آمن غير مدمّر (تتبع النماذج، قرار المالك 2026-12-01):
            # عمود model فقط — بلا حذف ولا تغيير أنواع ولا مساس بالبيانات.
            cur.execute("ALTER TABLE basillio_delegations ADD COLUMN IF NOT EXISTS model TEXT NOT NULL DEFAULT ''")
        conn.commit()
    return True


def _clean(value: str, limit: int) -> str:
    text = str(value or "").strip()
    return text[:limit]


def start_delegation(
    run_id: str,
    thread_id: str,
    agent_id: str,
    domain: str,
    task: str,
    attempt: int = 1,
    database_url: str = "",
    delegation_id: str = "",
) -> str:
    """يفتح تفويضًا بحالة PENDING ويعيد delegation_id.

    ``delegation_id`` الصريح لربط مسار TaskPlan: رمز الحجز (claim token) من
    المحرك يُستخدم هو نفسه كمعرّف التفويض حتى يجد قانون الإغلاق التحقق عبر
    ``basillio_tasks.delegation_token = basillio_delegations.delegation_id``
    (عقد الربط المعتمد في المرحلة 4). فارغ = UUID تلقائي (المسار العادي).
    """
    url = database_url or _settings_url()
    if not url:
        raise RuntimeError("delegation_ledger: database_url is not configured")
    task_excerpt = _clean(task, MAX_TASK_CHARS)
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            params: list = [run_id, _clean(thread_id, 300), agent_id, domain, task_excerpt,
                            STATUS_PENDING, max(1, int(attempt))]
            if delegation_id:
                import uuid as _uuid

                try:
                    explicit = str(_uuid.UUID(str(delegation_id)))
                except (ValueError, AttributeError, TypeError):
                    raise ValueError(
                        f"explicit delegation_id must be a UUID: {delegation_id!r}"
                    ) from None
                id_sql, values = "%s", [explicit] + params
            else:
                id_sql, values = "gen_random_uuid()", params
            cur.execute(
                f"""
                INSERT INTO basillio_delegations
                    (delegation_id, run_id, thread_id, agent_id, domain, task_excerpt, status, attempt)
                VALUES ({id_sql}, %s, %s, %s, %s, %s, %s, %s)
                RETURNING delegation_id
                """,
                values,
            )
            delegation_id = cur.fetchone()[0]
            cur.execute(
                "INSERT INTO basillio_delegation_events (delegation_id, from_status, to_status) "
                "VALUES (%s, '', %s)",
                (delegation_id, STATUS_PENDING),
            )
        conn.commit()
    return str(delegation_id)


def transition(
    delegation_id: str,
    status: str,
    provider: str = "",
    result_answer: str = "",
    error: str = "",
    database_url: str = "",
    model: str = "",
) -> dict[str, Any]:
    """يسجّل انتقال حالة واحد: يقرأ السابقة ثم يحدّث ويكتب حدث التدقيق في معاملة واحدة."""
    if status not in STATUSES:
        raise ValueError(f"unknown delegation status: {status}")
    url = database_url or _settings_url()
    if not url:
        raise RuntimeError("delegation_ledger: database_url is not configured")
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT status FROM basillio_delegations WHERE delegation_id = %s FOR UPDATE",
                (delegation_id,),
            )
            row = cur.fetchone()
            if row is None:
                raise RuntimeError(f"delegation not found: {delegation_id}")
            from_status = row[0]
            if from_status in TERMINAL_STATUSES and from_status != STATUS_RETRYING:
                # الاستثناء الوحيد: COMPLETED يقبل انتقالًا يقوده حكم طبقة التحقق
                # (V2-5: COMPLETED_VERIFIED/FAILED_TO_VERIFY/NEEDS_HUMAN). أي انتقال
                # آخر من حالة نهائية يُرفض — لا كتابة بعد الإغلاق.
                allowed = (from_status == STATUS_COMPLETED
                           and status in VERIFICATION_DRIVEN_FROM_COMPLETED)
                if not allowed:
                    raise RuntimeError(
                        f"delegation {delegation_id} already terminal ({from_status}); cannot transition to {status}"
                    )
            cur.execute(
                """
                UPDATE basillio_delegations
                SET status = %s,
                    provider = CASE WHEN %s = '' THEN provider ELSE %s END,
                    model = CASE WHEN %s = '' THEN model ELSE %s END,
                    result_chars = CASE WHEN %s = '' THEN result_chars ELSE LENGTH(%s) END,
                    result_excerpt = CASE WHEN %s = '' THEN result_excerpt ELSE LEFT(%s, %s) END,
                    error = CASE WHEN %s = '' THEN error ELSE LEFT(%s, %s) END,
                    updated_at = now()
                WHERE delegation_id = %s
                RETURNING run_id, agent_id, status
                """,
                (status, provider, provider,
                 model, model,
                 result_answer, result_answer,
                 result_answer, result_answer, MAX_RESULT_CHARS,
                 error, error, MAX_ERROR_CHARS,
                 delegation_id),
            )
            row = cur.fetchone()
            cur.execute(
                "INSERT INTO basillio_delegation_events (delegation_id, from_status, to_status, provider, error) "
                "VALUES (%s, %s, %s, %s, %s)",
                (delegation_id, from_status, status, _clean(provider, 120), _clean(error, MAX_ERROR_CHARS)),
            )
        conn.commit()
    return {"run_id": row[0], "agent_id": row[1], "status": row[2], "from": from_status}


EVENTS_SQL = """
CREATE TABLE IF NOT EXISTS basillio_delegation_events (
    id            BIGSERIAL PRIMARY KEY,
    delegation_id UUID NOT NULL REFERENCES basillio_delegations (delegation_id) ON DELETE CASCADE,
    at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    from_status   TEXT NOT NULL DEFAULT '',
    to_status     TEXT NOT NULL,
    provider      TEXT NOT NULL DEFAULT '',
    error         TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_basillio_delegation_events
    ON basillio_delegation_events (delegation_id, at);
"""


def ensure_event_schema(database_url: str = "") -> bool:
    """ينشئ جدول انتقالات الحالة إن لم يوجد (migration قابل للتراجع بـDROP)."""
    url = database_url or _settings_url()
    if not url:
        return False
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(EVENTS_SQL)
        conn.commit()
    return True


def history(delegation_id: str, database_url: str = "") -> list[dict[str, Any]]:
    """انتقالات الحالة المسجَّلة لتفويض واحد (من سجل التدقيق)."""
    url = database_url or _settings_url()
    if not url:
        return []
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT at, from_status, to_status, provider, error
                FROM basillio_delegation_events
                WHERE delegation_id = %s ORDER BY at
                """,
                (delegation_id,),
            )
            rows = cur.fetchall()
    return [
        {"at": r[0].isoformat() if r[0] else None, "from": r[1], "to": r[2],
         "provider": r[3], "error": r[4]}
        for r in rows
    ]


def load_run(run_id: str, database_url: str = "", limit: int = 50) -> list[dict[str, Any]]:
    """استرجاع تفويضات دورة معيّنة بعد إعادة التشغيل (الاستعلام بالـrun_id)."""
    url = database_url or _settings_url()
    if not url:
        return []
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT delegation_id, agent_id, domain, status, provider,
                       result_chars, result_excerpt, error, attempt, created_at, updated_at
                FROM basillio_delegations
                WHERE run_id = %s
                ORDER BY created_at
                LIMIT %s
                """,
                (run_id, max(1, min(int(limit), 200))),
            )
            rows = cur.fetchall()
    return [
        {
            "delegation_id": str(r[0]), "agent_id": r[1], "domain": r[2],
            "status": r[3], "provider": r[4], "result_chars": r[5],
            "result_excerpt": r[6], "error": r[7], "attempt": r[8],
            "created_at": r[9].isoformat() if r[9] else None,
            "updated_at": r[10].isoformat() if r[10] else None,
        }
        for r in rows
    ]


def records_for_run_idempotent(
    run_id: str,
    agent_id: str,
    task: str,
    database_url: str = "",
) -> str | None:
    """منع تكرار التفويض عند الاستئناف: نفس (run_id, agent_id, مهمة) نشِط؟"""
    url = database_url or _settings_url()
    if not url:
        return None
    task_excerpt = _clean(task, MAX_TASK_CHARS)
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT delegation_id FROM basillio_delegations
                WHERE run_id = %s AND agent_id = %s AND task_excerpt = %s
                  AND status IN (%s, %s, %s)
                ORDER BY created_at DESC LIMIT 1
                """,
                (run_id, agent_id, task_excerpt, STATUS_PENDING, STATUS_RUNNING, STATUS_RETRYING),
            )
            row = cur.fetchone()
    return str(row[0]) if row else None
