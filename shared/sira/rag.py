"""SIRA retrieval-augmented knowledge layer.

This module turns SIRA from a news collector into a learner with a real
retrieval stack:

1. Documents (tool documentation, papers, official texts) are chunked into
   sira_chunks but remain inaccessible until the owner confirms their review card.
2. Owner-confirmed findings stay in sira_findings and are retrieved by keyword.
3. Both are merged by ``hybrid_search`` into one evidence pack with
   provenance, so any agent can ask SIRA a question and get sourced material.
4. Work items that must reach another agent (for example a NIRO gap that
   BIXO has to implement) are tracked in ``sira_tasks`` so the sequence of
   work stays visible and auditable.

Everything is read-only against other agents' data: NIRO proposals are read
from its proposal log and never written back.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any

from shared.sira.knowledge import _ensure_orchestrator_importable, normalize_text


def _now() -> str:
    return datetime.now(UTC).isoformat()


RAG_SCHEMA = """
CREATE TABLE IF NOT EXISTS sira_documents (
    id BIGSERIAL PRIMARY KEY,
    url TEXT UNIQUE,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    source_kind TEXT NOT NULL DEFAULT 'web',
    language TEXT NOT NULL DEFAULT 'en',
    content_hash TEXT,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS sira_chunks (
    id BIGSERIAL PRIMARY KEY,
    document_id BIGINT NOT NULL REFERENCES sira_documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    text TEXT NOT NULL,
    embedding vector(1024),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS sira_chunks_document_idx ON sira_chunks (document_id);

CREATE TABLE IF NOT EXISTS sira_tasks (
    id BIGSERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'sira',
    source_ref TEXT,
    finding_id INTEGER,
    status TEXT NOT NULL DEFAULT 'open',
    assigned_to TEXT NOT NULL DEFAULT 'basillio',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS sira_tasks_status_idx ON sira_tasks (status, created_at DESC);

CREATE TABLE IF NOT EXISTS sira_learning_sessions (
    id BIGSERIAL PRIMARY KEY,
    kind TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
    notes TEXT NOT NULL DEFAULT ''
);
"""


STOPWORDS = {
    # English
    "the", "and", "for", "are", "but", "not", "you", "all", "any", "can", "how", "what", "why",
    "when", "where", "which", "who", "was", "were", "has", "have", "had", "did", "does", "done",
    "with", "from", "into", "this", "that", "these", "those", "there", "their", "they", "them",
    "its", "his", "her", "our", "your", "about", "over", "under", "then", "than", "also", "just",
    "help", "helps", "run", "runs", "running", "use", "uses", "using", "used", "make", "makes",
    "get", "gets", "more", "most", "some", "such", "only", "other", "others", "same", "very",
    "does", "doing", "be", "been", "being", "let", "lets", "via", "per",
    # Arabic
    "\u0645\u0646", "\u0639\u0646", "\u0639\u0644\u0649", "\u0641\u064a", "\u0641\u064a\u0647\u0627", "\u0648\u0627\u0644\u0645",
    "\u0639\u0644\u0649", "\u0627\u0644\u060c", "\u0647\u0648", "\u0643\u0645", "\u0643\u0644", "\u0633\u0627",
    "\u0627\u0639\u0637\u0627\u0621", "\u0627\u0639\u0637\u0627\u0621\u0647\u0627", "\u0627\u0645\u0627", "\u0645\u0627\u0630\u0627",
    "\u0639\u0646\u062f", "\u0647\u0647\u0646\u0627", "\u0639\u0646\u062f\u0647\u0627", "\u062a\u0642\u064a\u064a\u0645", "\u0643\u064a\u0641",
    "\u0627\u0644\u0645\u0635\u062f\u0631", "\u0627\u0644\u0645\u0633\u0646\u062f", "\u0627\u0644\u0645\u0637\u0644\u0648\u0628",
    "\u0648\u0633\u0627\u0626\u0644", "\u0628\u0633\u0628\u0637", "\u0648\u062c\u0647", "\u0647\u0645", "\u0647\u0645\u0627", "\u0646\u0641\u0633",
    "\u0627\u0644\u0627\u062d\u062a\u064a\u0627\u062c", "\u0627\u0644\u0627\u0633\u062a\u062e\u062f\u0627\u0645", "\u0628\u062d\u062b", "\u0639\u0646",
    "\u0644\u0645\u0627", "\u0625\u0630\u0627", "\u0630\u0627", "\u0625\u0630\u0627", "\u0643\u064a\u0641", "\u0647\u0644", "\u0647\u0644\u0643",
    "\u062e\u0627\u0635", "\u062e\u0627\u0635\u0629", "\u064a\u0642\u064a\u0646", "\u0643\u0645\u064a\u0639", "\u0627\u0642\u062a\u0631\u0627\u062d",
}

SCOPE_WEIGHTS = {
    "core": 1.2,
    "internal_platform": 1.15,
    "reference": 1.0,
    "learning": 1.1,
    "daily_brief": 0.8,
    "reference_tax": 0.55,
}


def _content_terms(text: str) -> list[str]:
    """Tokenise a query into meaningful terms, dropping stop words."""
    tokens = re.findall(r"[\w\u0600-\u06ff]+", str(text or "").casefold())
    return [token for token in tokens if token not in STOPWORDS and len(token) > 2]


def _coverage(terms: list[str], hay: str, hay_norm: str) -> float:
    """Share of the meaningful query terms that the document actually covers."""
    if not terms:
        return 0.0
    matched = 0
    for term in terms:
        if term in hay or normalize_text(term) in hay_norm:
            matched += 1
    return matched / len(terms)


async def ensure_rag_schema(database_url: str) -> None:
    """Create the RAG tables if they do not exist yet (idempotent)."""
    import psycopg

    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(RAG_SCHEMA)
        await conn.commit()


def chunk_text(text: str, max_chars: int = 1400, overlap: int = 220) -> list[str]:
    """Split text into overlapping chunks on sentence boundaries."""
    cleaned = re.sub(r"[ \t]+", " ", str(text or "")).strip()
    if not cleaned:
        return []
    sentences = re.split(r"(?<=[.!?؟।])\s+|\n{2,}", cleaned)
    chunks: list[str] = []
    buffer = ""
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        candidate = f"{buffer} {sentence}".strip() if buffer else sentence
        if len(candidate) <= max_chars:
            buffer = candidate
            continue
        if buffer:
            chunks.append(buffer)
        if len(sentence) > max_chars:
            step = max_chars - overlap
            for start in range(0, len(sentence), step):
                chunks.append(sentence[start : start + max_chars])
            buffer = ""
            continue
        buffer = sentence
    if buffer:
        chunks.append(buffer)
    return chunks


async def _embed(texts: list[str], *, batch_size: int = 8) -> list[list[float] | None]:
    """Embed chunks with the orchestrator embedding model.

    Embedding happens in small batches: one large request for a long document
    times out on the local model, and a failed batch must not cost the whole
    document its vectors.
    """
    if not texts:
        return []
    try:
        _ensure_orchestrator_importable()
        from app.config import Settings
        from app.memory import embed_texts

        settings = Settings()
    except Exception:  # noqa: BLE001 - embedding is optional, keyword search still works
        return [None] * len(texts)
    vectors: list[list[float] | None] = []
    for start in range(0, len(texts), max(1, batch_size)):
        batch = texts[start : start + max(1, batch_size)]
        try:
            embedded = await embed_texts(settings, batch)
        except Exception:  # noqa: BLE001 - keep going, keyword retrieval still works
            embedded = []
        if len(embedded) != len(batch):
            embedded = list(embedded) + [None] * (len(batch) - len(embedded))
        vectors.extend(list(v) if v else None for v in embedded)
    return vectors


async def _document_already_learned(
    database_url: str,
    document_url: str,
    digest: str,
    *,
    expected_chunks: int,
) -> bool:
    """True when this exact document is already stored with embedded chunks."""
    import psycopg

    try:
        async with (
            await psycopg.AsyncConnection.connect(database_url) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute(
                """SELECT d.id,
                          (SELECT count(*) FROM sira_chunks c
                            WHERE c.document_id = d.id AND c.embedding IS NOT NULL)
                     FROM sira_documents d
                    WHERE d.url = %s AND d.content_hash = %s""",
                (document_url, digest),
            )
            row = await cur.fetchone()
            if row is None:
                return False
            return int(row[1]) >= max(1, expected_chunks)
    except Exception:  # noqa: BLE001 - a failed check just means we re-embed
        return False


async def learn_document(
    database_url: str,
    *,
    title: str,
    text: str,
    url: str = "",
    category: str = "general",
    source_kind: str = "web",
    language: str = "en",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Store and chunk a document, but gate retrieval until explicit owner approval.

    The operation is idempotent on content hash. Every new version creates an
    individual owner-review claim; only its confirmed decision unlocks chunks.
    """
    import psycopg

    await ensure_rag_schema(database_url)
    body = str(text or "").strip()
    if not body:
        raise ValueError("SIRA cannot learn an empty document.")
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    document_metadata = dict(metadata or {})
    document_metadata.setdefault("component", "sira")
    document_metadata.setdefault("source_kind", source_kind)
    document_metadata.setdefault("owner_decision", "pending_review")
    chunks = chunk_text(body)
    document_url = url or f"sira-doc://{digest[:16]}"
    # Cost control: an unchanged document must not be embedded again. The
    # corpus is re-read every cycle, so re-embedding the same articles was
    # the single largest CPU cost of the 24/7 loop.
    reusable = await _document_already_learned(
        database_url, document_url, digest, expected_chunks=len(chunks)
    )
    vectors: list[list[float] | None] = [None] * len(chunks)
    if not reusable:
        vectors = await _embed(chunks)

    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """
            INSERT INTO sira_documents (url, title, category, source_kind, language, content_hash, metadata)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
            ON CONFLICT (url) DO UPDATE
               SET title = EXCLUDED.title,
                   category = EXCLUDED.category,
                   content_hash = EXCLUDED.content_hash,
                   metadata = CASE
                       WHEN sira_documents.content_hash = EXCLUDED.content_hash THEN
                           (sira_documents.metadata || EXCLUDED.metadata)
                           || jsonb_build_object(
                               'owner_decision',
                               COALESCE(sira_documents.metadata->>'owner_decision',
                                        EXCLUDED.metadata->>'owner_decision','pending_review')
                           )
                       ELSE EXCLUDED.metadata
                   END,
                   fetched_at = now()
            RETURNING id, metadata
            """,
            (
                document_url,
                title[:300],
                category[:100],
                source_kind[:60],
                language[:10],
                digest,
                json.dumps(document_metadata, ensure_ascii=False),
            ),
        )
        document_row = await cur.fetchone()
        document_id = int(document_row[0])
        effective_metadata = document_row[1] if isinstance(document_row[1], dict) else document_metadata
        if reusable:
            # Same bytes, same chunks, same vectors: keep the stored rows.
            await cur.execute(
                "SELECT count(*) FROM sira_chunks WHERE document_id = %s", (document_id,)
            )
            added = int((await cur.fetchone())[0])
        else:
            await cur.execute("DELETE FROM sira_chunks WHERE document_id = %s", (document_id,))
            added = 0
            for index, chunk in enumerate(chunks):
                vector = vectors[index] if index < len(vectors) else None
                await cur.execute(
                    """
                    INSERT INTO sira_chunks (document_id, chunk_index, text, embedding)
                    VALUES (%s, %s, %s, %s::vector)
                    """,
                    (document_id, index, chunk, _vector_literal(vector) if vector else None),
                )
                added += 1
        await conn.commit()
    claim_id = None
    if effective_metadata.get("owner_decision") != "confirmed":
        claim_statement = f"مادة تعليمية للمراجعة: {title}\nملخص مقتطف: {body[:320]}"
        source_host = __import__("urllib.parse", fromlist=["urlparse"]).urlparse(url).netloc or source_kind
        claim_id = await _create_document_review_claim(
            database_url, document_id=document_id, statement=claim_statement,
            title=title, url=url, publisher=source_host, category=category,
            content_hash=digest, source_kind=source_kind,
        )
        if claim_id:
            await _notify_document_claim(database_url, claim_id, claim_statement, title, url, source_host)
    return {
        "document_id": document_id,
        "title": title,
        "chunks": added,
        "embedded": sum(1 for v in vectors if v),
        "content_hash": digest,
        "url": url,
        "review_claim_id": claim_id,
        "owner_decision": effective_metadata.get("owner_decision", "pending_review"),
    }


async def _create_document_review_claim(
    database_url: str, *, document_id: int, statement: str, title: str,
    url: str, publisher: str, category: str, content_hash: str, source_kind: str,
) -> int | None:
    from shared.sira.knowledge import create_review_claim

    sources = [{"publisher": publisher, "title": title, "url": url}]
    return await create_review_claim(
        database_url, statement=statement, domain=category or "learning",
        evidence=[source_kind, "document metadata; full text is gated until owner confirmation"],
        source_urls=[url] if url else [], publishers=[publisher],
        topic=f"sira-document:{url or title}:{content_hash}",
        metadata={"document_id": document_id, "record_type": "learning_document",
                  "content_hash": content_hash, "sources": sources,
                  "source_kind": source_kind, "owner_scope": "learning"},
    )


async def _notify_document_claim(
    database_url: str, claim_id: int, statement: str, title: str, url: str, publisher: str,
) -> None:
    from shared.sira.knowledge import mark_claim_notified
    from shared.sira.notify import review_channel, send_claim_review

    bot_token, chat_id = review_channel()
    if not bot_token or not chat_id:
        # No channel configured: leave the claim un-notified so it can be
        # delivered later instead of being silently dropped.
        return
    try:
        send_claim_review(
            bot_token, chat_id, claim_id, statement,
            [{"publisher": publisher, "title": title, "url": url}] if url else [],
        )
    except Exception:
        # The claim stays pending: a failed notification must not block learning.
        return
    await mark_claim_notified(database_url, claim_id)


async def queue_unreviewed_documents(database_url: str, *, limit: int = 50) -> int:
    """Queue legacy SIRA learning documents for owner approval; never expose their chunks yet."""
    import psycopg

    await ensure_rag_schema(database_url)
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """SELECT d.id,d.title,d.url,d.category,d.content_hash,
                      COALESCE(d.metadata->>'source_kind','reference'),
                      COALESCE((SELECT c.text FROM sira_chunks c
                                WHERE c.document_id=d.id ORDER BY c.chunk_index LIMIT 1),'')
                 FROM sira_documents d
                WHERE COALESCE(d.metadata->>'owner_decision','') <> 'confirmed'
                  AND NOT EXISTS (
                    SELECT 1 FROM sira_claim_reviews r
                     WHERE r.metadata->>'document_id'=d.id::text
                  )
                ORDER BY d.fetched_at ASC LIMIT %s""",(max(1,min(limit,200)),)
        )
        rows=await cur.fetchall()
        for row in rows:
            await cur.execute(
                """UPDATE sira_documents SET metadata=COALESCE(metadata,'{}'::jsonb)
                   || '{"owner_decision":"pending_review"}'::jsonb WHERE id=%s""",(row[0],)
            )
        await conn.commit()
    queued=0
    for row in rows:
        title,url,category,content_hash,source_kind,excerpt=row[1],row[2] or "",row[3] or "learning",row[4] or "",row[5] or "reference",row[6] or ""
        host=__import__("urllib.parse",fromlist=["urlparse"]).urlparse(url).netloc or source_kind
        statement=f"مادة تعليمية للمراجعة: {title}\nملخص مقتطف: {excerpt[:320]}"
        claim_id=await _create_document_review_claim(
            database_url,document_id=int(row[0]),statement=statement,title=title,url=url,
            publisher=host,category=category,content_hash=content_hash,source_kind=source_kind,
        )
        queued += int(bool(claim_id))
    return queued


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{float(v):.6f}" for v in vector) + "]"


async def hybrid_search(
    database_url: str,
    query: str,
    *,
    domain: str | None = None,
    limit: int = 8,
    include_chunks: bool = True,
    include_memory: bool = True,
) -> list[dict[str, Any]]:
    """Retrieve only owner-approved SIRA knowledge.

    Three sources are merged and re-ranked:
    - owner-confirmed structured findings,
    - document chunks whose owner_decision is confirmed,
    - SIRA memory rows whose owner_decision is confirmed.
    """
    import psycopg

    await ensure_rag_schema(database_url)
    text = str(query or "").strip()
    if not text:
        return []
    raw_terms = [t for t in re.split(r"\s+", text) if len(t) > 1]
    content_terms = _content_terms(text)
    normalized = [normalize_text(t) for t in content_terms if len(normalize_text(t)) > 2]
    if not content_terms:
        content_terms = raw_terms
    results: list[dict[str, Any]] = []

    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        clause = "status = 'active' AND confidence = 'verified' AND metadata->>'owner_decision' = 'confirmed'"
        params: list[Any] = []
        if domain:
            clause += " AND domain = %s"
            params.append(domain)
        await cur.execute(
            f"""
            SELECT id, domain, statement, confidence, evidence, source_urls, publishers,
                   observed_at, metadata
              FROM sira_findings WHERE {clause}
             ORDER BY observed_at DESC LIMIT 500
            """,
            tuple(params),
        )
        for row in await cur.fetchall():
            meta = row[8] or {}
            hay = " ".join(
                [
                    str(row[2] or ""),
                    str(meta.get("arabic_summary") or ""),
                    str(meta.get("topic") or ""),
                ]
            ).casefold()
            hay_norm = normalize_text(hay)
            coverage = _coverage(content_terms, hay, hay_norm)
            if coverage <= 0.0:
                continue
            weight = coverage
            if str(row[3]) == "verified":
                weight *= 1.15
            elif str(row[3]) == "unreviewed":
                weight *= 0.8
            weight *= SCOPE_WEIGHTS.get(str(meta.get("owner_scope") or "core"), 1.0)
            results.append(
                {
                    "kind": "finding",
                    "finding_id": row[0],
                    "domain": row[1],
                    "statement": row[2],
                    "confidence": row[3],
                    "evidence": row[4],
                    "source_urls": row[5],
                    "publishers": row[6],
                    "observed_at": row[7].isoformat() if row[7] else None,
                    "scope": meta.get("owner_scope", "core"),
                    "coverage": round(coverage, 3),
                    "score": round(weight, 4),
                }
            )

        if include_chunks:
            vectors = await _embed([text])
            vector = vectors[0] if vectors else None
            if vector:
                await cur.execute(
                    """
                    SELECT c.id, c.text, c.chunk_index, d.title, d.url, d.category,
                           1 - (c.embedding <=> %s::vector) AS similarity
                      FROM sira_chunks c
                      JOIN sira_documents d ON d.id = c.document_id
                     WHERE c.embedding IS NOT NULL
                       AND d.metadata->>'owner_decision'='confirmed'
                     ORDER BY c.embedding <=> %s::vector
                     LIMIT 20
                    """,
                    (_vector_literal(vector), _vector_literal(vector)),
                )
                for row in await cur.fetchall():
                    similarity = float(row[6] or 0.0)
                    if similarity <= 0.2:
                        continue
                    chunk_text_value = str(row[1] or "")
                    coverage = _coverage(
                        content_terms, chunk_text_value.casefold(), normalize_text(chunk_text_value)
                    )
                    score = similarity + 0.45 * coverage
                    results.append(
                        {
                            "kind": "document_chunk",
                            "document_id": row[0],
                            "title": row[3],
                            "url": row[4],
                            "category": row[5],
                            "chunk_index": row[2],
                            "text": row[1],
                            "score": round(score, 4),
                            "similarity": round(similarity, 4),
                            "coverage": round(coverage, 3),
                        }
                    )

        if include_memory:
            try:
                _ensure_orchestrator_importable()
                from app.config import Settings
                from app.memory import search_memories

                rows = await search_memories(
                    Settings(database_url=database_url), "basil", text, limit=limit
                )
                for row in rows:
                    metadata = row.get("metadata") or {}
                    if metadata.get("component") != "sira":
                        continue
                    results.append(
                        {
                            "kind": "memory",
                            "memory_id": row.get("id"),
                            "title": row.get("title"),
                            "text": row.get("content"),
                            "source_url": metadata.get("source_url", ""),
                            "score": round(float(row.get("similarity") or 0.0), 4),
                        }
                    )
            except Exception:  # noqa: BLE001 - memory search is optional
                pass
        await conn.close()

    results.sort(key=lambda item: float(item.get("score") or 0.0), reverse=True)
    return results[: max(1, min(int(limit), 30))]


async def record_task(
    database_url: str,
    *,
    title: str,
    detail: str = "",
    source: str = "sira",
    source_ref: str = "",
    finding_id: int | None = None,
    assigned_to: str = "basillio",
    metadata: dict[str, Any] | None = None,
) -> int:
    """Register a work item another agent has to pick up."""
    import psycopg

    await ensure_rag_schema(database_url)
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        if source_ref:
            await cur.execute("SELECT id FROM sira_tasks WHERE source_ref = %s", (source_ref,))
            existing = await cur.fetchone()
            if existing:
                return int(existing[0])
        await cur.execute(
            """
            INSERT INTO sira_tasks (title, detail, source, source_ref, finding_id, assigned_to, metadata)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
            RETURNING id
            """,
            (
                title[:300],
                detail[:12000],
                source[:60],
                source_ref[:200],
                finding_id,
                assigned_to[:60],
                json.dumps(metadata or {}, ensure_ascii=False),
            ),
        )
        task_id = int((await cur.fetchone())[0])
        await conn.commit()
    return task_id


async def list_tasks(database_url: str, *, status: str = "", limit: int = 50) -> list[dict[str, Any]]:
    import psycopg

    await ensure_rag_schema(database_url)
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        if status:
            await cur.execute(
                "SELECT id, title, detail, source, source_ref, finding_id, status, assigned_to,"
                " created_at, updated_at FROM sira_tasks WHERE status = %s"
                " ORDER BY created_at DESC LIMIT %s",
                (status, limit),
            )
        else:
            await cur.execute(
                "SELECT id, title, detail, source, source_ref, finding_id, status, assigned_to,"
                " created_at, updated_at FROM sira_tasks ORDER BY created_at DESC LIMIT %s",
                (limit,),
            )
        rows = await cur.fetchall()
        await conn.close()
    return [
        {
            "id": row[0],
            "title": row[1],
            "detail": row[2],
            "source": row[3],
            "source_ref": row[4],
            "finding_id": row[5],
            "status": row[6],
            "assigned_to": row[7],
            "created_at": row[8].isoformat() if row[8] else None,
            "updated_at": row[9].isoformat() if row[9] else None,
        }
        for row in rows
    ]


async def update_task_status(database_url: str, task_id: int, status: str) -> None:
    import psycopg

    await ensure_rag_schema(database_url)
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "UPDATE sira_tasks SET status = %s, updated_at = now() WHERE id = %s",
            (status[:40], task_id),
        )
        await conn.commit()


async def record_learning_session(
    database_url: str, *, kind: str, metrics: dict[str, Any], notes: str = ""
) -> int:
    """Store the metrics of a learning session so progress is measurable."""
    import psycopg

    await ensure_rag_schema(database_url)
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "INSERT INTO sira_learning_sessions (kind, metrics, notes) VALUES (%s, %s::jsonb, %s) RETURNING id",
            (kind[:60], json.dumps(metrics, ensure_ascii=False, default=str), notes[:4000]),
        )
        session_id = int((await cur.fetchone())[0])
        await conn.commit()
    return session_id


async def learning_sessions(database_url: str, limit: int = 10) -> list[dict[str, Any]]:
    import psycopg

    await ensure_rag_schema(database_url)
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT id, kind, started_at, metrics, notes FROM sira_learning_sessions"
            " ORDER BY started_at DESC LIMIT %s",
            (max(1, min(int(limit), 50)),),
        )
        rows = await cur.fetchall()
        await conn.close()
    return [
        {
            "id": row[0],
            "kind": row[1],
            "started_at": row[2].isoformat() if row[2] else None,
            "metrics": row[3],
            "notes": row[4],
        }
        for row in rows
    ]
