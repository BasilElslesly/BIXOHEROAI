from __future__ import annotations

import hashlib

from llama_index.core.node_parser import SentenceSplitter

from app.config import Settings
from app.memory import embed_texts, save_memory

MAX_DOCUMENT_CHARS = 5_000_000
MAX_DOCUMENT_CHUNKS = 2500
EMBEDDING_BATCH_SIZE = 4


def chunk_text(text: str, max_chars: int = 3500, overlap: int = 250) -> list[str]:
    """Token-aware, sentence-preserving chunks using LlamaIndex core.

    max_chars/overlap remain the public compatibility units; they are converted
    conservatively to approximate tokens so Arabic and English documents share
    one bounded chunking policy.
    """
    normalized = "\n".join(line.strip() for line in text.replace("\r\n", "\n").splitlines()).strip()
    if not normalized:
        return []
    if max_chars < 500 or overlap < 0 or overlap >= max_chars:
        raise ValueError("Invalid chunk size or overlap.")
    chunk_tokens = max(128, max_chars // 4)
    overlap_tokens = min(chunk_tokens - 1, overlap // 4)
    splitter = SentenceSplitter(
        chunk_size=chunk_tokens,
        chunk_overlap=overlap_tokens,
        paragraph_separator="\n\n",
        include_metadata=False,
    )
    chunks = [part.strip() for part in splitter.split_text(normalized) if part.strip()]
    if not chunks:
        return [normalized]
    return chunks


async def ingest_document(
    settings: Settings,
    title: str,
    content: str,
    source: str = "",
    metadata: dict | None = None,
) -> list[int]:
    if len(content) > MAX_DOCUMENT_CHARS:
        raise ValueError(f"Document exceeds the {MAX_DOCUMENT_CHARS:,}-character ingestion limit.")
    chunks = chunk_text(content)
    if not chunks:
        raise ValueError("Document content is empty.")
    if len(chunks) > MAX_DOCUMENT_CHUNKS:
        raise ValueError(f"Document exceeds the {MAX_DOCUMENT_CHUNKS:,}-chunk ingestion limit.")
    supplied_metadata = dict(metadata or {})
    vectors = None
    if supplied_metadata.get("skip_embedding") is not True:
        vectors = []
        for offset in range(0, len(chunks), EMBEDDING_BATCH_SIZE):
            vectors.extend(await embed_texts(settings, chunks[offset:offset + EMBEDDING_BATCH_SIZE]))

    source_fingerprint = hashlib.sha256(
        (title.strip() + "\n" + source.strip() + "\n" + content).encode("utf-8")
    ).hexdigest()
    saved_ids: list[int] = []
    for index, chunk in enumerate(chunks):
        supplied_metadata = dict(metadata or {})
        diva_access = "read" if supplied_metadata.get("diva_access") in (True, "read") else None
        chunk_metadata = {
            **supplied_metadata,
            "diva_access": diva_access,
            "source_key": str(supplied_metadata.get("source_key") or source).strip()[:1000],
            "source": "bixo_knowledge_ingest",
            "source_name": source[:500],
            "source_url": source if source.startswith(("https://", "http://")) else None,
            "document_fingerprint": source_fingerprint,
            "chunk_index": index,
            "chunk_count": len(chunks),
            "source_id": f"knowledge:{source_fingerprint}:{index}",
        }
        memory_id = await save_memory(
            settings,
            "basil",
            "knowledge",
            f"{title[:220]} ({index + 1}/{len(chunks)})",
            chunk,
            chunk_metadata,
            embedding_vector=vectors[index] if vectors is not None else None,
        )
        saved_ids.append(memory_id)

    # Replace superseded chunks only after every new chunk has been persisted successfully.
    # This makes repeated indexing idempotent and prevents stale versions accumulating.
    source_key = str((metadata or {}).get("source_key") or source).strip()[:1000]
    if source_key:
        import psycopg

        if not settings.database_url:
            raise RuntimeError("BIXOHEROAI_DATABASE_URL is not configured")
        async with (
            await psycopg.AsyncConnection.connect(settings.database_url) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute(
                "DELETE FROM bixo_memories WHERE user_id='basil' "
                "AND memory_type='knowledge' AND metadata->>'source_key'=%s "
                "AND metadata->>'document_fingerprint'<>%s",
                (source_key, source_fingerprint),
            )
            await conn.commit()
    return saved_ids
