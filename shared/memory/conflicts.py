"""Detect and track contradictions between memory items.

Two items conflict when they answer the same topic inside the same project
but carry different claims. Conflicts are never resolved by deleting an item:
both stay visible, both are marked ``disputed`` so no agent reuses one of them
silently, and the owner (or the agent that owns the topic) resolves it.
"""
from __future__ import annotations

import json
from typing import Any

import psycopg


async def detect_conflicts(
    database_url: str, *, project: str = "", limit: int = 50
) -> list[dict[str, Any]]:
    """Find open conflicts between current items of the same topic."""
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        if project:
            await cur.execute(
                "SELECT topic_key, project, claim_signature, count(*) FROM bixo_memory_items"
                " WHERE validity = 'valid' AND project = %s"
                " GROUP BY topic_key, project, claim_signature"
                " HAVING count(*) >= 1",
                (project,),
            )
        else:
            await cur.execute(
                "SELECT topic_key, project, claim_signature, count(*) FROM bixo_memory_items"
                " WHERE validity = 'valid'"
                " GROUP BY topic_key, project, claim_signature HAVING count(*) >= 1"
            )
        grouped = await cur.fetchall()
        by_topic: dict[tuple[str, str], list[str]] = {}
        for topic_key, scope, signature, _count in grouped:
            by_topic.setdefault((topic_key, scope or ""), []).append(signature)
        conflicts: list[dict[str, Any]] = []
        for (topic_key, scope), signatures in by_topic.items():
            if len(signatures) < 2:
                continue
            await cur.execute(
                "SELECT id, content, confidence, observed_at, source_ref, publisher, claim_signature"
                " FROM bixo_memory_items WHERE topic_key = %s AND validity = 'valid'"
                " AND COALESCE(project,'') = %s ORDER BY observed_at DESC",
                (topic_key, scope),
            )
            rows = await cur.fetchall()
            for index, left in enumerate(rows):
                for right in rows[index + 1:]:
                    if left[6] == right[6]:
                        continue
                    detail = {
                        "left_content": left[1][:400],
                        "right_content": right[1][:400],
                        "left_confidence": left[2],
                        "right_confidence": right[2],
                        "left_source": left[4],
                        "right_source": right[4],
                    }
                    await cur.execute(
                        "INSERT INTO bixo_memory_conflicts"
                        " (topic_key, project, left_id, right_id, kind, detail)"
                        " VALUES (%s,%s,%s,%s,'contradiction',%s::jsonb)"
                        " ON CONFLICT (left_id, right_id) DO UPDATE SET detail = EXCLUDED.detail"
                        " RETURNING id",
                        (topic_key, scope, left[0], right[0], json.dumps(detail, ensure_ascii=False)),
                    )
                    conflict_row = await cur.fetchone()
                    conflict_id = int(conflict_row[0]) if conflict_row else None
                    await cur.execute(
                        "UPDATE bixo_memory_items SET validity = 'disputed', updated_at = now()"
                        " WHERE id IN (%s, %s)",
                        (left[0], right[0]),
                    )
                    try:
                        from .linking import link_conflict

                        await link_conflict(
                            database_url, int(left[0]), int(right[0]),
                            note="ادعاءان متعارضان",
                        )
                    except Exception:  # noqa: BLE001 - linking never blocks detection
                        pass
                    conflicts.append(
                        {
                            "id": conflict_id,
                            "topic_key": topic_key,
                            "project": scope,
                            "left_id": left[0],
                            "right_id": right[0],
                            "detail": detail,
                        }
                    )
                    if len(conflicts) >= limit:
                        break
                if len(conflicts) >= limit:
                    break
            if len(conflicts) >= limit:
                break
        await conn.commit()
    return conflicts


async def list_conflicts(
    database_url: str, *, status: str = "open", project: str = "", limit: int = 20
) -> list[dict[str, Any]]:
    clauses = ["status = %s"]
    params: list[Any] = [status]
    if project:
        clauses.append("project = %s")
        params.append(project)
    params.append(max(1, min(int(limit), 100)))
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            f"SELECT * FROM bixo_memory_conflicts WHERE {' AND '.join(clauses)}"
            " ORDER BY created_at DESC LIMIT %s",
            params,
        )
        rows = await cur.fetchall()
    results = []
    for row in rows:
        record = {
            "id": row[0],
            "topic_key": row[1],
            "project": row[2],
            "left_id": row[3],
            "right_id": row[4],
            "kind": row[5],
            "detail": row[6] if isinstance(row[6], dict) else json.loads(row[6] or "{}"),
            "status": row[7],
            "created_at": row[8].isoformat() if hasattr(row[8], "isoformat") else str(row[8]),
        }
        results.append(record)
    return results


async def resolve_conflict(
    database_url: str, conflict_id: int, *, winner_id: int, note: str = ""
) -> bool:
    """Close a conflict: the winner keeps ``valid`` and the loser is superseded."""
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT left_id, right_id FROM bixo_memory_conflicts WHERE id = %s", (conflict_id,)
        )
        row = await cur.fetchone()
        if row is None:
            await conn.commit()
            return False
        left_id, right_id = int(row[0]), int(row[1])
        loser_id = right_id if int(winner_id) == left_id else left_id
        await cur.execute(
            "UPDATE bixo_memory_items SET validity = 'superseded', updated_at = now(),"
            " metadata = metadata || %s::jsonb WHERE id = %s",
            (json.dumps({"conflict_resolution": note or "resolved"}, ensure_ascii=False), loser_id),
        )
        await cur.execute(
            "UPDATE bixo_memory_items SET validity = 'valid', updated_at = now()"
            " WHERE id = %s AND validity = 'disputed'",
            (int(winner_id),),
        )
        await cur.execute(
            "UPDATE bixo_memory_conflicts SET status = 'resolved' WHERE id = %s", (conflict_id,)
        )
        await cur.execute(
            "SELECT topic_key, project, domain FROM bixo_memory_items WHERE id = %s",
            (int(winner_id),),
        )
        winner_row = await cur.fetchone()
        await conn.commit()

    # Learning from the mistake: the resolution becomes a rule, not just a
    # status change, so the next time the system meets this contradiction it
    # already knows which side won and why.
    try:
        from .store import write_item

        topic_key = str(winner_row[0]) if winner_row else ""
        project = str(winner_row[1]) if winner_row else ""
        domain = str(winner_row[2]) if winner_row else ""
        await write_item(
            database_url,
            memory_type="procedural",
            content=(
                "قاعدة مستقلة: التعارض حُلّ، والفائز هو المعتمد. السبب: "
                + (note or "حُسم بسلطة صاحب القرار")
            ),
            topic=f"{topic_key}:rule",
            title="\u0642\u0627\u0639\u062f\u0629 \u0645\u0646 \u062a\u0639\u0627\u0631\u0636 \u0645\u0639\u0641\u0648\u0642",
            project=project,
            domain=domain,
            confidence="provisional",
            source_ref=f"conflict:{conflict_id}",
            metadata={"kind": "lesson", "conflict_id": conflict_id},
            embed=False,
        )
    except Exception:  # noqa: BLE001 - the rule is an enrichment, never a blocker
        pass
    return True
