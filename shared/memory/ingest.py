"""Fill the unified memory from what the system already wrote.

Two bridges:

* **sessions -> episodic memory**: an old conversation (or a part of one)
  becomes one episode with its session id as the source reference, so the
  memory can point back to the exact transcript.
* **SIRA findings -> semantic memory**: the verified research of SIRA becomes
  stable semantic items, with the same provenance rules (source, date,
  confidence).

Both writers are idempotent per source: re-running them updates the same
topic key instead of piling up duplicates.
"""
from __future__ import annotations

import json
from typing import Any

import psycopg

from .store import write_item

# Which project a research domain belongs to, so the unified memory groups
# knowledge the way the agents think about it.
PROJECT_BY_DOMAIN = {
    "markets": "trading",
    "trading": "trading",
    "egypt_economy": "trading",
    "egypt_economy_ar": "trading",
    "egypt_macro": "trading",
    "ml_concepts": "research",
    "ml_research": "research",
    "ai_research": "research",
    "research_paper": "research",
    "learning_tools": "automation",
    "agent_self_learning": "automation",
    "technology_ai": "software",
    "technology_ai_ar": "software",
    "technology_ai_platforms": "software",
    "technology_developer_platforms": "software",
    "technology_containers_devops": "software",
    "technology_cybersecurity_advisories": "security",
    "ai_business": "business",
    "business_ar": "business",
}


def _session_source_ref(session_id: str, msg_index: int | None = None) -> str:
    if msg_index is None:
        return f"session:{session_id}"
    return f"session:{session_id}#msg:{msg_index}"


async def ingest_sessions_as_episodes(
    database_url: str,
    *,
    query: str = "",
    project: str = "",
    domain: str = "",
    limit: int = 15,
    min_messages: int = 3,
    include_memory_rows: bool = True,
) -> dict[str, Any]:
    """Turn past conversations into episodic memory items.

    Two passes: the ranked discovery of the session index, then the recent
    sessions, so a topic that the ranking missed still lands in memory with
    its own project tag.
    """
    from shared.session_search.engine import search_sessions

    payload = search_sessions(
        query,
        limit=max(1, min(limit, 25)),
        detail="adaptive",
        include_memory=include_memory_rows,
        refresh=True,
    )
    records: list[dict[str, Any]] = list(payload.get("results") or [])
    seen = {str(record.get("session_id")) for record in records}
    browse = search_sessions(
        "", limit=max(limit * 3, 20), include_memory=include_memory_rows, refresh=False
    )
    for record in browse.get("results", []):
        session_id = str(record.get("session_id"))
        if session_id in seen:
            continue
        seen.add(session_id)
        records.append(record)
        if len(records) >= limit * 3:
            break

    created: list[dict[str, Any]] = []
    skipped = 0
    for record in records:
        session = record.get("session") or {}
        messages = session.get("messages") or []
        if not messages:
            # the browse shape only lists sessions; read one to get its content
            detail = search_sessions(
                session_id=str(record.get("session_id")),
                include_memory=include_memory_rows,
                refresh=False,
            )
            session = detail.get("session") or session
            messages = session.get("messages") or detail.get("results") or []
        if len(messages) < min_messages:
            skipped += 1
            continue
        excerpt = "\n".join(
            f"{message.get('role', '')}: {str(message.get('content', ''))[:400]}"
            for message in messages[:4]
        )
        title = record.get("title") or session_id_label(record)
        content = f"{title}\n{excerpt}"[:2000]
        item = await write_item(
            database_url,
            memory_type="episodic",
            content=content,
            topic=f"episode:{record.get('session_id')}",
            title=title[:160],
            project=project,
            domain=domain,
            confidence="unreviewed",
            source_ref=_session_source_ref(str(record.get("session_id"))),
            source_urls=[],
            publisher="assistant_session",
            session_id=str(record.get("session_id")),
            tags=[tag for tag in (query.split() or []) if tag][:6],
            metadata={
                "message_count": session.get("total_messages") or len(messages),
                "started_at": record.get("started_at") or "",
                "source": record.get("source") or "",
                "outcome": "unknown",
            },
        )
        created.append(item)
        if len(created) >= limit:
            break
    return {"episodes": len(created), "skipped": skipped, "items": created}


def session_id_label(record: dict[str, Any]) -> str:
    session = record.get("session") or {}
    messages = session.get("messages") or []
    for message in messages:
        if message.get("role") == "user":
            return str(message.get("content", ""))[:120]
    return str(record.get("session_id"))[:120]


async def ingest_findings_as_semantic(
    database_url: str,
    *,
    domain: str = "",
    include_unreviewed: bool = False,
    limit: int = 200,
) -> dict[str, Any]:
    """Turn SIRA's stored findings into semantic memory items."""
    clauses = ["status = 'active'"]
    params: list[Any] = []
    if domain:
        clauses.append("domain = %s")
        params.append(domain)
    if not include_unreviewed:
        clauses.append("confidence <> 'unreviewed'")
    params.append(max(1, min(int(limit), 500)))
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT id, topic_key, domain, statement, confidence, source_urls, publishers,"
            " observed_at, metadata FROM sira_findings WHERE "
            + " AND ".join(clauses)
            + " ORDER BY observed_at DESC LIMIT %s",
            params,
        )
        rows = await cur.fetchall()
    created: list[dict[str, Any]] = []
    for row in rows:
        metadata = row[8] if isinstance(row[8], dict) else json.loads(row[8] or "{}")
        confidence = "verified" if row[3] == "verified" else "provisional"
        if metadata.get("owner_decision") == "confirmed" or row[3] == "verified":
            confidence = "verified"
        finding_domain = str(row[2] or domain or "")
        item = await write_item(
            database_url,
            memory_type="semantic",
            content=row[3],
            topic=f"finding:{row[1]}",
            title=row[3][:120],
            project=PROJECT_BY_DOMAIN.get(finding_domain, finding_domain),
            domain=finding_domain,
            confidence=confidence,
            source_ref=f"sira_finding:{row[0]}",
            source_urls=list(row[5] or []),
            publisher=", ".join(list(row[6] or [])[:3]),
            observed_at=row[7].isoformat() if hasattr(row[7], "isoformat") else None,
            metadata={"sira_finding_id": row[0], "kind": metadata.get("kind", "standard")},
        )
        created.append(item)
    return {"semantic_items": len(created), "items": created}
