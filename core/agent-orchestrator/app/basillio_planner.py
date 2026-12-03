"""محرك TaskPlan/DAG لBASILLIO — الحالة والدورة، بلا توازٍ ولا تحقق مستقل.

المعتمد (قرار المالك):
- PostgreSQL مصدر الحقيقة؛ FlowPlan مرآة فقط.
- القفل التسلسلي في `basillio_runtime` يبقى كما هو؛ هذا المحرك يعمل على الحالة.
- Lease Recovery للمهام المحجوزة ثم انقطعت، بحماية delegation_token.
- سقف الخطة 100 وسقف الدورة 5 — ثابتان مستقلان.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
from dataclasses import dataclass
from typing import Any

MAX_TASKS_PER_PLAN = int(os.getenv("BIXO_PLAN_MAX_TASKS", "100"))
MAX_DELEGATIONS_PER_CYCLE = int(os.getenv("BIXO_CYCLE_MAX_DELEGATIONS", "5"))
DEFAULT_LEASE_TIMEOUT_SECONDS = int(os.getenv("BIXO_LEASE_TIMEOUT_SECONDS", "900"))

PLAN_STATUSES = ("draft", "approved", "executing", "paused", "completed", "failed", "cancelled")
TASK_STATUSES = ("pending", "ready", "running", "waiting_approval",
                 "succeeded", "failed", "cancelled", "skipped")
TASK_AGENTS = ("bixo", "niro", "vira", "sira", "diva", "wavica", "fino", "tiro", "basillio")

EVENTS = ("plan_created", "plan_approved", "plan_paused", "plan_resumed", "plan_cancelled",
          "task_created", "dep_added", "dep_rejected",
          "task_ready", "task_started", "task_succeeded", "task_failed",
          "task_waiting_approval", "task_cancelled", "task_skipped", "task_retried",
          "execution_claimed", "heartbeat", "lease_recovered",
          "stale_result_rejected", "result_verified")

#: الانتقالات المسموحة (from → to): آلة حالات صارمة.
TASK_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"ready", "cancelled", "skipped"},
    "ready": {"running", "waiting_approval", "cancelled", "skipped"},
    "running": {"succeeded", "failed", "pending", "waiting_approval"},   # pending فقط لlease recovery
    "waiting_approval": {"ready", "cancelled", "skipped"},
    "succeeded": set(), "failed": set(), "cancelled": set(), "skipped": set(),
}

PLAN_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"approved", "cancelled"},
    "approved": {"executing", "cancelled"},
    "executing": {"paused", "completed", "failed", "cancelled"},
    "paused": {"executing", "cancelled"},
    "completed": set(), "failed": set(), "cancelled": set(),
}


class PlannerError(RuntimeError):
    """خطأ متوقع في المحرك: يُرفض بوضوح ولا يصمت."""


_DSN_OVERRIDE: str | None = None


def set_dsn(dsn: str | None) -> None:
    """يُستخدم في الاختبارات فقط: يشير المحرك إلى قاعدة تجريبية معزولة."""
    global _DSN_OVERRIDE
    _DSN_OVERRIDE = dsn


def _database_url() -> str:
    if _DSN_OVERRIDE:
        return _DSN_OVERRIDE
    return (
        os.getenv("BIXOHEROAI_DATABASE_URL")
        or os.getenv("DATABASE_URL")
        or "postgresql:///bixoheroai_orchestrator?user=basil"
    )


async def _conn():
    import psycopg

    return await psycopg.AsyncConnection.connect(_database_url())


def idempotency_key(plan_id: str, seq: int, title: str, agent_id: str) -> str:
    payload = f"{plan_id}|{seq}|{title.strip()}|{agent_id}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _new_token() -> str:
    return str(uuid.uuid4())


def _reject_if_bad_transition(current: str, target: str, *, kind: str) -> None:
    table = TASK_TRANSITIONS if kind == "task" else PLAN_TRANSITIONS
    if target not in table.get(current, set()):
        raise PlannerError(f"انتقال غير مسموح ل{'المهمة' if kind == 'task' else 'الخطة'}: {current} → {target}.")


# --------------------------------------------------------------------------- #
# إنشاء الخطط والمهام
# --------------------------------------------------------------------------- #

@dataclass
class TaskSpec:
    seq: int
    title: str
    agent_id: str
    domain: str
    description: str = ""
    depends_on_seq: list[int] | None = None


async def create_plan(thread_id: str, owner_request: str, title: str,
                      tasks: list[TaskSpec], *, actor: str = "basillio",
                      description: str = "") -> dict[str, Any]:
    """ينشئ خطة ومهامها (idempotent: إعادة الإرسال ترجع الخطة نفسها)."""
    if actor != "basillio":
        raise PlannerError("إنشاء الخطة من basillio فقط.")
    if len(tasks) > MAX_TASKS_PER_PLAN:
        raise PlannerError(f"تجاوز سقف الخطة: {len(tasks)} > {MAX_TASKS_PER_PLAN} مهمة.")
    if len({t.seq for t in tasks}) != len(tasks):
        raise PlannerError("seq مكرر داخل الخطة.")
    seqs = sorted(t.seq for t in tasks)
    if seqs != list(range(1, len(tasks) + 1)):
        raise PlannerError("seq لازم يكون متتابعًا من 1 إلى N بلا فراغات.")
    for task in tasks:
        if task.agent_id not in TASK_AGENTS:
            raise PlannerError(f"وكيل غير مسجّل: {task.agent_id}")
        if task.depends_on_seq and any(d >= task.seq for d in task.depends_on_seq):
            raise PlannerError(f"اعتمادية للأمام في {task.title}: forwards مقبولة فقط داخل نفس الخطة.")
    if task_cycle_present(tasks):
        raise PlannerError("دورة اعتماديات في الطلب: " + " → ".join(task_cycle_members(tasks)))

    async with await _conn() as conn:
        cur = conn.cursor()
        await cur.execute(
            "SELECT plan_id FROM basillio_plans WHERE thread_id = %s AND title = %s",
            (thread_id, title),
        )
        row = await cur.fetchone()
        if row:
            return {"status": "existing", "plan_id": str(row[0])}
        plan_id = str(uuid.uuid4())
        await cur.execute(
            """INSERT INTO basillio_plans(plan_id, thread_id, title, description, owner_request, status, created_by)
               VALUES (%s,%s,%s,%s,%s,'approved',%s)""",
            (plan_id, thread_id, title, description, owner_request, actor),
        )
        await conn.execute(
            "UPDATE basillio_plans SET status='approved' WHERE plan_id=%s", (plan_id,)
        )
        task_ids: dict[int, str] = {}
        for task in tasks:
            tid = str(uuid.uuid4())
            key = idempotency_key(plan_id, task.seq, task.title, task.agent_id)
            await cur.execute(
                """INSERT INTO basillio_tasks
                   (task_id, plan_id, seq, title, description, agent_id, domain, status, idempotency_key)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,'pending',%s)
                   ON CONFLICT (idempotency_key) DO NOTHING
                   RETURNING task_id""",
                (tid, plan_id, task.seq, task.title, task.description, task.agent_id, task.domain, key),
            )
            got = await cur.fetchone()
            task_ids[task.seq] = str(got[0]) if got else tid
            await conn.execute(
                "INSERT INTO basillio_task_events(task_id, plan_id, actor, event, detail) "
                "VALUES (%s,%s,%s,'task_created',%s)",
                (task_ids[task.seq], plan_id, actor, json.dumps({"title": task.title}, ensure_ascii=False)),
            )
        for task in tasks:
            for dep_seq in (task.depends_on_seq or []):
                await conn.execute(
                    """INSERT INTO basillio_task_deps(plan_id, task_id, depends_on)
                       VALUES (%s,%s,%s) ON CONFLICT DO NOTHING""",
                    (plan_id, task_ids[task.seq], task_ids[dep_seq]),
                )
                await conn.execute(
                    "INSERT INTO basillio_task_events(task_id, plan_id, actor, event, detail) "
                    "VALUES (%s,%s,%s,'dep_added',%s)",
                    (task_ids[task.seq], plan_id, actor, json.dumps({"depends_on": task_ids[dep_seq]})),
                )
        await conn.execute(
            "INSERT INTO basillio_task_events(plan_id, actor, event, detail) VALUES (%s,%s,'plan_created',%s)",
            (plan_id, actor, json.dumps({"tasks": len(tasks)}, ensure_ascii=False)),
        )
        await conn.commit()
    return {"status": "created", "plan_id": plan_id}


def task_cycle_present(tasks: list[TaskSpec]) -> bool:
    """DFS ثلاثي الألوان على (seq → depends_on_seq) داخل الطلب."""
    graph = {t.seq: set(t.depends_on_seq or []) for t in tasks}
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {seq: WHITE for seq in graph}

    def visit(node: int) -> bool:
        color[node] = GRAY
        for nxt in graph.get(node, ()):
            if color.get(nxt, BLACK) == GRAY:
                return True
            if color.get(nxt, BLACK) == WHITE and visit(nxt):
                return True
        color[node] = BLACK
        return False

    return any(color[seq] == WHITE and visit(seq) for seq in graph)


def task_cycle_members(tasks: list[TaskSpec]) -> list[str]:
    """يُرجع عناوين مهام الدورة الأولى للعرض على المالك."""
    graph = {t.seq: set(t.depends_on_seq or []) for t in tasks}
    titles = {t.seq: t.title for t in tasks}
    seen: set[int] = set()
    for start in graph:
        stack, on_path = [start], set()
        while stack:
            node = stack[-1]
            if node in on_path:
                return [titles.get(n, str(n)) for n in stack[stack.index(node):]]
            if node in seen:
                stack.pop(); continue
            seen.add(node); on_path.add(node)
            nxt = graph.get(node, set())
            stack.append(next(iter(nxt))) if nxt else stack.pop()
            if not nxt:
                on_path.discard(node)
    return []


# --------------------------------------------------------------------------- #
# الجاهزية والحجز والنتائج
# --------------------------------------------------------------------------- #

async def mark_ready(plan_id: str, *, actor: str = "basillio") -> list[str]:
    """ينقل كل pending جاهز (اعتمادياته succeeded) إلى ready، وينقل الخطة إلى executing."""
    async with await _conn() as conn:
        cur = conn.cursor()
        # الخطة المعتمدة تبدأ التنفيذ مع أول جاهزية
        await cur.execute(
            "UPDATE basillio_plans SET status='executing', updated_at=now() "
            "WHERE plan_id=%s AND status='approved'", (plan_id,),
        )
        await cur.execute(
            """SELECT t.task_id FROM basillio_tasks t
               WHERE t.plan_id=%s AND t.status='pending'
                 AND basillio_task_is_ready(t)""",
            (plan_id,),
        )
        ids = [str(r[0]) for r in await cur.fetchall()]
        for tid in ids:
            await cur.execute(
                "UPDATE basillio_tasks SET status='ready', updated_at=now() "
                "WHERE task_id=%s AND status='pending'", (tid,),
            )
            await conn.execute(
                "INSERT INTO basillio_task_events(task_id, plan_id, actor, event) "
                "VALUES (%s,%s,%s,'task_ready')", (tid, plan_id, actor),
            )
        await conn.commit()
    return ids


async def claim_ready(plan_id: str, *, actor: str = "basillio") -> dict[str, Any]:
    """حجز ذري لمهمة ready: طلبان متزامنان، واحد فقط يعيد صفًّا."""
    if actor != "basillio":
        raise PlannerError("الحجز من basillio فقط.")
    async with await _conn() as conn:
        cur = conn.cursor()
        await cur.execute(
            "UPDATE basillio_plans SET status='executing', updated_at=now() "
            "WHERE plan_id=%s AND status='approved'", (plan_id,),
        )
        await cur.execute(
            """SELECT task_id, agent_id, domain, title, seq FROM basillio_tasks
               WHERE plan_id=%s AND status='ready'
                 AND basillio_task_is_ready(basillio_tasks)
               ORDER BY seq LIMIT 1 FOR UPDATE SKIP LOCKED""",
            (plan_id,),
        )
        row = await cur.fetchone()
        if not row:
            return {"status": "none_ready"}
        task_id, agent_id, domain, title, seq = (str(row[0]), row[1], row[2], row[3], row[4])
        token = _new_token()
        await cur.execute(
            """UPDATE basillio_tasks
               SET status='running', delegation_token=%s, token_epoch=token_epoch+1,
                   attempt=attempt+1, updated_at=now()
               WHERE task_id=%s AND status='ready'
               RETURNING task_id""",
            (token, task_id),
        )
        claimed = await cur.fetchone()
        if not claimed:
            return {"status": "none_ready"}
        await conn.execute(
            "INSERT INTO basillio_task_events(task_id, plan_id, actor, event, detail) "
            "VALUES (%s,%s,%s,'execution_claimed',%s)",
            (task_id, plan_id, actor, json.dumps({"token": token, "agent_id": agent_id})),
        )
        await conn.commit()
    return {"status": "claimed", "task_id": task_id, "agent_id": agent_id,
            "domain": domain, "title": title, "seq": seq, "delegation_token": token}


async def record_result(task_id: str, token: str, status: str, result_summary: str = "",
                        provider: str = "", *, actor: str = "basillio") -> dict[str, Any]:
    """يسجل نتيجة؛ يرفض القديمة (token غير مطابق أو الحالة ليست running)."""
    if status not in {"succeeded", "failed", "waiting_approval"}:
        raise PlannerError(f"حالة نتيجة غير مسموحة: {status}.")
    async with await _conn() as conn:
        cur = conn.cursor()
        await cur.execute(
            "SELECT plan_id, status, delegation_token, token_epoch FROM basillio_tasks "
            "WHERE task_id=%s", (task_id,),
        )
        row = await cur.fetchone()
        if not row:
            raise PlannerError("task_id غير موجود.")
        plan_id, current, current_token, epoch = str(row[0]), row[1], row[2], row[3]
        if current != "running":
            await conn.execute(
                "INSERT INTO basillio_task_events(task_id, plan_id, actor, event, detail) "
                "VALUES (%s,%s,%s,'stale_result_rejected',%s)",
                (task_id, plan_id, actor, json.dumps({"reason": f"status={current}"}, ensure_ascii=False)),
            )
            await conn.commit()
            return {"status": "stale_result_rejected", "reason": f"المهمة ليست running (هي {current})."}
        if not current_token or str(current_token) != str(token):
            await conn.execute(
                "INSERT INTO basillio_task_events(task_id, plan_id, actor, event, detail) "
                "VALUES (%s,%s,%s,'stale_result_rejected',%s)",
                (task_id, plan_id, actor, json.dumps({"reason": "token_mismatch"})),
            )
            await conn.commit()
            return {"status": "stale_result_rejected", "reason": "delegation_token غير مطابق."}

        _reject_if_bad_transition("running", status, kind="task")
        event = {"succeeded": "task_succeeded", "failed": "task_failed",
                 "waiting_approval": "task_waiting_approval"}[status]
        await cur.execute(
            """UPDATE basillio_tasks
               SET status=%s, result_summary=%s, provider=%s, executed_at=now(), updated_at=now()
               WHERE task_id=%s AND status='running'""",
            (status, result_summary[:2000], provider, task_id),
        )
        await conn.execute(
            "INSERT INTO basillio_task_events(task_id, plan_id, actor, event, detail) "
            "VALUES (%s,%s,%s,%s,%s)",
            (task_id, plan_id, actor, event,
             json.dumps({"provider": provider, "chars": len(result_summary)}, ensure_ascii=False)),
        )
        if status == "failed":
            # إعادة محاولة ضمن السقف: المهمة تعود pending لكي تُحجز من جديد
            await cur.execute(
                "SELECT attempt, max_attempts FROM basillio_tasks WHERE task_id=%s", (task_id,)
            )
            attempt, max_attempts = (await cur.fetchone())
            if int(attempt) < int(max_attempts):
                await cur.execute(
                    """UPDATE basillio_tasks SET status='pending', delegation_token=NULL,
                       token_epoch=token_epoch+1, updated_at=now()
                       WHERE task_id=%s AND status='failed'""",
                    (task_id,),
                )
                await conn.execute(
                    "INSERT INTO basillio_task_events(task_id, plan_id, actor, event, detail) "
                    "VALUES (%s,%s,%s,'task_retried',%s)",
                    (task_id, plan_id, actor, json.dumps({"attempt": attempt, "max": max_attempts})),
                )
            else:
                await _cancel_dependents(conn, task_id, plan_id, actor)
        elif status in {"succeeded", "waiting_approval"}:
            await _propagate_readiness(conn, plan_id, actor)
        await _evaluate_plan(conn, plan_id, actor)
        await conn.commit()
    return {"status": status, "plan_id": plan_id}


async def resume_task(task_id: str, *, actor: str = "basillio") -> str:
    """موافقة المالك على مهمة waiting_approval تعيدها ready لتُحجز من جديد."""
    async with await _conn() as conn:
        cur = conn.cursor()
        await cur.execute("SELECT status FROM basillio_tasks WHERE task_id=%s", (task_id,))
        row = await cur.fetchone()
        if not row:
            raise PlannerError("task_id غير موجود.")
        _reject_if_bad_transition(row[0], "ready", kind="task")
        await cur.execute(
            "UPDATE basillio_tasks SET status='ready', updated_at=now() WHERE task_id=%s",
            (task_id,),
        )
        await conn.execute(
            "INSERT INTO basillio_task_events(task_id, actor, event) VALUES (%s,%s,'task_ready')",
            (task_id, actor),
        )
        await conn.commit()
    return "ready"


async def heartbeat(task_id: str, *, actor: str = "basillio") -> str:
    """نبضة إبقاء على مهمة running؛ تُسجّل حدثًا وتُمدّد نافذة الlease عمليًا عبر updated_at."""
    async with await _conn() as conn:
        cur = conn.cursor()
        await cur.execute("SELECT status FROM basillio_tasks WHERE task_id=%s", (task_id,))
        row = await cur.fetchone()
        if not row:
            raise PlannerError("task_id غير موجود.")
        if row[0] != "running":
            raise PlannerError(f"النبضة على مهمة غير running (هي {row[0]}).")
        await cur.execute(
            "UPDATE basillio_tasks SET updated_at=now() WHERE task_id=%s", (task_id,),
        )
        await conn.execute(
            "INSERT INTO basillio_task_events(task_id, actor, event) VALUES (%s,%s,'heartbeat')",
            (task_id, actor),
        )
        await conn.commit()
    return "ok"


async def _cancel_dependents(conn, task_id: str, plan_id: str, actor: str) -> None:
    cur = conn.cursor()
    await cur.execute(
        """SELECT task_id FROM basillio_task_deps WHERE depends_on=%s
           AND wait_policy='on_success'""",
        (task_id,),
    )
    for (tid,) in await cur.fetchall():
        await cur.execute(
            "UPDATE basillio_tasks SET status='cancelled', "
            "failure_reason=%s, updated_at=now() "
            "WHERE task_id=%s AND status IN ('pending','ready','waiting_approval')",
            (f"upstream_failed:{task_id}", str(tid)),
        )
        await conn.execute(
            "INSERT INTO basillio_task_events(task_id, plan_id, actor, event, detail) "
            "VALUES (%s,%s,%s,'task_cancelled',%s)",
            (str(tid), plan_id, actor, json.dumps({"reason": f"upstream_failed:{task_id}"})),
        )


async def _propagate_readiness(conn, plan_id: str, actor: str) -> None:
    cur = conn.cursor()
    await cur.execute(
        """SELECT t.task_id FROM basillio_tasks t
           WHERE t.plan_id=%s AND t.status='pending' AND basillio_task_is_ready(t)""",
        (plan_id,),
    )
    for (tid,) in await cur.fetchall():
        await cur.execute(
            "UPDATE basillio_tasks SET status='ready', updated_at=now() "
            "WHERE task_id=%s AND status='pending'", (str(tid),),
        )
        await conn.execute(
            "INSERT INTO basillio_task_events(task_id, plan_id, actor, event) "
            "VALUES (%s,%s,%s,'task_ready')", (str(tid), plan_id, actor),
        )


async def _evaluate_plan(conn, plan_id: str, actor: str) -> None:
    cur = conn.cursor()
    await cur.execute(
        "SELECT count(*) FROM basillio_tasks WHERE plan_id=%s "
        "AND status IN ('pending','ready','running','waiting_approval')", (plan_id,),
    )
    open_count = int((await cur.fetchone())[0])
    if open_count:
        return
    # قانون الإغلاق V2-5 (تكامل المرحلة 4): بوابة إعداد — افتراضيًا معطلة
    # حتى لا تتغير دلالات AC4 القائمة؛ عند التفعيل لا تُغلق خطة فيها مهمة
    # مرفوضة أو غير متحقق منها (استعلام حتمي عبر طبقة التحقق، لا تقدير نموذج).
    from app.config import get_settings
    if getattr(get_settings(), "verification_plan_closure_enabled", False):
        from app import delegation_verification as dv
        report = dv.plan_closure_report(plan_id, database_url=_database_url())
        if not report.get("closable"):
            await conn.execute(
                "INSERT INTO basillio_task_events(plan_id, actor, event, detail) "
                "VALUES (%s,%s,'plan_closure_blocked',%s)",
                (plan_id, actor,
                 json.dumps({"open": report.get("open", [])[:10]}, ensure_ascii=False)),
            )
            await conn.commit()
            return
    await cur.execute(
        "SELECT count(*) FROM basillio_tasks WHERE plan_id=%s AND status='failed'", (plan_id,),
    )
    failed = int((await cur.fetchone())[0])
    target = "failed" if failed else "completed"
    # الأثر الموثق لكل حالة تحقق على الإغلاق (شرط المالك، المرحلة 4):
    # COMPLETED_VERIFIED ⇒ إغلاق كنجاح آلي موثّق · SKIP ⇒ إغلاق بلا تحقق
    # مستقل (سبب مسجّل) · NEEDS_HUMAN ⇒ إغلاق الخطة بمهام بشرية معلّقة
    # (لا يُحتسب نجاحًا آليًا) · REJECTED/NEEDS_REVISION/FAILED_TO_VERIFY ⇒
    # منع الإغلاق — التقرير النهائي يفصّل الأعداد.
    detail = {"failed_tasks": failed}
    # تفصيل التقرير: عدّ أحكام التحقق — بشرط وجود جدول التحقق في نفس القاعدة
    # (قواعد اختبار المحرك بلا طبقة التحقق) — والاستعلام داخل معاملة حية:
    # لا ابتلاع خطأ هنا لأنه يُجهض المعاملة كلها.
    await cur.execute("SELECT to_regclass('delegation_verifications') IS NOT NULL")
    has_verifications = bool((await cur.fetchone())[0])
    if has_verifications:
        await cur.execute(
            "SELECT verdict, count(*) FROM delegation_verifications "
            "WHERE delegation_id IN (SELECT delegation_token::text::uuid FROM basillio_tasks "
            "WHERE plan_id=%s AND delegation_token IS NOT NULL) "
            "GROUP BY verdict", (plan_id,))
        for verdict, count in await cur.fetchall():
            detail[f"verification_{str(verdict).lower()}"] = int(count)
    await cur.execute(
        "UPDATE basillio_plans SET status=%s, updated_at=now() WHERE plan_id=%s "
        "AND status='executing'", (target, plan_id),
    )
    await conn.execute(
        "INSERT INTO basillio_task_events(plan_id, actor, event, detail) VALUES (%s,%s,%s,%s)",
        (plan_id, actor, f"plan_{target}",
         json.dumps(detail, ensure_ascii=False)),
    )


# --------------------------------------------------------------------------- #
# ضبط الخطة من المالك: إيقاف/استئناف/إلغاء/سرد
# --------------------------------------------------------------------------- #

async def pause_plan(plan_id: str, *, actor: str = "basillio") -> str:
    async with await _conn() as conn:
        cur = conn.cursor()
        await cur.execute("SELECT status FROM basillio_plans WHERE plan_id=%s", (plan_id,))
        row = await cur.fetchone()
        if not row:
            raise PlannerError("plan_id غير موجود.")
        _reject_if_bad_transition(row[0], "paused", kind="plan")
        await cur.execute(
            "UPDATE basillio_plans SET status='paused', updated_at=now() WHERE plan_id=%s",
            (plan_id,),
        )
        await conn.execute(
            "INSERT INTO basillio_task_events(plan_id, actor, event) VALUES (%s,%s,'plan_paused')",
            (plan_id, actor),
        )
        await conn.commit()
    return "paused"


async def resume_plan(plan_id: str, *, actor: str = "basillio") -> str:
    async with await _conn() as conn:
        cur = conn.cursor()
        await cur.execute("SELECT status FROM basillio_plans WHERE plan_id=%s", (plan_id,))
        row = await cur.fetchone()
        if not row:
            raise PlannerError("plan_id غير موجود.")
        _reject_if_bad_transition(row[0], "executing", kind="plan")
        await cur.execute(
            "UPDATE basillio_plans SET status='executing', updated_at=now() WHERE plan_id=%s",
            (plan_id,),
        )
        await conn.execute(
            "INSERT INTO basillio_task_events(plan_id, actor, event) VALUES (%s,%s,'plan_resumed')",
            (plan_id, actor),
        )
        await conn.commit()
    return "executing"


async def cancel_plan(plan_id: str, *, actor: str = "basillio") -> str:
    async with await _conn() as conn:
        cur = conn.cursor()
        await cur.execute("SELECT status FROM basillio_plans WHERE plan_id=%s", (plan_id,))
        row = await cur.fetchone()
        if not row:
            raise PlannerError("plan_id غير موجود.")
        _reject_if_bad_transition(row[0], "cancelled", kind="plan")
        await cur.execute(
            "UPDATE basillio_plans SET status='cancelled', updated_at=now() WHERE plan_id=%s",
            (plan_id,),
        )
        # إلغاء كل مهام غير منتهية
        await cur.execute(
            """UPDATE basillio_tasks SET status='cancelled', updated_at=now()
               WHERE plan_id=%s AND status IN ('pending','ready','running','waiting_approval')""",
            (plan_id,),
        )
        await conn.execute(
            "INSERT INTO basillio_task_events(plan_id, actor, event) VALUES (%s,%s,'plan_cancelled')",
            (plan_id, actor),
        )
        await conn.commit()
    return "cancelled"


async def list_plans(status: str | None = None, *, limit: int = 50) -> list[dict[str, Any]]:
    if status and status not in PLAN_STATUSES:
        raise PlannerError(f"حالة غير معروفة: {status}")
    async with await _conn() as conn:
        cur = conn.cursor()
        if status:
            await cur.execute(
                """SELECT plan_id,title,status,thread_id,created_at FROM basillio_plans
                   WHERE status=%s ORDER BY created_at DESC LIMIT %s""",
                (status, limit),
            )
        else:
            await cur.execute(
                """SELECT plan_id,title,status,thread_id,created_at FROM basillio_plans
                   ORDER BY created_at DESC LIMIT %s""",
                (limit,),
            )
        return [
            {"plan_id": str(r[0]), "title": r[1], "status": r[2],
             "thread_id": r[3], "created_at": str(r[4])}
            for r in await cur.fetchall()
        ]


# --------------------------------------------------------------------------- #
# Lease Recovery (شرط المالك 1)
# --------------------------------------------------------------------------- #

async def recover_interrupted(lease_timeout_seconds: int = DEFAULT_LEASE_TIMEOUT_SECONDS,
                              *, actor: str = "scheduler") -> dict[str, Any]:
    """يعيد running المنتهية مهلتها إلى pending ويبطل token القديم."""
    recovered: list[dict[str, Any]] = []
    async with await _conn() as conn:
        cur = conn.cursor()
        await cur.execute(
            """SELECT t.task_id, t.plan_id, t.delegation_token FROM basillio_tasks t
               JOIN basillio_task_events e ON e.task_id = t.task_id AND e.event='execution_claimed'
               WHERE t.status='running'
                 AND e.at < now() - make_interval(secs => %s)
               GROUP BY t.task_id, t.plan_id, t.delegation_token""",
            (lease_timeout_seconds,),
        )
        rows = await cur.fetchall()
        for task_id, plan_id, old_token in rows:
            await cur.execute(
                """UPDATE basillio_tasks
                   SET status='pending', delegation_token=NULL,
                       token_epoch=token_epoch+1, updated_at=now()
                   WHERE task_id=%s AND status='running'""",
                (str(task_id),),
            )
            await conn.execute(
                "INSERT INTO basillio_task_events(task_id, plan_id, actor, event, detail) "
                "VALUES (%s,%s,%s,'lease_recovered',%s)",
                (str(task_id), str(plan_id), actor,
                 json.dumps({"old_token": str(old_token) if old_token else None,
                             "lease_timeout_seconds": lease_timeout_seconds})),
            )
            recovered.append({"task_id": str(task_id), "plan_id": str(plan_id),
                              "old_token": str(old_token) if old_token else None})
        await conn.commit()
    return {"status": "ok", "recovered_count": len(recovered), "recovered": recovered}


# --------------------------------------------------------------------------- #
# عرض الحالة (لنقاط المالك)
# --------------------------------------------------------------------------- #

async def plan_state(plan_id: str) -> dict[str, Any]:
    async with await _conn() as conn:
        cur = conn.cursor()
        await cur.execute(
            "SELECT title, description, status, thread_id, flowplan_plan_id, created_at "
            "FROM basillio_plans WHERE plan_id=%s", (plan_id,),
        )
        row = await cur.fetchone()
        if not row:
            raise PlannerError("plan_id غير موجود.")
        await cur.execute(
            """SELECT seq, task_id, title, agent_id, domain, status, attempt, max_attempts,
                      result_summary, provider, failure_reason
               FROM basillio_tasks WHERE plan_id=%s ORDER BY seq""",
            (plan_id,),
        )
        tasks = [
            {"seq": r[0], "task_id": str(r[1]), "title": r[2], "agent_id": r[3],
             "domain": r[4], "status": r[5], "attempt": r[6], "max_attempts": r[7],
             "result_summary": r[8], "provider": r[9], "failure_reason": r[10]}
            for r in await cur.fetchall()
        ]
        await cur.execute(
            "SELECT task_id, depends_on FROM basillio_task_deps WHERE plan_id=%s", (plan_id,),
        )
        deps = [{"task_id": str(r[0]), "depends_on": str(r[1])} for r in await cur.fetchall()]
    return {
        "plan_id": plan_id, "title": row[0], "description": row[1], "status": row[2],
        "thread_id": row[3], "flowplan_plan_id": row[4], "created_at": str(row[5]),
        "tasks": tasks, "dependencies": deps,
        "open_tasks": sum(1 for t in tasks if t["status"] in
                          ("pending", "ready", "running", "waiting_approval")),
    }
