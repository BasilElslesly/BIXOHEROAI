"""Automatic linking between memory items.

The unified memory stored items properly but never related them: the
``bixo_memory_relations`` table stayed empty, so every fact was an island.
This module creates the links automatically and expands recall across them.

Relations used here:

``same_topic``      two different claims about the same topic
``same_project``    two items that belong to the same project context
``supersedes``      the new version of a claim and the version it replaced
``derived_from``    a lesson, error or fact that came out of an episode
``conflicts_with``  two items whose claims contradict each other
"""

from __future__ import annotations

import json
from typing import Any

MAX_PROJECT_LINKS = 4
MAX_TOPIC_LINKS = 4


async def link_items(
    database_url: str,
    from_id: int,
    to_id: int,
    relation: str,
    *,
    note: str = "",
) -> bool:
    """Create one relation. Duplicates are ignored."""
    if not from_id or not to_id or from_id == to_id:
        return False
    import psycopg

    try:
        async with (
            await psycopg.AsyncConnection.connect(database_url) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute(
                "INSERT INTO bixo_memory_relations (from_id, to_id, relation, note)"
                " VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (int(from_id), int(to_id), relation, note),
            )
            inserted = cur.rowcount
            await conn.commit()
    except Exception:  # noqa: BLE001 - a link is an enrichment, never a blocker
        return False
    return bool(inserted)


async def link_many(
    database_url: str,
    pairs: list[tuple[int, int, str, str]],
) -> int:
    """Insert many relations in one transaction (one connection, one commit)."""
    if not pairs:
        return 0
    import psycopg

    try:
        async with (
            await psycopg.AsyncConnection.connect(database_url) as conn,
            conn.cursor() as cur,
        ):
            for from_id, to_id, relation, note in pairs:
                await cur.execute(
                    "INSERT INTO bixo_memory_relations (from_id, to_id, relation, note)"
                    " VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                    (int(from_id), int(to_id), relation, note),
                )
            await conn.commit()
    except Exception:  # noqa: BLE001 - linking is an enrichment, never a blocker
        return 0
    return len(pairs)


async def link_context(
    database_url: str,
    *,
    item_id: int,
    topic_key: str = "",
    project: str = "",
    domain: str = "",
    memory_type: str = "",
    superseded_id: int | None = None,
    derived_ids: list[int] | None = None,
) -> dict[str, int]:
    """Relate a freshly written item to everything it belongs with."""
    counts = {"same_topic": 0, "same_project": 0, "supersedes": 0, "derived_from": 0}
    if not item_id:
        return counts

    pairs: list[tuple[int, int, str, str]] = []
    if superseded_id:
        pairs.append(
            (int(superseded_id), int(item_id), "supersedes", "النسخة الأحدث من الادعاء نفسه")
        )
    for other in derived_ids or []:
        pairs.append(
            (int(item_id), int(other), "derived_from", "مستخرَجة من هذا الحدث")
        )

    candidates = await _neighbours(
        database_url,
        topic_key=topic_key,
        project=project,
        domain=domain,
        memory_type=memory_type,
    )
    for other_id, relation in candidates:
        if relation == "same_topic":
            pairs.append(
                (int(item_id), int(other_id), "same_topic", "ادعاءان عن الموضوع نفسه")
            )
        elif relation == "same_project":
            pairs.append(
                (int(item_id), int(other_id), "same_project", "ضمن سياق المشروع نفسه")
            )

    # One transaction for all the links of this write.
    await link_many(database_url, pairs)
    for _from_id, _to_id, relation, _note in pairs:
        if relation in counts:
            counts[relation] += 1
    return counts


async def _neighbours(
    database_url: str,
    *,
    topic_key: str,
    project: str,
    domain: str,
    memory_type: str,
) -> list[tuple[int, str]]:
    """Candidate neighbours: same topic first, then same project context."""
    if not topic_key and not project:
        return []
    import psycopg

    found: list[tuple[int, str]] = []
    seen: set[int] = set()
    try:
        async with (
            await psycopg.AsyncConnection.connect(database_url) as conn,
            conn.cursor() as cur,
        ):
            if topic_key:
                await cur.execute(
                    """SELECT id FROM bixo_memory_items
                        WHERE topic_key = %s AND validity IN ('valid','disputed','pending_review')
                        ORDER BY id DESC LIMIT %s""",
                    (topic_key, MAX_TOPIC_LINKS * 2),
                )
                for row in await cur.fetchall():
                    other = int(row[0])
                    if other not in seen:
                        seen.add(other)
                        found.append((other, "same_topic"))
            if project:
                await cur.execute(
                    """SELECT id FROM bixo_memory_items
                        WHERE project = %s AND validity IN ('valid','disputed','pending_review')
                          AND (%s = '' OR domain = %s OR memory_type = %s)
                        ORDER BY id DESC LIMIT %s""",
                    (project, domain, domain, memory_type, MAX_PROJECT_LINKS * 2),
                )
                for row in await cur.fetchall():
                    other = int(row[0])
                    if other not in seen:
                        seen.add(other)
                        found.append((other, "same_project"))
    except Exception:  # noqa: BLE001
        return found
    topic_links = [pair for pair in found if pair[1] == "same_topic"][:MAX_TOPIC_LINKS]
    project_links = [pair for pair in found if pair[1] == "same_project"][:MAX_PROJECT_LINKS]
    return topic_links + project_links


async def expand_related(
    database_url: str,
    item_ids: list[int],
    *,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """Pull one-hop neighbours of the given items (the linked context)."""
    ids = [int(i) for i in item_ids if i][:40]
    if not ids:
        return []
    import psycopg

    try:
        async with (
            await psycopg.AsyncConnection.connect(database_url) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute(
                """SELECT i.id, i.memory_type, i.title, i.content, i.confidence,
                          i.validity, i.source_ref, i.publisher, i.observed_at,
                          i.project, i.domain, i.topic_key, i.tags, i.source_urls,
                          r.relation, r.note
                     FROM bixo_memory_relations r
                     JOIN bixo_memory_items i
                       ON i.id = CASE WHEN r.from_id = ANY(%s) THEN r.to_id ELSE r.from_id END
                    WHERE (r.from_id = ANY(%s) OR r.to_id = ANY(%s))
                      AND i.validity IN ('valid','disputed','pending_review')
                    ORDER BY i.observed_at DESC, i.id DESC
                    LIMIT %s""",
                (ids, ids, ids, max(1, min(int(limit), 60))),
            )
            rows = await cur.fetchall()
    except Exception:  # noqa: BLE001
        return []

    results: list[dict[str, Any]] = []
    for row in rows:
        results.append(
            {
                "id": int(row[0]),
                "memory_type": str(row[1] or ""),
                "title": str(row[2] or ""),
                "content": str(row[3] or "")[:1200],
                "confidence": str(row[4] or "unreviewed"),
                "validity": str(row[5] or "valid"),
                "source_ref": str(row[6] or ""),
                "publisher": str(row[7] or ""),
                "observed_at": str(row[8] or ""),
                "project": str(row[9] or ""),
                "domain": str(row[10] or ""),
                "topic_key": str(row[11] or ""),
                "tags": list(row[12] or []),
                "source_urls": list(row[13] or []),
                "relation": str(row[14] or ""),
                "relation_note": str(row[15] or ""),
            }
        )
    return results


async def link_conflict(
    database_url: str, left_id: int, right_id: int, *, note: str = ""
) -> bool:
    """Relate two items that contradict each other."""
    return await link_items(
        database_url, int(left_id), int(right_id), "conflicts_with",
        note=note or "ادعاءان متعارضان",
    )


def relations_as_json(links: list[dict[str, Any]]) -> str:
    """Small helper for metadata payloads."""
    return json.dumps(
        [{"id": link["id"], "relation": link["relation"]} for link in links],
        ensure_ascii=False,
    )
