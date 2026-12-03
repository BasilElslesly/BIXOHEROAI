"""Semantic memory backed by PostgreSQL + pgvector and Ollama embeddings.

If the local embedding model is slow or unavailable, reads degrade to a bounded
PostgreSQL keyword search so the conversational request is not blocked.
"""
from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx
import psycopg

from app.config import Settings
from app.content_guard import sanitize_for_memory

# The shared layer lives at the repository root; make it importable regardless
# of the working directory the service was started from.
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from shared.memory_profile import (
    ASSERTIVE_TYPES,
    MemoryRow,
    detect_contradictions,
    mark_superseded,
    plan_resolution,
)

logger = logging.getLogger(__name__)

MEMORY_SOURCE_NAME = "Basil Memories"
EMBEDDING_MODEL = "qwen3-embedding:0.6b"
EMBEDDING_DIMENSIONS = 1024


def _ollama_embed_url(settings: Settings) -> str:
    parts = urlsplit(settings.ollama_base_url)
    return urlunsplit((parts.scheme, parts.netloc, "/api/embed", "", ""))


async def embed_texts(settings: Settings, texts: Sequence[str]) -> list[list[float]]:
    """Embed a small batch in one Ollama request to reduce per-chunk CPU overhead."""
    if not texts:
        return []
    timeout = max(2.0, min(float(settings.memory_embedding_timeout_seconds), 30.0))
    inputs = [str(text)[:4000] for text in texts]
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            _ollama_embed_url(settings),
            json={"model": EMBEDDING_MODEL, "input": inputs},
        )
        response.raise_for_status()
        payload = response.json()
    vectors = payload.get("embeddings") or []
    if len(vectors) != len(inputs):
        raise ValueError(f"Unexpected embedding batch size: {len(vectors)}; expected {len(inputs)}")
    for vector in vectors:
        if len(vector) != EMBEDDING_DIMENSIONS:
            raise ValueError(f"Unexpected embedding size: {len(vector)}; expected {EMBEDDING_DIMENSIONS}")
    return vectors


async def embed_text(settings: Settings, text: str) -> list[float]:
    return (await embed_texts(settings, [text]))[0]


def _vector_literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(f"{float(value):.8f}" for value in vector) + "]"


async def _merge_existing_metadata(
    cur, memory_id: int, metadata: dict, embedding: str | None = None
) -> None:
    """Keep one canonical row, merge provenance, and backfill a missing vector."""
    await cur.execute(
        "SELECT metadata,embedding IS NULL FROM bixo_memories WHERE id=%s FOR UPDATE",
        (memory_id,),
    )
    row = await cur.fetchone()
    current = dict(row[0] or {}) if row else {}
    needs_embedding = bool(row and row[1] and embedding)
    for key, value in metadata.items():
        if key not in current and value is not None:
            current[key] = value
    source_ids = list(current.get("source_ids") or [])
    source_id = metadata.get("source_id")
    if source_id and source_id not in source_ids:
        source_ids.append(str(source_id))
    if source_ids:
        current["source_ids"] = source_ids
    provenance = list(current.get("provenance") or [])
    contributor = {
        key: metadata[key]
        for key in ("assistant", "source_agent", "model_provider", "runtime", "domain")
        if metadata.get(key) is not None
    }
    if contributor and contributor not in provenance:
        provenance.append(contributor)
    if provenance:
        current["provenance"] = provenance
    current["last_seen_at"] = datetime.now(UTC).isoformat()
    if needs_embedding:
        current["embedding_status"] = "vector"
        await cur.execute(
            "UPDATE bixo_memories SET metadata=%s::jsonb,embedding=%s::vector WHERE id=%s AND embedding IS NULL",
            (json.dumps(current, ensure_ascii=False), embedding, memory_id),
        )
    else:
        await cur.execute(
            "UPDATE bixo_memories SET metadata=%s::jsonb WHERE id=%s",
            (json.dumps(current, ensure_ascii=False), memory_id),
        )


async def save_memory(
    settings: Settings,
    user_id: str,
    memory_type: str,
    title: str,
    content: str,
    metadata: dict | None = None,
    *,
    embedding_vector: Sequence[float] | None = None,
) -> int:
    """Idempotently persist one canonical memory row per owner/type/content.

    Repeated contributions enrich provenance on the existing row; they never
    create agent-specific copies of the same information.
    """
    if not settings.database_url:
        raise RuntimeError("BIXOHEROAI_DATABASE_URL is not configured")
    metadata = dict(metadata or {})
    source_id = metadata.get("source_id")
    # BASILLIO's central memory policy normalizes every write, regardless of
    # which worker or model produced it. This records provenance without
    # pretending that an unverified claim has been fact-checked.
    metadata.setdefault("memory_source", MEMORY_SOURCE_NAME if user_id == "basil" else "DIVA Private Memory")
    metadata.setdefault("memory_scope", "basil_memories_shared_owner" if user_id == "basil" else "tenant_private")
    metadata.setdefault("governed_by", "basillio" if user_id == "basil" else "tenant_memory_policy")
    metadata.setdefault("governance_status", "normalized")
    metadata.setdefault("recorded_at", datetime.now(UTC).isoformat())
    metadata.setdefault("source_agent", metadata.get("component") or metadata.get("assistant") or "system")
    metadata.setdefault("confidence", "unreviewed")

    # The memory store is the durable sink: whatever lands here is re-injected
    # into future prompts for as long as it is retained. Secrets are masked
    # before storage, and an injection attempt is recorded as a flag instead of
    # being memorised as if it were an instruction.
    content, security_flags = sanitize_for_memory(content)
    if security_flags:
        metadata["security_flags"] = security_flags
        metadata["confidence"] = "flagged_untrusted"

    if embedding_vector is not None:
        if len(embedding_vector) != EMBEDDING_DIMENSIONS:
            raise ValueError(f"Unexpected precomputed embedding size: {len(embedding_vector)}")
        vector = _vector_literal(embedding_vector)
        metadata["embedding_status"] = "vector"
    elif metadata.get("skip_embedding") is True:
        vector = None
        metadata = {**metadata, "embedding_status": "keyword_only"}
    else:
        try:
            vector = _vector_literal(await embed_text(settings, f"{title}\n{content}"))
        except Exception as exc:  # noqa: BLE001 - persistence must not depend on embeddings
            logger.warning("Memory embedding unavailable; storing text-only memory (%s)", type(exc).__name__)
            vector = None
            metadata = {**metadata, "embedding_status": "keyword_only"}

    metadata["embedding_status"] = "vector" if vector is not None else metadata.get("embedding_status", "keyword_only")
    contributor = {
        key: metadata[key]
        for key in ("assistant", "source_agent", "model_provider", "runtime", "domain")
        if metadata.get(key) is not None
    }
    if contributor:
        metadata.setdefault("provenance", [contributor])
    if source_id:
        metadata.setdefault("source_ids", [str(source_id)])

    async with (
        await psycopg.AsyncConnection.connect(settings.database_url) as conn,
        conn.cursor() as cur,
    ):
        async with conn.transaction():
            await cur.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s), hashtext(%s))",
                (user_id, memory_type + ":content:" + content),
            )
            if source_id:
                await cur.execute(
                    "SELECT pg_advisory_xact_lock(hashtext(%s), hashtext(%s))",
                    (user_id, memory_type + ":source:" + str(source_id)),
                )
                await cur.execute(
                    "SELECT id FROM bixo_memories WHERE user_id=%s AND memory_type=%s "
                    "AND (metadata->>'source_id'=%s OR metadata->'source_ids' ? %s) "
                    "ORDER BY id LIMIT 1 FOR UPDATE",
                    (user_id, memory_type, str(source_id), str(source_id)),
                )
                existing = await cur.fetchone()
                if existing:
                    await _merge_existing_metadata(cur, int(existing[0]), metadata, vector)
                    return int(existing[0])
            await cur.execute(
                "SELECT id FROM bixo_memories WHERE user_id=%s AND memory_type=%s "
                "AND md5(content)=md5(%s) AND content=%s ORDER BY id LIMIT 1 FOR UPDATE",
                (user_id, memory_type, content, content),
            )
            existing = await cur.fetchone()
            if existing:
                await _merge_existing_metadata(cur, int(existing[0]), metadata, vector)
                return int(existing[0])
            await cur.execute(
                "INSERT INTO bixo_memories(user_id,memory_type,title,content,embedding,metadata) "
                "VALUES(%s,%s,%s,%s,%s::vector,%s::jsonb) RETURNING id",
                (user_id, memory_type, title[:255], content, vector, json.dumps(metadata, ensure_ascii=False)),
            )
            row = await cur.fetchone()
            memory_id = int(row[0])
    await _resolve_contradictions_after_save(
        settings, user_id, memory_type, title, content, metadata, memory_id
    )
    return memory_id


async def _patch_memory_metadata(settings: Settings, memory_id: int, patch: dict) -> None:
    """يحدّث `metadata` لذاكرة واحدة (بدون استبدال بقية الحقول)."""
    if not settings.database_url or not patch:
        return
    async with (
        await psycopg.AsyncConnection.connect(settings.database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "UPDATE bixo_memories SET metadata = metadata || %s::jsonb WHERE id = %s",
            (json.dumps(patch, ensure_ascii=False), memory_id),
        )
        await conn.commit()


async def _resolve_contradictions_after_save(
    settings: Settings,
    user_id: str,
    memory_type: str,
    title: str,
    content: str,
    metadata: dict,
    memory_id: int,
) -> list[dict]:
    """يحل تعارض الذاكرة الجديدة مع ذاكرة المالك لنفس الموضوع.

    القواعد (من `shared/memory_profile`):
    - لا محو: الذاكرة الأضعف تُعلَّم `superseded` مع `superseded_by`.
    - تأكيد المالك صراحةً يعلو على الترجيح الآلي: لا يُسقط، بل يُعرض قرار.
    - الذاكرة الحكية (conversation/project) لا تُفحص: هي سجل زمني متراكم بلا نهاية.
      السجل المتعارض يُعلَّم (superseded) ولا يُحذف.
    """
    if memory_type not in ASSERTIVE_TYPES or not settings.database_url:
        return []
    if str(metadata.get("component") or "") == "sira":
        return []  # SIRA له مسار ادّعاء وتحقق خاص به
    try:
        async with (
            await psycopg.AsyncConnection.connect(settings.database_url) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute(
                "SELECT id, user_id, memory_type, title, content, metadata, created_at "
                "FROM bixo_memories WHERE user_id=%s AND memory_type=%s ORDER BY id LIMIT 500",
                (user_id, memory_type),
            )
            records = await cur.fetchall()
    except Exception as exc:  # noqa: BLE001 - تعارض الذاكرة لا يجوز أن يُسقط الحفظ
        logger.warning("Contradiction scan failed (%s); memory saved anyway", type(exc).__name__)
        return []

    new_row = MemoryRow(
        id=memory_id,
        user_id=user_id,
        memory_type=memory_type,
        title=title,
        content=content,
        metadata=dict(metadata),
        created_at=datetime.now(UTC),
    )
    rows = [
        MemoryRow(
            id=int(r[0]),
            user_id=str(r[1]),
            memory_type=str(r[2]),
            title=str(r[3] or ""),
            content=str(r[4] or ""),
            metadata=dict(r[5] or {}),
            created_at=r[6],
        )
        for r in records
    ]
    conflicts = detect_contradictions(rows + [new_row])
    outcomes: list[dict] = []
    for step in plan_resolution(conflicts, focus_id=new_row.id):
        if step["action"] == "defer":
            # تأكيد المالك يعلو على الترجيح الآلي: لا إسقاط، بل عرض قرار.
            await _patch_memory_metadata(
                settings,
                new_row.id,
                {
                    "conflicts_with": [
                        other
                        for other in (step["winner_id"], step["loser_id"])
                        if other != new_row.id
                    ],
                    "conflict_resolution": "owner_decision_required",
                    "conflict_subject": step["subject"],
                },
            )
            outcomes.append(
                {
                    "subject": step["subject"],
                    "kept": step["winner_id"],
                    "pending": step["pending_id"],
                }
            )
            continue
        await mark_superseded(settings.database_url, step["loser_id"], step["winner_id"])
        await _patch_memory_metadata(
            settings,
            step["winner_id"],
            {"superseded_memories": [step["loser_id"]]},
        )
        outcomes.append(
            {
                "subject": step["subject"],
                "kept": step["winner_id"],
                "superseded": step["loser_id"],
            }
        )
    return outcomes


async def _keyword_search(
    settings: Settings,
    user_id: str,
    query: str,
    limit: int,
    memory_types: Sequence[str] | None,
) -> list[dict]:
    terms = re.findall(r"[A-Za-z0-9_\u0600-\u06FF]{3,}", query, flags=re.UNICODE)[:8]
    if not terms:
        return []
    text_conditions = " OR ".join("(title ILIKE %s OR content ILIKE %s)" for _ in terms)
    text_params: list[str] = []
    score_params: list[str] = []
    score_parts = [
        "CASE WHEN memory_type IN ('fact','preference','writing_style','project','task','rule') THEN 2 ELSE 0 END",
        "CASE WHEN title ILIKE %s THEN 4 ELSE 0 END",
        "CASE WHEN content ILIKE %s THEN 6 ELSE 0 END",
    ]
    exact_pattern = f"%{query.strip()}%"
    score_params.extend((exact_pattern, exact_pattern))
    for term in terms:
        pattern = f"%{term}%"
        text_params.extend((pattern, pattern))
        score_params.extend((pattern, pattern))
        score_parts.append(
            "(CASE WHEN title ILIKE %s THEN 3 ELSE 0 END + "
            "CASE WHEN content ILIKE %s THEN 1 ELSE 0 END)"
        )

    owner_condition = "user_id=%s AND (COALESCE(metadata->>'component','') <> 'sira' OR metadata->>'owner_decision' = 'confirmed' OR metadata->>'verification_status' = 'system_verified')"
    owner_params: list = [user_id]
    if memory_types:
        owner_condition += " AND memory_type = ANY(%s)"
        owner_params.append(list(memory_types))

    score_expression = "(" + " + ".join(score_parts) + ")"
    sql = (
        "SELECT id,memory_type,title,content,metadata,0.20::float AS similarity, "
        + score_expression + " AS relevance "  # nosec B608 -- SQL fragments are fixed templates; all user values are bound
        # nosec VIRA-SQL-STRING-FORMAT
        "FROM bixo_memories WHERE " + owner_condition + " AND (" + text_conditions + ") "
        "ORDER BY relevance DESC, id DESC LIMIT %s"
    )
    async with (
        await psycopg.AsyncConnection.connect(settings.database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            sql,
            (*score_params, *owner_params, *text_params, max(1, min(limit, 20))),
        )
        rows = await cur.fetchall()
    return [
        {
            "id": row[0],
            "memory_type": row[1],
            "title": row[2],
            "content": row[3],
            "metadata": row[4],
            "similarity": float(row[5]),
            "retrieval": "keyword_fallback",
        }
        for row in rows
    ]


async def search_memories(
    settings: Settings,
    user_id: str,
    query: str,
    limit: int = 8,
    memory_types: Sequence[str] | None = None,
) -> list[dict]:
    if not settings.database_url or not query.strip():
        return []
    try:
        vector = _vector_literal(await embed_text(settings, query))
    except Exception:  # noqa: BLE001 - embedding failure degrades to keyword search
        return await _keyword_search(settings, user_id, query, limit, memory_types)

    where_clause = "user_id=%s AND embedding IS NOT NULL AND (COALESCE(metadata->>'component','') <> 'sira' OR metadata->>'owner_decision' = 'confirmed' OR metadata->>'verification_status' = 'system_verified')"
    params: list = [vector, user_id]
    if memory_types:
        where_clause += " AND memory_type = ANY(%s)"
        params.append(list(memory_types))
    params.extend((vector, max(1, min(limit, 20))))
    async with (
        await psycopg.AsyncConnection.connect(settings.database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute("SET LOCAL hnsw.ef_search = 80")
        await cur.execute(
            "SELECT id,memory_type,title,content,metadata,1-(embedding <=> %s::vector) AS similarity "
            "FROM bixo_memories WHERE " + where_clause + " "  # nosec B608 -- where_clause contains fixed predicates; values are bound
            "ORDER BY embedding <=> %s::vector LIMIT %s",
            tuple(params),
        )
        rows = await cur.fetchall()
    results = [
        {
            "id": row[0],
            "memory_type": row[1],
            "title": row[2],
            "content": row[3],
            "metadata": row[4],
            "similarity": float(row[5]),
            "retrieval": "vector",
        }
        for row in rows
        if row[5] is not None and float(row[5]) >= 0.18
    ]
    # Hybrid retrieval also includes deliberately keyword-only indexed files.
    keyword_rows = await _keyword_search(settings, user_id, query, limit, memory_types)
    by_id = {item["id"]: item for item in results}
    for item in keyword_rows:
        by_id.setdefault(item["id"], item)
    return sorted(
        by_id.values(),
        key=lambda item: (float(item.get("similarity", 0)), item["id"]),
        reverse=True,
    )[: max(1, min(limit, 20))]


async def recent_memories(
    settings: Settings,
    user_id: str,
    memory_types: Sequence[str],
    limit: int = 5,
) -> list[dict]:
    """Load recent shared activity so continuity does not depend on semantic similarity alone."""
    if not settings.database_url or not memory_types:
        return []
    async with (
        await psycopg.AsyncConnection.connect(settings.database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT id,memory_type,title,content,metadata,0.0::float AS similarity "
            "FROM bixo_memories WHERE user_id=%s AND memory_type = ANY(%s) "
            "AND (COALESCE(metadata->>'component','') <> 'sira' OR metadata->>'owner_decision' = 'confirmed' OR metadata->>'verification_status' = 'system_verified') "
            "ORDER BY created_at DESC,id DESC LIMIT %s",
            (user_id, list(memory_types), max(1, min(limit, 20))),
        )
        rows = await cur.fetchall()
    return [
        {
            "id": row[0], "memory_type": row[1], "title": row[2],
            "content": row[3], "metadata": row[4], "similarity": float(row[5]),
            "retrieval": "recent",
        }
        for row in rows
    ]


async def backfill_missing_embeddings(
    settings: Settings, limit: int = 100, include_conversations: bool = False
) -> dict:
    """Backfill vectors in small batches; raw conversations are optional because
    recent turns are always loaded separately and all old turns remain keyword-searchable.
    """
    if not settings.database_url:
        return {"status": "skipped", "reason": "database_unconfigured", "updated": 0, "failed": 0}
    condition = "user_id='basil' AND embedding IS NULL"
    if not include_conversations:
        condition += " AND memory_type <> 'conversation'"
    async with await psycopg.AsyncConnection.connect(settings.database_url) as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                f"SELECT id,title,content FROM bixo_memories WHERE {condition} "  # nosec B608 -- condition is composed only from fixed SQL fragments
                # nosec VIRA-SQL-STRING-FORMAT
                "ORDER BY CASE WHEN memory_type='personal_data' THEN 0 "
                "WHEN memory_type='learning' THEN 1 WHEN memory_type='knowledge' THEN 2 ELSE 3 END, id "
                "LIMIT %s", (max(1, min(limit, 250)),)
            )
            rows = await cur.fetchall()
        await conn.commit()
        updated = failed = 0
        for offset in range(0, len(rows), 4):
            batch = rows[offset:offset + 4]
            inputs = [f"{title}\n{content}" for _, title, content in batch]
            try:
                vectors = await embed_texts(settings, inputs)
            except Exception as exc:  # noqa: BLE001 - fallback to isolated embeddings
                logger.warning("Batched embedding failed (%s); retrying rows individually", type(exc).__name__)
                vectors = []
                for text in inputs:
                    try:
                        vectors.append(await embed_text(settings, text))
                    except Exception as item_exc:  # noqa: BLE001
                        logger.warning("Embedding backfill failed (%s)", type(item_exc).__name__)
                        vectors.append(None)
            async with conn.cursor() as cur:
                for (memory_id, _title, _content), vector in zip(batch, vectors):
                    if vector is None:
                        failed += 1
                        continue
                    await cur.execute(
                        "UPDATE bixo_memories SET embedding=%s::vector,metadata=jsonb_set(COALESCE(metadata,'{}'::jsonb),'{embedding_status}','\"vector\"'::jsonb,true) "
                        "WHERE id=%s AND user_id='basil' AND embedding IS NULL",
                        (_vector_literal(vector), memory_id),
                    )
                    updated += cur.rowcount
                await conn.commit()
        async with conn.cursor() as cur:
            await cur.execute(f"SELECT count(*) FROM bixo_memories WHERE {condition}")  # nosec B608 -- condition is fixed SQL only  # nosec VIRA-SQL-STRING-FORMAT
            remaining = int((await cur.fetchone())[0])
            await cur.execute("SELECT count(*) FROM bixo_memories WHERE user_id='basil' AND memory_type='conversation' AND embedding IS NULL")
            conversation_remaining = int((await cur.fetchone())[0])
    return {
        "status": "completed" if failed == 0 else "completed_with_errors",
        "updated": updated, "failed": failed, "remaining": remaining,
        "conversation_vectors_pending": conversation_remaining,
    }
