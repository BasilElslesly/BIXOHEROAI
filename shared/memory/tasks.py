"""Task orchestration between agents.

Agents do not message each other and wait: a task is a row with an owner, a
status, acceptance criteria, evidence and dependencies, and every state change
is an event. A dispatched task can carry a memory context pack, so the agent
receives the relevant past experience with the work instead of searching for
it itself.
"""
from __future__ import annotations

import json
from typing import Any

import psycopg

from .recall import recall_context
from .schema import TASK_STATUSES, ensure_schema


def _task_row_to_dict(row: tuple) -> dict[str, Any]:
    names = [
        "id", "title", "detail", "project", "domain", "created_by", "assigned_to",
        "status", "priority", "acceptance_criteria", "evidence", "depends_on",
        "result", "result_meta", "memory_refs", "created_at", "updated_at", "due_at",
    ]
    data = dict(zip(names, list(row)))
    for key in ("acceptance_criteria", "evidence", "depends_on", "memory_refs", "result_meta"):
        value = data.get(key)
        if isinstance(value, str):
            try:
                data[key] = json.loads(value)
            except json.JSONDecodeError:
                data[key] = []
    for key in ("created_at", "updated_at", "due_at"):
        value = data.get(key)
        if hasattr(value, "isoformat"):
            data[key] = value.isoformat()
    return data


#: Board link adapter. The shared layer may not import the platform's kanban
#: (ADR-009), so the orchestrator injects a callable that creates the card and
#: returns its id. Everything else stays on this side.
_KANBAN_LINKER: Any = None


def set_kanban_linker(linker) -> None:
    """Inject the adapter that mirrors a memory task onto the kanban board."""
    global _KANBAN_LINKER
    _KANBAN_LINKER = linker


def kanban_linker():
    return _KANBAN_LINKER


async def create_task(
    database_url: str,
    *,
    title: str,
    detail: str = "",
    project: str = "",
    domain: str = "",
    assigned_to: str = "",
    created_by: str = "basillio",
    priority: int = 50,
    acceptance_criteria: list[str] | None = None,
    depends_on: list[int] | None = None,
    evidence: list[dict[str, Any]] | None = None,
    due_at: str | None = None,
    memory_refs: list[int] | None = None,
    attach_context: bool = True,
) -> dict[str, Any]:
    """Open a task, optionally pre-loaded with the memory of its subject."""
    if not title.strip():
        raise ValueError("task title cannot be empty")
    await ensure_schema(database_url)
    context: dict[str, Any] = {}
    if attach_context:
        context = await recall_context(
            database_url,
            f"{title} {detail}".strip(),
            project_hint=project,
            assigned_to=assigned_to,
        )
        ids = [entry["id"] for entry in context.get("step_3_episodes", [])]
        ids += [entry["id"] for entry in context.get("step_4_lessons", [])]
        ids += [entry["id"] for entry in context.get("step_4_errors", [])]
        ids += [entry["id"] for entry in context.get("step_4_facts", [])]
        memory_refs = list(dict.fromkeys(list(memory_refs or []) + ids))
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """
            INSERT INTO bixo_memory_tasks
                (title, detail, project, domain, created_by, assigned_to, priority,
                 acceptance_criteria, evidence, depends_on, memory_refs, due_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s::jsonb,%s::timestamptz)
            RETURNING id
            """,
            (
                title.strip(),
                detail.strip(),
                project or context.get("step_1_project", {}).get("project", ""),
                domain or context.get("step_1_project", {}).get("project", ""),
                created_by or "basillio",
                assigned_to or "",
                int(priority),
                json.dumps(list(acceptance_criteria or []), ensure_ascii=False),
                json.dumps(list(evidence or []), ensure_ascii=False),
                json.dumps([int(dep) for dep in (depends_on or [])], ensure_ascii=False),
                json.dumps([int(ref) for ref in (memory_refs or [])], ensure_ascii=False),
                due_at,
            ),
        )
        row = await cur.fetchone()
        task_id = int(row[0])
        await cur.execute(
            "INSERT INTO bixo_memory_task_events (task_id, event, actor, detail)"
            " VALUES (%s,'created',%s,%s::jsonb)",
            (
                task_id,
                created_by or "basillio",
                json.dumps(
                    {
                        "assigned_to": assigned_to,
                        "project": project,
                        "memory_refs": memory_refs or [],
                        "context_attached": bool(context),
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        await conn.commit()

    kanban_card_id = None
    linker = kanban_linker()
    if linker is not None and assigned_to:
        # لوحة واحدة من ناحيتين: المهمة في الذاكرة والبطاقة على كانبان.
        try:
            card = await linker(
                {
                    "id": task_id,
                    "title": title.strip(),
                    "detail": detail.strip(),
                    "project": project or context.get("step_1_project", {}).get("project", ""),
                    "assigned_to": assigned_to,
                    "created_by": created_by or "basillio",
                    "priority": int(priority),
                    "acceptance_criteria": list(acceptance_criteria or []),
                    "memory_refs": list(memory_refs or []),
                }
            )
            kanban_card_id = int(card.get("id")) if card else None
        except Exception:  # noqa: BLE001 - ربط اللوحة لا يمنع فتح المهمة
            pass
        if kanban_card_id:
            async with (
                await psycopg.AsyncConnection.connect(database_url) as conn,
                conn.cursor() as cur,
            ):
                await cur.execute(
                    "UPDATE bixo_memory_tasks SET kanban_card_id = %s WHERE id = %s",
                    (kanban_card_id, task_id),
                )
                await conn.commit()

    task = await get_task(database_url, task_id)
    if task is None:
        return {"id": task_id}
    task["context"] = context
    if kanban_card_id:
        task["kanban_card_id"] = kanban_card_id
    return task


async def get_task(database_url: str, task_id: int) -> dict[str, Any] | None:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute("SELECT * FROM bixo_memory_tasks WHERE id = %s", (task_id,))
        row = await cur.fetchone()
    if row is None:
        return None
    return _task_row_to_dict(row)


async def update_task(
    database_url: str,
    task_id: int,
    *,
    status: str | None = None,
    result: str | None = None,
    assigned_to: str | None = None,
    priority: int | None = None,
    evidence: list[dict[str, Any]] | None = None,
    acceptance_criteria: list[str] | None = None,
    result_meta: dict[str, Any] | None = None,
    actor: str = "",
    note: str = "",
) -> dict[str, Any] | None:
    """Move a task along its lifecycle and record the change as an event."""
    if status is not None and status not in TASK_STATUSES:
        raise ValueError(f"unknown task status: {status}")
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute("SELECT * FROM bixo_memory_tasks WHERE id = %s", (task_id,))
        row = await cur.fetchone()
        if row is None:
            await conn.commit()
            return None
        current = _task_row_to_dict(row)
        new_status = status or current["status"]
        await cur.execute(
            "UPDATE bixo_memory_tasks SET status=%s, result=COALESCE(%s, result),"
            " assigned_to=COALESCE(NULLIF(%s,''), assigned_to),"
            " priority=COALESCE(%s, priority),"
            " evidence=COALESCE(%s::jsonb, evidence),"
            " acceptance_criteria=COALESCE(%s::jsonb, acceptance_criteria),"
            " result_meta=COALESCE(%s::jsonb, result_meta), updated_at=now()"
            " WHERE id=%s",
            (
                new_status,
                result,
                assigned_to or "",
                priority,
                json.dumps(evidence, ensure_ascii=False) if evidence is not None else None,
                json.dumps(acceptance_criteria, ensure_ascii=False) if acceptance_criteria is not None else None,
                json.dumps(result_meta, ensure_ascii=False) if result_meta is not None else None,
                task_id,
            ),
        )
        await cur.execute(
            "INSERT INTO bixo_memory_task_events (task_id, event, actor, detail)"
            " VALUES (%s,%s,%s,%s::jsonb)",
            (
                task_id,
                "status_changed" if status and status != current["status"] else "updated",
                actor or "",
                json.dumps({"from": current["status"], "to": new_status, "note": note}, ensure_ascii=False),
            ),
        )
        await conn.commit()
    return await get_task(database_url, task_id)


async def list_tasks(
    database_url: str,
    *,
    status: str = "",
    assigned_to: str = "",
    project: str = "",
    limit: int = 20,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = %s")
        params.append(status)
    if assigned_to:
        clauses.append("assigned_to = %s")
        params.append(assigned_to)
    if project:
        clauses.append("project = %s")
        params.append(project)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(max(1, min(int(limit), 100)))
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            f"SELECT * FROM bixo_memory_tasks{where} ORDER BY priority DESC, created_at ASC LIMIT %s",
            params,
        )
        rows = await cur.fetchall()
    return [_task_row_to_dict(row) for row in rows]


async def task_events(database_url: str, task_id: int, *, limit: int = 50) -> list[dict[str, Any]]:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT id, task_id, event, actor, detail, created_at FROM bixo_memory_task_events"
            " WHERE task_id = %s ORDER BY created_at DESC LIMIT %s",
            (task_id, max(1, min(int(limit), 200))),
        )
        rows = await cur.fetchall()
    events = []
    for row in rows:
        detail = row[4] if isinstance(row[4], dict) else json.loads(row[4] or "{}")
        events.append(
            {
                "id": row[0],
                "event": row[2],
                "actor": row[3],
                "detail": detail,
                "created_at": row[5].isoformat() if hasattr(row[5], "isoformat") else str(row[5]),
            }
        )
    return events


async def dispatch_tasks(
    database_url: str,
    *,
    assigned_to: str,
    project: str = "",
    include_context: bool = True,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Give an agent the tasks waiting for it, each with its memory attached."""
    tasks = await list_tasks(
        database_url, assigned_to=assigned_to, project=project, limit=limit
    )
    ready: list[dict[str, Any]] = []
    for task in tasks:
        if task["status"] not in {"open", "in_progress"}:
            continue
        dependencies = task.get("depends_on") or []
        if dependencies:
            blockers = await list_tasks(database_url, limit=200)
            states = {item["id"]: item["status"] for item in blockers}
            if any(states.get(int(dep)) not in {"done", "verified"} for dep in dependencies):
                task["blocked_by"] = [
                    {"task_id": int(dep), "status": states.get(int(dep))} for dep in dependencies
                ]
        if include_context:
            context = await recall_context(
                database_url,
                f"{task['title']} {task['detail']}".strip(),
                project_hint=task.get("project", ""),
                assigned_to=assigned_to,
                task_id=task["id"],
            )
            task["context"] = context
        ready.append(task)
    return ready


async def record_outcome(
    database_url: str,
    *,
    task_id: int,
    summary: str,
    outcome: str = "neutral",
    lessons: list[str] | None = None,
    errors: list[str] | None = None,
    facts: list[str] | None = None,
    source_ref: str = "",
    session_id: str = "",
    confidence: str = "provisional",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Store what a finished attempt produced.

    The outcome becomes an episode, its lessons become procedural knowledge,
    its facts become semantic knowledge, and every new item is linked back to
    the task so the next attempt starts from here.
    """
    from .store import write_item

    task = await get_task(database_url, task_id)
    project = (task or {}).get("project") or ""
    domain = (task or {}).get("domain") or ""
    episode = await write_item(
        database_url,
        memory_type="episodic",
        content=summary,
        topic=summary[:120],
        title=(task or {}).get("title", summary[:80]),
        project=project,
        domain=domain,
        confidence=confidence,
        source_ref=source_ref,
        session_id=session_id,
        task_id=task_id,
        tags=tags or [],
        metadata={"outcome": outcome, "task_id": task_id},
    )
    created: list[dict[str, Any]] = [episode]
    for lesson in lessons or []:
        created.append(
            await write_item(
                database_url,
                memory_type="procedural",
                content=lesson,
                topic=lesson[:120],
                title=lesson[:80],
                project=project,
                domain=domain,
                confidence=confidence,
                source_ref=source_ref,
                session_id=session_id,
                task_id=task_id,
                tags=tags or [],
                metadata={"outcome": outcome, "task_id": task_id, "kind": "lesson"},
            )
        )
    for error in errors or []:
        created.append(
            await write_item(
                database_url,
                memory_type="procedural",
                content=error,
                topic=error[:120],
                title=error[:80],
                project=project,
                domain=domain,
                confidence=confidence,
                source_ref=source_ref,
                session_id=session_id,
                task_id=task_id,
                tags=tags or [],
                metadata={"outcome": "failure", "task_id": task_id, "kind": "error"},
            )
        )
    for fact in facts or []:
        created.append(
            await write_item(
                database_url,
                memory_type="semantic",
                content=fact,
                topic=fact[:120],
                title=fact[:80],
                project=project,
                domain=domain,
                confidence=confidence,
                source_ref=source_ref,
                session_id=session_id,
                task_id=task_id,
                tags=tags or [],
                metadata={"outcome": outcome, "task_id": task_id, "kind": "fact"},
            )
        )
    # The episode is the parent of every lesson, error and fact it produced:
    # linking them keeps the learning trail explicit and retrievable.
    derived_ids = [int(item["id"]) for item in created if int(item["id"]) != int(episode["id"])]
    if derived_ids:
        try:
            from .linking import link_items

            for derived_id in derived_ids:
                await link_items(
                    database_url,
                    int(episode["id"]),
                    derived_id,
                    "derived_from",
                    note="مستخرجة من هذا الحدث",
                )
        except Exception:  # noqa: BLE001 - linking is an enrichment, never a blocker
            pass
    await update_task(
        database_url,
        task_id,
        status="done",
        result=summary,
        actor="memory",
        note="outcome recorded in unified memory",
        result_meta={"outcome": outcome, "memory_item_ids": [item["id"] for item in created]},
    )
    return {
        "task_id": task_id,
        "episode_id": episode["id"],
        "items": created,
        "outcome": outcome,
    }
