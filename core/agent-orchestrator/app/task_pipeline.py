"""Owner-approved SIRA task consumer. Executes one task through specialist routing."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime

import psycopg
from app.control_plane import get_estop_state

log = logging.getLogger("bixo.task_pipeline")


def _domain_for(agent: str) -> str:
    return {
        "bixo": "coding", "niro": "niro", "vira": "security_research",
        "tiro": "trading", "sira": "sira", "basillio": "communications",
    }.get(agent, "general")


async def execute_approved_task(request, task_id: int) -> dict:
    if get_estop_state()["enabled"]:
        return {"task_id":task_id,"status":"blocked","workflow_state":"estop_active","started":False}
    settings = request.app.state.factory.settings
    db = settings.database_url or "postgresql:///bixoheroai_orchestrator?user=basil"
    async with await psycopg.AsyncConnection.connect(db) as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT id,title,detail,assigned_to,metadata,status FROM sira_tasks WHERE id=%s FOR UPDATE",
                (task_id,),
            )
            row = await cur.fetchone()
            if not row:
                raise LookupError("Task not found")
            meta = row[4] if isinstance(row[4], dict) else {}
            if row[5] != "open" or meta.get("workflow_state") != "approved":
                return {"task_id": task_id, "status": row[5], "workflow_state": meta.get("workflow_state", "unknown"), "started": False}
            meta.update({"workflow_state": "executing", "stage": "agent_execution", "started_at": datetime.now(UTC).isoformat()})
            await cur.execute("UPDATE sira_tasks SET status='in_progress',metadata=%s::jsonb,updated_at=now() WHERE id=%s",
                              (json.dumps(meta, ensure_ascii=False), task_id))
            await conn.commit()

    agent = str(row[3] or "basillio")
    domain = _domain_for(agent)
    thread_id = f"sira-task-{task_id}-{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"
    message = (
        f"مهمة تطوير معتمدة من المالك رقم {task_id}: {row[1]}\n\n{row[2]}\n\n"
        "نفّذ الدور المخصص لك فقط. حافظ على قواعد BIXO: لا نشر ولا تعديل إنتاج ولا بيانات حقيقية. "
        "في المهام البرمجية يجب أن تمر عبر SIRA للأدلة ثم NIRO للمراجعة المعمارية، وVIRA للأمن عند الحاجة، "
        "ثم BIXO للتنفيذ، واختبارات فعلية، ثم NIRO للمراجعة النهائية. أي فشل أو نقص أدلة يوقف المهمة ولا يعلن نجاحها."
    )
    try:
        result = await request.app.state.graph.ainvoke(
            {"message": message, "approval_text": f"{row[1]}\n{row[2]}", "user_id": "basil",
             "memory_user_id": "basil",
             "assistant": agent, "agent_id": agent, "thread_id": thread_id,
             "domain": domain, "allow_cloud_memory": True},
            config={"configurable": {"thread_id": thread_id}},
        )
        output = result.get("output")
        answer = getattr(output, "answer", "") if output else ""
        requires_approval = bool(getattr(output, "requires_approval", False)) or bool(result.get("__interrupt__"))
        if requires_approval:
            state, status = "awaiting_secondary_approval", "open"
        elif agent == "bixo":
            good = "[[BIXO_STATUS: DONE]]" in answer and "[[BIXO_REVIEW: APPROVED]]" in answer and "[[BIXO_STATUS: BLOCKED]]" not in answer
            state, status = ("completed", "completed") if good else ("blocked", "blocked")
        else:
            good = bool(answer.strip()) and "[[BIXO_STATUS: BLOCKED]]" not in answer
            state, status = ("completed", "completed") if good else ("blocked", "blocked")
        meta.update({"workflow_state": state, "stage": "closed", "completed_at": datetime.now(UTC).isoformat(),
                     "result_agent": agent, "result_domain": domain, "result_thread_id": thread_id,
                     "result_excerpt": answer[:12000], "result_requires_approval": requires_approval,
                     "result_verdict": "passed" if state == "completed" else state})
        async with await psycopg.AsyncConnection.connect(db) as conn:
            async with conn.cursor() as cur:
                await cur.execute("UPDATE sira_tasks SET status=%s,metadata=%s::jsonb,updated_at=now() WHERE id=%s",
                                  (status, json.dumps(meta, ensure_ascii=False), task_id))
                await conn.commit()
        return {"task_id": task_id, "status": status, "workflow_state": state, "agent": agent,
                "thread_id": thread_id, "answer_excerpt": answer[:2000]}
    except Exception as exc:
        log.exception("Approved task execution failed task_id=%s", task_id)
        meta.update({"workflow_state": "blocked", "stage": "execution_error", "error_type": type(exc).__name__})
        async with await psycopg.AsyncConnection.connect(db) as conn:
            async with conn.cursor() as cur:
                await cur.execute("UPDATE sira_tasks SET status='blocked',metadata=%s::jsonb,updated_at=now() WHERE id=%s",
                                  (json.dumps(meta, ensure_ascii=False), task_id))
                await conn.commit()
        return {"task_id": task_id, "status": "blocked", "workflow_state": "blocked", "error_type": type(exc).__name__}


async def resume_approved_task(request, task_id: int, thread_id: str) -> dict:
    """Resume an interrupted approved task after a second owner approval."""
    from langgraph.types import Command
    import psycopg
    settings = request.app.state.factory.settings
    db = settings.database_url or "postgresql:///bixoheroai_orchestrator?user=basil"
    if not thread_id:
        return {"task_id": task_id, "status": "blocked", "reason": "missing_thread_id"}
    try:
        result = await request.app.state.graph.ainvoke(Command(resume=True), config={"configurable": {"thread_id": thread_id}})
        output = result.get("output")
        answer = getattr(output, "answer", "") if output else ""
        interrupted = bool(result.get("__interrupt__"))
        status = "open" if interrupted else "completed"
        state = "awaiting_secondary_approval" if interrupted else "completed"
        async with await psycopg.AsyncConnection.connect(db) as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT metadata FROM sira_tasks WHERE id=%s", (task_id,))
                row = await cur.fetchone(); meta = row[0] if row and isinstance(row[0],dict) else {}
                meta.update({"workflow_state":state,"result_excerpt":answer[:12000],"result_thread_id":thread_id,
                             "completed_at":datetime.now(UTC).isoformat()})
                await cur.execute("UPDATE sira_tasks SET status=%s,metadata=%s::jsonb,updated_at=now() WHERE id=%s",
                                  (status,json.dumps(meta,ensure_ascii=False),task_id))
                await conn.commit()
        return {"task_id":task_id,"status":status,"workflow_state":state}
    except Exception as exc:
        log.exception("Approved task resume failed task_id=%s", task_id)
        return {"task_id":task_id,"status":"blocked","error_type":type(exc).__name__}
