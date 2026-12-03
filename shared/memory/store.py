"""Write and read unified memory items with provenance and validity.

Writing an item is never destructive: a new version of the same topic
supersedes the previous one and the old row stays as the audit trail. Facts
that disagree (same topic, different claim) are recorded as a conflict and
both items are marked ``disputed`` so no agent silently reuses one of them.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any

_LOG = logging.getLogger("bixo.memory.store")

import psycopg

from .schema import CONFIDENCE_LEVELS, MEMORY_TYPES, VALIDITY_STATES, ensure_schema

_WORD_RE = re.compile(r"[^\w؀-ۿ]+", re.UNICODE)


def normalize(text: str) -> str:
    """Casefolded, punctuation-free text used for signatures and matching."""
    return " ".join(_WORD_RE.sub(" ", str(text or "")).casefold().split())


def claim_signature(text: str) -> str:
    """Fingerprint of the claim itself; two different claims never collide."""
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()[:32]


def topic_key_for(topic: str, extra: str = "") -> str:
    """Stable key for a topic so a new version can supersede the old one."""
    digest = hashlib.sha256(f"{str(topic).strip().lower()}|{extra}".encode("utf-8")).hexdigest()
    return digest[:32]


async def _embed(texts: list[str]) -> list[list[float] | None]:
    """Embed with the orchestrator model; keyword search still works without it."""
    if not texts:
        return []
    try:
        from shared.sira.rag import _ensure_orchestrator_importable

        _ensure_orchestrator_importable()
        from app.config import Settings
        from app.memory import embed_texts

        settings = Settings()
    except Exception:  # noqa: BLE001 - embeddings are optional
        return [None] * len(texts)
    vectors: list[list[float] | None] = []
    try:
        embedded = await embed_texts(settings, texts)
    except Exception:  # noqa: BLE001 - keep going without vectors
        embedded = []
    for index in range(len(texts)):
        vector = embedded[index] if index < len(embedded) else None
        if vector is not None and len(vector) != 1024:
            vector = None
        vectors.append(vector)
    return vectors


def _vector_literal(vector: list[float] | None) -> str | None:
    if not vector:
        return None
    return "[" + ",".join(f"{float(v):.8f}" for v in vector) + "]"


async def _refresh_same_claim(
    database_url: str,
    *,
    topic_key: str,
    signature: str,
    memory_type: str,
    project: str,
    domain: str,
    content: str,
    source_urls: list[str],
    publisher: str,
    observed_at: str | None,
    confidence: str,
) -> dict[str, Any] | None:
    """Refresh an identical existing item instead of storing it again."""
    await ensure_schema(database_url)

    try:
        async with (
            await psycopg.AsyncConnection.connect(database_url) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute(
                """SELECT id, source_urls, publisher, observed_at, confidence, embedding,
                          validity, created_at, title, project, domain, tags, metadata,
                          source_ref, claim_signature
                     FROM bixo_memory_items
                    WHERE topic_key = %s AND claim_signature = %s AND memory_type = %s
                      AND project = %s AND domain = %s
                      AND validity = 'valid'
                    ORDER BY id DESC LIMIT 1""",
                (topic_key, signature, memory_type, project or "", domain or ""),
            )
            row = await cur.fetchone()
            if row is None:
                return None
            existing_urls = list(row[1] or [])
            merged_urls = list(dict.fromkeys([*existing_urls, *[u for u in source_urls if u]]))
            existing_confidence = str(row[4] or "unreviewed")
            rank = {"unreviewed": 0, "provisional": 1, "verified": 2}
            best_confidence = (
                confidence if rank.get(confidence, 0) > rank.get(existing_confidence, 0)
                else existing_confidence
            )
            await cur.execute(
                """UPDATE bixo_memory_items
                      SET source_urls = %s::jsonb,
                          publisher = CASE WHEN %s <> '' THEN %s ELSE publisher END,
                          observed_at = COALESCE(%s::timestamptz, observed_at),
                          confidence = %s,
                          updated_at = now(),
                          metadata = metadata || %s::jsonb
                    WHERE id = %s""",
                (
                    json.dumps(merged_urls, ensure_ascii=False),
                    publisher, publisher,
                    observed_at,
                    best_confidence,
                    json.dumps({"refreshed_at": _now_iso(), "refresh_count": int((row[12] or {}).get("refresh_count", 0)) + 1}, ensure_ascii=False),
                    row[0],
                ),
            )
            await conn.commit()
            return {
                "id": int(row[0]),
                "memory_type": memory_type,
                "title": row[8] or content[:120],
                "content": content[:1200],
                "confidence": best_confidence,
                "validity": "valid",
                "source_ref": str(row[13] or ""),
                "source_urls": merged_urls,
                "publisher": publisher or str(row[2] or ""),
                "observed_at": str(row[3] or ""),
                "project": row[9] or "",
                "domain": row[10] or "",
                "topic_key": topic_key,
                "tags": row[11] or [],
                "outcome": None,
                "kind": "",
                "score": 0.0,
                "why": "refreshed: نفس الادعاء بمصادر գددة",
            }
    except Exception as exc:  # noqa: BLE001 - the refresh is an optimisation, never a blocker
        # A silent failure here would hide a real defect, so it is logged.
        _LOG.warning("memory refresh failed (%s): %s", type(exc).__name__, exc)
        return None


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


async def write_item(
    database_url: str,
    *,
    memory_type: str,
    content: str,
    topic: str = "",
    title: str = "",
    project: str = "",
    domain: str = "",
    confidence: str = "unreviewed",
    validity: str = "valid",
    source_ref: str = "",
    source_urls: list[str] | None = None,
    publisher: str = "",
    observed_at: str | None = None,
    valid_until: str | None = None,
    supersedes_id: int | None = None,
    task_id: int | None = None,
    session_id: str = "",
    tags: list[str] | None = None,
    owner_decision: str = "",
    metadata: dict[str, Any] | None = None,
    embed: bool = True,
) -> dict[str, Any]:
    """Store one memory item and return its record.

    When the same topic is written again, the previous item is superseded
    (never deleted) and the new row points back to it.
    """
    if memory_type not in MEMORY_TYPES:
        raise ValueError(f"unknown memory type: {memory_type}")
    if confidence not in CONFIDENCE_LEVELS:
        raise ValueError(f"unknown confidence: {confidence}")
    if validity not in VALIDITY_STATES:
        raise ValueError(f"unknown validity: {validity}")
    if not content.strip():
        raise ValueError("memory content cannot be empty")
    await ensure_schema(database_url)
    topic_key = topic_key_for(topic or title or content[:120])
    signature = claim_signature(content)

    # Optimisation with a meaning, not a hack: the same claim seen again is
    # not new knowledge. Refreshing the existing row (merged evidence, newer
    # observation date) keeps the trail intact, avoids a supersede row per
    # cycle, and saves one embedding call per repeat.
    if supersedes_id is None:
        refreshed = await _refresh_same_claim(
            database_url,
            topic_key=topic_key,
            signature=signature,
            memory_type=memory_type,
            project=project or "",
            domain=domain or "",
            content=content,
            source_urls=list(source_urls or []),
            publisher=publisher or "",
            observed_at=observed_at,
            confidence=confidence,
        )
        if refreshed is not None:
            return refreshed

    # Working context is the live buffer: it is not searched semantically, so
    # embedding it only costs time.
    vectors = await _embed([content]) if (embed and memory_type != "working") else [None]
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """
            INSERT INTO bixo_memory_items
                (memory_type, topic_key, project, domain, title, content, claim_signature,
                 confidence, validity, source_ref, source_urls, publisher, observed_at,
                 valid_until, supersedes_id, owner_decision, task_id, session_id, tags,
                 metadata, embedding)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,COALESCE(%s::timestamptz, now()),
                    %s::timestamptz,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s::vector)
            RETURNING id, created_at
            """,
            (
                memory_type,
                topic_key,
                project or "",
                domain or "",
                title or content[:120],
                content.strip(),
                signature,
                confidence,
                validity,
                source_ref or "",
                json.dumps(list(source_urls or []), ensure_ascii=False),
                publisher or "",
                observed_at,
                valid_until,
                supersedes_id,
                owner_decision or "",
                task_id,
                session_id or "",
                json.dumps(list(tags or []), ensure_ascii=False),
                json.dumps(metadata or {}, ensure_ascii=False),
                _vector_literal(vectors[0] if vectors else None),
            ),
        )
        row = await cur.fetchone()
        item_id = int(row[0])
        if supersedes_id:
            await cur.execute(
                "UPDATE bixo_memory_items SET superseded_by_id = %s, validity = 'superseded',"
                " updated_at = now() WHERE id = %s",
                (item_id, supersedes_id),
            )
        else:
            # Same topic, same claim -> this is a new version, the older row is
            # superseded (never deleted).
            # For knowledge (semantic/procedural) a *different* claim is a
            # contradiction and both stay valid so the conflict is surfaced.
            # Episodes and working context are events: the newest snapshot of
            # the same topic replaces the older one.
            if memory_type in {"episodic", "working"}:
                await cur.execute(
                    "SELECT id FROM bixo_memory_items WHERE topic_key = %s AND validity = 'valid'"
                    " AND memory_type = %s AND id <> %s",
                    (topic_key, memory_type, item_id),
                )
                same_claim = [int(row[0]) for row in await cur.fetchall()]
            else:
                await cur.execute(
                    "SELECT id FROM bixo_memory_items WHERE topic_key = %s AND validity = 'valid'"
                    " AND id <> %s AND claim_signature = %s",
                    (topic_key, item_id, signature),
                )
                same_claim = [int(row[0]) for row in await cur.fetchall()]
            for older_id in same_claim:
                await cur.execute(
                    "UPDATE bixo_memory_items SET superseded_by_id = %s, validity = 'superseded',"
                    " updated_at = now() WHERE id = %s",
                    (item_id, older_id),
                )
        await conn.commit()
        superseded_now = supersedes_id
        if superseded_now is None:
            superseded_now = same_claim[0] if same_claim else None
        await _link_after_write(
            database_url,
            item_id=item_id,
            topic_key=topic_key,
            project=project or "",
            domain=domain or "",
            memory_type=memory_type,
            superseded_id=superseded_now,
        )
        return {
            "id": item_id,
            "memory_type": memory_type,
            "topic_key": topic_key,
            "project": project,
            "domain": domain,
            "title": title or content[:120],
            "confidence": confidence,
            "validity": validity,
            "source_ref": source_ref,
            "observed_at": observed_at,
            "created_at": row[1].isoformat() if row[1] else "",
            "supersedes_id": supersedes_id,
        }


async def _link_after_write(
    database_url: str,
    *,
    item_id: int,
    topic_key: str,
    project: str,
    domain: str,
    memory_type: str,
    superseded_id: int | None = None,
) -> None:
    """Relate the new item to its context (never blocks the write)."""
    from .linking import link_context

    try:
        await link_context(
            database_url,
            item_id=item_id,
            topic_key=topic_key,
            project=project,
            domain=domain,
            memory_type=memory_type,
            superseded_id=superseded_id,
        )
    except Exception:  # noqa: BLE001 - linking is an enrichment, never a blocker
        _LOG.warning("memory linking failed for item %s", item_id, exc_info=False)


async def get_item(database_url: str, item_id: int) -> dict[str, Any] | None:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT * FROM bixo_memory_items WHERE id = %s", (item_id,)
        )
        row = await cur.fetchone()
    if row is None:
        return None
    return _row_to_item(row)


async def list_items(
    database_url: str,
    *,
    project: str = "",
    memory_type: str = "",
    domain: str = "",
    validity: str = "",
    task_id: int | None = None,
    topic_key: str = "",
    limit: int = 20,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if project:
        clauses.append("project = %s")
        params.append(project)
    if memory_type:
        clauses.append("memory_type = %s")
        params.append(memory_type)
    if domain:
        clauses.append("domain = %s")
        params.append(domain)
    if validity:
        clauses.append("validity = %s")
        params.append(validity)
    if task_id is not None:
        clauses.append("task_id = %s")
        params.append(task_id)
    if topic_key:
        clauses.append("topic_key = %s")
        params.append(topic_key)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(max(1, min(int(limit), 200)))
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            f"SELECT * FROM bixo_memory_items{where}"
            " ORDER BY observed_at DESC, id DESC LIMIT %s",
            params,
        )
        rows = await cur.fetchall()
    return [_row_to_item(row) for row in rows]


async def update_validity(
    database_url: str, item_id: int, validity: str, *, reason: str = ""
) -> bool:
    """Change the validity state of one item and keep the reason in metadata."""
    if validity not in VALIDITY_STATES:
        raise ValueError(f"unknown validity: {validity}")
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "UPDATE bixo_memory_items SET validity = %s, updated_at = now(),"
            " metadata = metadata || %s::jsonb WHERE id = %s",
            (
                validity,
                json.dumps({"validity_reason": reason, "validity_changed_at": ""}, ensure_ascii=False),
                item_id,
            ),
        )
        updated = cur.rowcount
        await conn.commit()
    return bool(updated)


async def link_items(
    database_url: str, from_id: int, to_id: int, relation: str, *, note: str = ""
) -> bool:
    """Relate two memory items (a lesson learned from an episode, for example)."""
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "INSERT INTO bixo_memory_relations (from_id, to_id, relation, note)"
            " VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (from_id, to_id, relation, note),
        )
        inserted = cur.rowcount
        await conn.commit()
    return bool(inserted)


async def related_items(database_url: str, item_id: int) -> list[dict[str, Any]]:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT i.*, r.relation, r.note FROM bixo_memory_relations r"
            " JOIN bixo_memory_items i ON i.id = CASE WHEN r.from_id = %s THEN r.to_id ELSE r.from_id END"
            " WHERE r.from_id = %s OR r.to_id = %s ORDER BY i.observed_at DESC",
            (item_id, item_id, item_id),
        )
        rows = await cur.fetchall()
    results = []
    for row in rows:
        item = _row_to_item(row)
        item["relation"] = row["relation"]
        item["relation_note"] = row["note"]
        results.append(item)
    return results


def _row_to_item(row: tuple) -> dict[str, Any]:
    """Map a database row to a plain dict (psycopg row or tuple)."""
    if isinstance(row, dict):
        data = dict(row)
    else:
        names = [
            "id", "memory_type", "topic_key", "project", "domain", "title", "content",
            "claim_signature", "confidence", "validity", "source_ref", "source_urls",
            "publisher", "observed_at", "valid_until", "supersedes_id", "superseded_by_id",
            "owner_decision", "task_id", "session_id", "tags", "metadata", "embedding",
            "created_at", "updated_at",
        ]
        data = dict(zip(names, list(row)))
    for key in ("source_urls", "tags", "metadata"):
        value = data.get(key)
        if isinstance(value, str):
            try:
                data[key] = json.loads(value)
            except json.JSONDecodeError:
                data[key] = {}
    data.pop("embedding", None)
    for key in ("observed_at", "valid_until", "created_at", "updated_at"):
        value = data.get(key)
        if hasattr(value, "isoformat"):
            data[key] = value.isoformat()
    return data
