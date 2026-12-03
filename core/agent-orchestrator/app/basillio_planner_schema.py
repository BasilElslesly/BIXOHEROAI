"""Migration versioning + مخطط TaskPlan/DAG لBASILLIO.

المبدأ (قرار المالك): PostgreSQL مصدر الحقيقة. هذه الوحدة تبني المخطط فقط،
ولا تحذف ولا تعدّل جداول قائمة، ولا تُشغّل إلا من إقلاع الخدمة أو الاختبارات.
"""
from __future__ import annotations

import logging

logger = logging.getLogger("bixo.basillio_planner_schema")

#: أحدث نسخة مخطط متوقعة من الكود. كل نسخة تُطبق مرة واحدة بالترتيب.
LATEST_SCHEMA_VERSION = "V2__plan_closure_event"

#: تعريفات النسخ بالترتيب: (version, description, statements).
MIGRATIONS: list[tuple[str, str, list[str]]] = [
    (
        "V1__basillio_taskplan",
        "جداول TaskPlan/DAG/الأحداث + دالة الجاهزية + فهارس",
        [
            """CREATE TABLE IF NOT EXISTS basillio_plans (
    plan_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id      text NOT NULL,
    title          text NOT NULL CHECK (char_length(title) <= 300),
    description    text NOT NULL DEFAULT '',
    owner_request  text NOT NULL,
    status         text NOT NULL DEFAULT 'draft'
                   CHECK (status IN ('draft','approved','executing','paused',
                                     'completed','failed','cancelled')),
    flowplan_plan_id text,
    created_by     text NOT NULL DEFAULT 'basillio',
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
)""",
            "CREATE INDEX IF NOT EXISTS basillio_plans_thread_idx ON basillio_plans(thread_id, created_at DESC)",
            """CREATE INDEX IF NOT EXISTS basillio_plans_active_idx
    ON basillio_plans(status) WHERE status IN ('executing','paused')""",
            """CREATE TABLE IF NOT EXISTS basillio_tasks (
    task_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id        uuid NOT NULL REFERENCES basillio_plans(plan_id) ON DELETE CASCADE,
    seq            integer NOT NULL,
    title          text NOT NULL CHECK (char_length(title) <= 300),
    description    text NOT NULL DEFAULT '',
    agent_id       text NOT NULL CHECK (agent_id IN
                     ('bixo','niro','vira','sira','diva','wavica','fino','tiro','basillio')),
    domain         text NOT NULL,
    status         text NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending','ready','running','waiting_approval',
                                     'succeeded','failed','cancelled','skipped')),
    result_summary text NOT NULL DEFAULT '',
    provider       text NOT NULL DEFAULT '',
    attempt        integer NOT NULL DEFAULT 0,
    max_attempts   integer NOT NULL DEFAULT 2,
    failure_reason text NOT NULL DEFAULT '',
    idempotency_key text NOT NULL,
    delegation_token uuid,
    token_epoch    integer NOT NULL DEFAULT 0,
    executed_at    timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (plan_id, seq),
    UNIQUE (idempotency_key)
)""",
            "CREATE INDEX IF NOT EXISTS basillio_tasks_plan_status_idx ON basillio_tasks(plan_id, status)",
            """CREATE INDEX IF NOT EXISTS basillio_tasks_active_idx
    ON basillio_tasks(status) WHERE status IN ('running','ready','waiting_approval')""",
            """CREATE TABLE IF NOT EXISTS basillio_task_deps (
    plan_id       uuid NOT NULL,
    task_id       uuid NOT NULL REFERENCES basillio_tasks(task_id) ON DELETE CASCADE,
    depends_on    uuid NOT NULL REFERENCES basillio_tasks(task_id) ON DELETE CASCADE,
    wait_policy   text NOT NULL DEFAULT 'on_success'
                  CHECK (wait_policy IN ('on_success','on_any_terminal')),
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (task_id, depends_on),
    CONSTRAINT deps_no_self CHECK (task_id <> depends_on),
    CONSTRAINT deps_pair_unique UNIQUE (depends_on, task_id)
)""",
            "CREATE INDEX IF NOT EXISTS basillio_deps_plan_idx ON basillio_task_deps(plan_id)",
            """CREATE TABLE IF NOT EXISTS basillio_task_events (
    event_id    bigserial PRIMARY KEY,
    task_id     uuid,
    plan_id     uuid,
    actor       text NOT NULL,
    event       text NOT NULL CHECK (event IN
                ('plan_created','plan_approved','plan_paused','plan_resumed','plan_cancelled',
                 'plan_completed','plan_failed',
                 'task_created','dep_added','dep_rejected',
                 'task_ready','task_started','task_succeeded','task_failed',
                 'task_waiting_approval','task_cancelled','task_skipped','task_retried',
                 'execution_claimed','heartbeat','lease_recovered',
                 'stale_result_rejected','result_verified')),
    detail      jsonb NOT NULL DEFAULT '{}',
    at          timestamptz NOT NULL DEFAULT now()
)""",
            "CREATE INDEX IF NOT EXISTS basillio_events_task_idx ON basillio_task_events(task_id, at DESC)",
            "CREATE INDEX IF NOT EXISTS basillio_events_plan_idx ON basillio_task_events(plan_id, at DESC)",
            """CREATE TABLE IF NOT EXISTS basillio_schema_migrations (
    version     text PRIMARY KEY,
    applied_at  timestamptz NOT NULL DEFAULT now(),
    description text NOT NULL DEFAULT ''
)""",
            """CREATE OR REPLACE FUNCTION basillio_task_is_ready(t basillio_tasks)
RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT NOT EXISTS (
    SELECT 1 FROM basillio_task_deps d
    JOIN basillio_tasks dep ON dep.task_id = d.depends_on
    WHERE d.task_id = t.task_id
      AND d.wait_policy = 'on_success'
      AND dep.status <> 'succeeded'
  )
$$""",
        ],
    ),
    (
        "V2__plan_closure_event",
        "توسيع قيم أحداث المهام بـ plan_closure_blocked (قانون الإغلاق V2-5 — المرحلة 4)",
        [
            """ALTER TABLE basillio_task_events
               DROP CONSTRAINT IF EXISTS basillio_task_events_event_check""",
            """ALTER TABLE basillio_task_events
               ADD CONSTRAINT basillio_task_events_event_check CHECK (event IN
                ('plan_created','plan_approved','plan_paused','plan_resumed','plan_cancelled',
                 'plan_completed','plan_failed','plan_closure_blocked',
                 'task_created','dep_added','dep_rejected',
                 'task_ready','task_started','task_succeeded','task_failed',
                 'task_waiting_approval','task_cancelled','task_skipped','task_retried',
                 'execution_claimed','heartbeat','lease_recovered',
                 'stale_result_rejected','result_verified'))""",
        ],
    ),
]


async def _current_version(conn) -> str | None:
    cur = conn.cursor()
    try:
        await cur.execute("SELECT version FROM basillio_schema_migrations ORDER BY applied_at DESC LIMIT 1")
        row = await cur.fetchone()
        return str(row[0]) if row else None
    except Exception:
        return None


async def ensure_basillio_plan_schema(database_url: str) -> dict[str, str]:
    """يطبق المigrations غير المطبقة بالترتيب داخل معاملة لكل نسخة."""
    if not database_url:
        raise RuntimeError("basillio_planner_schema: database_url مطلوب.")
    import psycopg

    applied: dict[str, str] = {}
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        for version, description, statements in MIGRATIONS:
            cur = conn.cursor()
            await cur.execute("SELECT to_regclass('basillio_schema_migrations') IS NOT NULL")
            exists = bool((await cur.fetchone())[0])
            if exists:
                await cur.execute("SELECT 1 FROM basillio_schema_migrations WHERE version = %s", (version,))
                if await cur.fetchone():
                    applied[version] = "already_applied"
                    continue
            await conn.execute(
                """CREATE TABLE IF NOT EXISTS basillio_schema_migrations (
                       version text PRIMARY KEY,
                       applied_at timestamptz NOT NULL DEFAULT now(),
                       description text NOT NULL DEFAULT ''
                   )"""
            )
            for statement in statements:
                await conn.execute(statement)
            await conn.execute(
                "INSERT INTO basillio_schema_migrations(version, description) VALUES (%s, %s)",
                (version, description),
            )
            await conn.commit()
            applied[version] = "applied"
    return applied


async def verify_schema_compatibility(database_url: str) -> None:
    """يفشل صراحة عند schema أقدم أو أحدث من الكود (شرط المالك 3)."""
    import psycopg

    expected = LATEST_SCHEMA_VERSION
    applied_versions: list[str] = []
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        cur = conn.cursor()
        await cur.execute(
            "SELECT to_regclass('basillio_schema_migrations') IS NOT NULL"
        )
        has_table = bool((await cur.fetchone())[0])
        if not has_table:
            raise RuntimeError(
                "basillio_planner: schema غير مهيأ. استدعِ ensure_basillio_plan_schema قبل تشغيل المحرك."
            )
        await cur.execute("SELECT version FROM basillio_schema_migrations ORDER BY applied_at")
        rows = await cur.fetchall()
        applied_versions = [str(r[0]) for r in rows]

    ordered = [m[0] for m in MIGRATIONS]
    expected_index = ordered.index(expected) if expected in ordered else -1
    newest_applied = applied_versions[-1] if applied_versions else ""
    if newest_applied and newest_applied not in ordered:
        # نسخة غير معروفة للكود (مثل V99__future) = schema أحدث لا يفهمه الكود
        raise RuntimeError(
            f"basillio_planner: schema أحدث من الكود (مطبق {newest_applied} والكود يعرف حتى {expected}). "
            "حدّث الكود قبل تشغيل المحرك."
        )
    newest_index = ordered.index(newest_applied) if newest_applied in ordered else -1

    if newest_index < expected_index:
        raise RuntimeError(
            f"basillio_planner: schema قديم (أحدث نسخة مطبقة {newest_applied or 'لا شيء'}) "
            f"والكود يتوقع {expected}. شغّل ensure_basillio_plan_schema أولًا."
        )
    if newest_index > expected_index:
        raise RuntimeError(
            f"basillio_planner: schema أحدث من الكود (مطبق {newest_applied} والكود يعرف حتى {expected}). "
            "حدّث الكود قبل تشغيل المحرك."
        )
