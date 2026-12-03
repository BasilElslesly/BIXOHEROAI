"""Tools that expose the unified memory fabric and the task board to agents.

Every tool is read-mostly by design: writing to memory carries provenance and
validity, writing to the board records an event, and nothing here grants
execution power over another agent.
"""
from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_DATABASE_URL = "postgresql:///bixoheroai_orchestrator?user=basil"

# Allowed values live in shared/memory/schema.py; models often call the tool with
# a synonym such as "confirmed". Normalize instead of failing the save.
_CONFIDENCE_ALIASES = {
    "confirmed": "verified",
    "owner_confirmed": "verified",
    "owner-confirmed": "verified",
    "provisional": "provisional",
    "unreviewed": "unreviewed",
    "verified": "verified",
}


def _database_url() -> str:
    try:
        from app.config import Settings

        return Settings().database_url or DEFAULT_DATABASE_URL
    except Exception:
        return DEFAULT_DATABASE_URL


def _ok(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def _error(message: str) -> str:
    return json.dumps({"success": False, "error": message}, ensure_ascii=False)


async def remember_item(
    memory_type: str,
    content: str,
    topic: str = "",
    title: str = "",
    project: str = "",
    domain: str = "",
    confidence: str = "unreviewed",
    source_ref: str = "",
    source_urls: list[str] | None = None,
    publisher: str = "",
    observed_at: str = "",
    task_id: int | None = None,
    session_id: str = "",
    tags: list[str] | None = None,
    outcome: str = "",
    notes: str = "",
) -> str:
    """Store one piece of knowledge in the unified memory.

    memory_type is one of: working (the current task context), episodic (what
    happened before), semantic (stable facts), procedural (tested steps and
    lessons). Every item carries its source, date, confidence and validity, and
    a new version of the same topic supersedes the old one instead of erasing
    it. Use this instead of repeating yourself in a reply.
    """
    from shared.memory import write_item

    confidence = _CONFIDENCE_ALIASES.get(str(confidence or "").strip().lower(), "unreviewed")
    try:
        metadata: dict[str, Any] = {}
        if outcome:
            metadata["outcome"] = outcome
        if notes:
            metadata["notes"] = notes
        item = await write_item(
            _database_url(),
            memory_type=memory_type,
            content=content,
            topic=topic,
            title=title,
            project=project,
            domain=domain,
            confidence=confidence,
            source_ref=source_ref,
            source_urls=source_urls or [],
            publisher=publisher,
            observed_at=observed_at or None,
            task_id=task_id,
            session_id=session_id,
            tags=tags or [],
            metadata=metadata,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("remember_item failed")
        return _error(f"could not store the memory item: {exc}")
    return _ok({"success": True, "item": item})


async def recall_memory(
    request: str,
    project: str = "",
    subject: str = "",
    assigned_to: str = "",
    task_id: int | None = None,
    per_section: int = 5,
) -> str:
    """Recall what is already known before starting new work.

    The memory runs a fixed pipeline instead of a blind search: it identifies
    the project, extracts the subject, retrieves the past episodes of that
    subject, extracts the errors and the lessons, and returns a context pack
    where every entry shows its source, date, confidence and validity, with
    contradictions flagged. Use it before proposing a strategy that may have
    been tried before, and before asking the owner for what the system already
    recorded.
    """
    from shared.memory import recall_context

    try:
        pack = await recall_context(
            _database_url(),
            request,
            project_hint=project,
            subject_hint=subject,
            assigned_to=assigned_to,
            task_id=task_id,
            per_section=per_section,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("recall_memory failed")
        return _error(f"memory recall failed: {exc}")
    return _ok({"success": True, "context_pack": pack})


async def list_memory(
    project: str = "",
    memory_type: str = "",
    validity: str = "",
    domain: str = "",
    task_id: int | None = None,
    limit: int = 20,
) -> str:
    """List what the unified memory holds, with provenance and validity."""
    from shared.memory import list_items

    try:
        items = await list_items(
            _database_url(),
            project=project,
            memory_type=memory_type,
            validity=validity,
            domain=domain,
            task_id=task_id,
            limit=limit,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("list_memory failed")
        return _error(f"could not read the memory: {exc}")
    return _ok({"success": True, "count": len(items), "items": items})


async def find_memory_conflicts(project: str = "", limit: int = 20) -> str:
    """Show the knowledge that contradicts itself, so nothing is reused blindly."""
    from shared.memory import detect_conflicts, list_conflicts

    try:
        found = await detect_conflicts(_database_url(), project=project, limit=limit)
        open_conflicts = await list_conflicts(_database_url(), status="open", project=project)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("find_memory_conflicts failed")
        return _error(f"conflict scan failed: {exc}")
    return _ok(
        {
            "success": True,
            "new_conflicts": found,
            "open_conflicts": open_conflicts,
            "note": "Both sides of a conflict stay valid until it is resolved explicitly.",
        }
    )


async def create_memory_task(
    title: str,
    detail: str = "",
    project: str = "",
    domain: str = "",
    assigned_to: str = "",
    created_by: str = "basillio",
    priority: int = 50,
    acceptance_criteria: list[str] | None = None,
    depends_on: list[int] | None = None,
    due_at: str = "",
) -> str:
    """Open a task for another agent and attach the relevant memory to it.

    The task starts with a context pack built from the memory of its subject,
    so the receiving agent starts from what the system already learned instead
    of searching for it again.
    """
    from shared.memory import create_task

    try:
        task = await create_task(
            _database_url(),
            title=title,
            detail=detail,
            project=project,
            domain=domain,
            assigned_to=assigned_to,
            created_by=created_by,
            priority=priority,
            acceptance_criteria=acceptance_criteria or [],
            depends_on=depends_on or [],
            due_at=due_at or None,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("create_memory_task failed")
        return _error(f"could not create the task: {exc}")
    return _ok({"success": True, "task": task})


async def update_memory_task(
    task_id: int,
    status: str = "",
    result: str = "",
    assigned_to: str = "",
    priority: int | None = None,
    evidence: list[dict[str, Any]] | None = None,
    actor: str = "",
    note: str = "",
) -> str:
    """Move a task along its lifecycle; every change is recorded as an event."""
    from shared.memory import update_task

    try:
        task = await update_task(
            _database_url(),
            task_id,
            status=status or None,
            result=result or None,
            assigned_to=assigned_to or None,
            priority=priority,
            evidence=evidence,
            actor=actor,
            note=note,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("update_memory_task failed")
        return _error(f"could not update the task: {exc}")
    if task is None:
        return _error(f"unknown task id: {task_id}")
    return _ok({"success": True, "task": task})


async def dispatch_memory_tasks(
    assigned_to: str,
    project: str = "",
    include_context: bool = True,
    limit: int = 5,
) -> str:
    """Give an agent the work waiting for it, each item with its memory attached."""
    from shared.memory import dispatch_tasks

    try:
        tasks = await dispatch_tasks(
            _database_url(),
            assigned_to=assigned_to,
            project=project,
            include_context=include_context,
            limit=limit,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("dispatch_memory_tasks failed")
        return _error(f"could not dispatch tasks: {exc}")
    return _ok({"success": True, "count": len(tasks), "tasks": tasks})


async def record_task_outcome(
    task_id: int,
    summary: str,
    outcome: str = "neutral",
    lessons: list[str] | None = None,
    errors: list[str] | None = None,
    facts: list[str] | None = None,
    source_ref: str = "",
    session_id: str = "",
    confidence: str = "provisional",
) -> str:
    """Close a task by recording what it produced in the unified memory.

    The result becomes an episode, its lessons become procedural knowledge and
    its facts become semantic knowledge, each linked back to the task, so the
    next attempt starts from the last one instead of zero.
    """
    from shared.memory import record_outcome

    try:
        result = await record_outcome(
            _database_url(),
            task_id=task_id,
            summary=summary,
            outcome=outcome,
            lessons=lessons or [],
            errors=errors or [],
            facts=facts or [],
            source_ref=source_ref,
            session_id=session_id,
            confidence=confidence,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("record_task_outcome failed")
        return _error(f"could not record the outcome: {exc}")
    return _ok({"success": True, "result": result})


async def _mirror_task_to_kanban(task: dict[str, Any]) -> dict[str, Any]:
    """Create the matching kanban card so both boards tell one story.

    The memory task is the source of truth; the card is its visible face on
    the board the owner already uses. The card reference travels back in both
    directions (card id on the task, task reference on the card).
    """
    from app.kanban import ensure_schema as ensure_kanban_schema
    from app.kanban import create_card

    database_url = _database_url()
    await ensure_kanban_schema(database_url)
    body_parts = [str(task.get("detail") or "").strip()]
    criteria = [str(item) for item in (task.get("acceptance_criteria") or [])]
    if criteria:
        body_parts.append("معايير القبول:\n" + "\n".join(f"- {item}" for item in criteria))
    refs = [str(item) for item in (task.get("memory_refs") or [])]
    if refs:
        body_parts.append("مراجع الذاكرة: " + ", ".join(refs))
    card = await create_card(
        database_url,
        title=str(task.get("title") or "مهمة من الذاكرة"),
        body="\n\n".join(part for part in body_parts if part),
        owner_agent=str(task.get("assigned_to") or "") or None,
        created_by=str(task.get("created_by") or "basillio"),
        column="backlog",
        tags=["memory-task", str(task.get("project") or "")],
        source_ref=f"memory_task:{int(task.get('id') or 0)}",
    )
    try:
        import psycopg

        async with (
            await psycopg.AsyncConnection.connect(database_url) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute(
                "INSERT INTO bixo_kanban_refs (card_id, ref) VALUES (%s, %s)",
                (card.id, f"memory_task:{int(task.get('id') or 0)}"),
            )
            await conn.commit()
    except Exception:  # noqa: BLE001 - the card exists even if the back-ref fails
        logger.exception("Could not write the kanban back-reference")
    return {"id": card.id, "title": card.title, "column": card.column}


def register_memory_tools(agent) -> None:
    """Attach the unified memory and task tools to an agent."""
    # Mirror memory tasks onto the owner's kanban board (ADR-024).
    try:
        from shared.memory import tasks as memory_tasks

        memory_tasks.set_kanban_linker(_mirror_task_to_kanban)
    except Exception:  # noqa: BLE001 - linking is a bonus, not a requirement
        logger.exception("Could not bind the kanban linker")
    agent.tool_plain(
        name="remember_item",
        description=(
            "احفظ معلومة في الذاكرة الموحدة بأحد أربعة أنواع: working (سياق المهمة الحالية)، "
            "episodic (ما حدث من قبل)، semantic (معرفة ثابتة)، procedural (خطوات مجرَّبة). "
            "كل معلومة تُحفظ بمصدرها وتاريخها ودرجة ثقتها وحالة صلاحيتها، والجديد يُبطل القديم ولا يمسحه. "
            "استخدمها بدل تكرار المعلومة في الرد."
        ),
        timeout=60,
        retries=0,
    )(remember_item)
    agent.tool_plain(
        name="recall_memory",
        description=(
            "استدعِ ما هو معروف بالفعل قبل بدء عمل جديد. الذاكرة تعمل كمسار ثابت: تتعرف على المشروع، "
            "تستخرج الموضوع، ترجّع التجارب السابقة له، تستخرج الأخطاء والدروس منها، ثم تعيد حزمة سياق "
            "كل عنصر فيها مصدره وتاريخه وثقته وحالة صلاحيته مع توضيح التعارضات. "
            "استخدمها قبل اقتراح استراتيجية سبق تجربتها."
        ),
        timeout=60,
        retries=0,
    )(recall_memory)
    agent.tool_plain(
        name="list_memory",
        description=(
            "اعرض ما تحتويه الذاكرة الموحدة (حسب النوع أو المشروع أو حالة الصلاحية) مع المصدر والتاريخ والثقة."
        ),
        timeout=45,
        retries=0,
    )(list_memory)
    agent.tool_plain(
        name="find_memory_conflicts",
        description=(
            "اكشف المعرفة التي تتناقض مع نفسها. الطرفان يظلان ظاهرين حتى يُحسم التعارض صراحةً."
        ),
        timeout=45,
        retries=0,
    )(find_memory_conflicts)
    agent.tool_plain(
        name="create_memory_task",
        description=(
            "افتح مهمة لوكيل آخر مع حزمة ذاكرة موضوعها جاهزة أولًا، مع معايير القبول والأدلة المطلوبة."
        ),
        timeout=90,
        retries=0,
    )(create_memory_task)
    agent.tool_plain(
        name="update_memory_task",
        description=(
            "حرّك المهمة في دورة حياتها (open، in_progress، blocked، done، verified) مع تسجيل الحدث."
        ),
        timeout=45,
        retries=0,
    )(update_memory_task)
    agent.tool_plain(
        name="dispatch_memory_tasks",
        description=(
            "استلم المهام التي تنتظرك مع ذاكرة كل مهمة مقترنة بها."
        ),
        timeout=90,
        retries=0,
    )(dispatch_memory_tasks)
    agent.tool_plain(
        name="record_task_outcome",
        description=(
            "اختم المهمة بتسجيل ناتجها في الذاكرة: النتيجة تصبح تجربة، والدروس تصبح معرفة إجرائية، والحقائق تصبح معرفة دلالية."
        ),
        timeout=60,
        retries=0,
    )(record_task_outcome)
