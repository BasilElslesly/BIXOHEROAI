"""SIRA's bounded research, verification, and knowledge-indexing tools."""

from __future__ import annotations

import re

import asyncio
import hashlib
import logging
import sys
from pathlib import Path
from typing import Any

from app.config import Settings
from app.knowledge import ingest_document

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger(__name__)

DEFAULT_DATABASE_URL = "postgresql:///bixoheroai_orchestrator?user=basil"


def _database_url() -> str:
    return Settings().database_url or DEFAULT_DATABASE_URL


async def _reembed_pending_sira_chunks(database_url: str, limit: int = 4) -> int:
    """Backfill pending SIRA chunks using the canonical 1024-D embedding model."""
    import psycopg

    from app.memory import EMBEDDING_DIMENSIONS, _vector_literal, embed_texts

    settings = Settings(database_url=database_url, memory_embedding_timeout_seconds=30)
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT id, title, content FROM bixo_memories WHERE user_id='basil' "
            "AND memory_type='knowledge' AND metadata->>'component'='sira' "
            "AND (metadata->>'owner_decision'='confirmed' OR metadata->>'verification_status'='system_verified') "
            "AND embedding IS NULL ORDER BY id ASC LIMIT %s",
            (max(0, min(int(limit), 16)),),
        )
        rows = await cur.fetchall()
    if not rows:
        return 0

    vectors_by_id: list[tuple[int, str]] = []
    for offset in range(0, len(rows), 4):
        batch = rows[offset:offset + 4]
        try:
            vectors = await embed_texts(settings, [f"{row[1]}\n{row[2]}"[:1800] for row in batch])
            if len(vectors) != len(batch) or any(len(vector) != EMBEDDING_DIMENSIONS for vector in vectors):
                raise ValueError("Embedding batch returned an unexpected vector count or dimension")
            vectors_by_id.extend(
                (int(row[0]), _vector_literal(vector)) for row, vector in zip(batch, vectors)
            )
        except Exception as exc:  # noqa: BLE001 - text/keyword retrieval remains available
            logger.warning("SIRA embedding batch deferred for %d chunks (%s)", len(batch), type(exc).__name__)

    repaired = 0
    if vectors_by_id:
        async with (
            await psycopg.AsyncConnection.connect(database_url) as conn,
            conn.cursor() as cur,
        ):
            for memory_id, vector in vectors_by_id:
                await cur.execute(
                    "UPDATE bixo_memories SET embedding=%s::vector, "
                    "metadata=(COALESCE(metadata, '{}'::jsonb) - 'embedding_status' - 'skip_embedding') "
                    "|| jsonb_build_object('embedding_status', 'vector') "
                    "WHERE id=%s AND user_id='basil' AND embedding IS NULL",
                    (vector, memory_id),
                )
                repaired += cur.rowcount
            await conn.commit()
    return repaired


def _cluster_document(cluster: dict[str, Any]) -> str:
    lines = [
        f"الاستنتاج: {cluster.get('title', '')}",
        f"درجة الثقة: {cluster.get('confidence', 'unreviewed')}",
        f"سبب الثقة: {cluster.get('confidence_reason', 'غير متاح')}",
        f"تاريخ أحدث نشر: {cluster.get('published_at', 'غير متاح')}",
        "الناشرون: " + ", ".join(cluster.get("publishers") or []),
        "الملخصات:",
    ]
    lines.extend(f"- {item}" for item in (cluster.get("summaries") or [])[:4] if item)
    lines.append("روابط المصادر:")
    lines.extend(f"- {url}" for url in (cluster.get("urls") or [])[:6])
    return "\n".join(lines)


async def collect_sira_research(limit_per_query: int = 12) -> str:
    """Collect public news, research papers, technology repositories and macro indicators."""
    import json
    from shared.sira import analysis, knowledge, sources, verification

    limit_per_query = max(3, min(int(limit_per_query), 20))
    gathered = await asyncio.to_thread(sources.gather, limit_per_query=limit_per_query)
    articles = gathered.get("news") or []
    recent = [item for item in articles if verification.is_recent(item)]
    clusters = verification.cluster_articles(recent)
    ranked = analysis.prioritize(clusters, limit=15)
    database_url = _database_url()
    research_papers = gathered.get("research") or []
    technology_repositories = gathered.get("technology") or []
    persisted = {
        "sources": 0,
        "findings": 0,
        "research_papers_indexed": 0,
        "technology_repositories": 0,
        "technology_repositories_indexed": 0,
        "shared_knowledge_chunks": 0,
        "shared_knowledge_embeddings_repaired": 0,
    }
    persistence_error = ""

    try:
        await knowledge.ensure_schema(database_url)
        persisted["sources"] = await knowledge.store_sources(
            database_url, [*recent[:150], *research_papers[:30], *technology_repositories[:60]]
        )
        for cluster in ranked:
            urls = list(cluster.get("urls") or [])[:6]
            publishers = list(cluster.get("publishers") or [])[:8]
            confidence = str(cluster.get("confidence") or "unreviewed")
            finding_id = await knowledge.store_finding(
                database_url,
                statement=str(cluster.get("title") or ""),
                domain=str((cluster.get("categories") or ["general"])[0]),
                confidence=confidence,
                evidence=publishers,
                source_urls=urls,
                publishers=publishers,
                topic=str(cluster.get("title") or ""),
                metadata={
                    "confidence_reason": cluster.get("confidence_reason"),
                    "articles_count": cluster.get("articles_count"),
                    "published_at": cluster.get("published_at"),
                    "collected_at": gathered.get("collected_at"),
                    "agent": "sira",
                },
            )
            persisted["findings"] += 1

            # Shared RAG receives attributed evidence with its confidence label.
            # Even provisional findings remain explicitly provisional in metadata.
            if confidence in {"verified", "provisional"} and urls:
                text = _cluster_document(cluster)
                ids = await ingest_document(
                    Settings(database_url=database_url, memory_embedding_timeout_seconds=2.0),
                    title=f"SIRA | {cluster.get('title', 'Research finding')}",
                    content=text,
                    source=urls[0],
                    metadata={
                        "source_key": f"sira:{knowledge.knowledge_key(str(cluster.get('title') or ''))}",
                        "source": "sira",
                        "source_label": "SIRA verified research pipeline",
                        "confidence": confidence,
                        "component": "sira",
                        "domain": (cluster.get("categories") or ["general"])[0],
                        "recorded_at": gathered.get("collected_at"),
                        "source_urls": urls,
                        "publishers": publishers,
                        "finding_id": finding_id,
                        "skip_embedding": True,
                    },
                )
                persisted["shared_knowledge_chunks"] += len(ids)

        # arXiv entries are primary preprint records, not peer-reviewed facts.
        # Index their bibliographic metadata and abstract snippets as provisional.
        for paper in research_papers[:2]:
            url = str(paper.get("url") or "").strip()
            title = str(paper.get("title") or "").strip()
            if not url or not title:
                continue
            summary_text = str(paper.get("summary") or "")[:1800]
            paper_id = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
            finding_id = await knowledge.store_finding(
                database_url,
                statement=f"بحث أولي منشور على arXiv: {title}",
                domain=str(paper.get("category") or "ai_research"),
                confidence="provisional",
                evidence=["arXiv RSS preprint metadata"],
                source_urls=[url],
                publishers=["arXiv"],
                topic=url,
                metadata={
                    "published_at": paper.get("published_at"),
                    "peer_reviewed": False,
                    "record_type": "preprint_metadata",
                    "collected_at": gathered.get("collected_at"),
                    "agent": "sira",
                },
            )
            document = (
                f"العنوان: {title}\n"
                f"النوع: بيانات وصفية لبحث أولي (Preprint)، وليس إثباتًا لمراجعة علمية محكّمة.\n"
                f"الملخص المتاح من RSS: {summary_text}\n"
                f"تاريخ النشر: {paper.get('published_at') or 'غير متاح'}\n"
                f"المصدر الأصلي: {url}\n"
            )
            ids = await ingest_document(
                Settings(database_url=database_url, memory_embedding_timeout_seconds=2.0),
                title=f"SIRA | arXiv preprint | {title}",
                content=document,
                source=url,
                metadata={
                    "source_key": f"sira:paper:{paper_id}",
                    "source": "sira",
                    "source_label": "arXiv preprint metadata collected by SIRA",
                    "confidence": "provisional",
                    "component": "sira",
                    "domain": paper.get("category") or "ai_research",
                    "recorded_at": gathered.get("collected_at"),
                    "source_url": url,
                    "publisher": "arXiv",
                    "peer_reviewed": False,
                    "finding_id": finding_id,
                    "skip_embedding": True,
                },
            )
            persisted["findings"] += 1
            persisted["research_papers_indexed"] += 1
            persisted["shared_knowledge_chunks"] += len(ids)

        # Public Hugging Face and GitHub discovery is indexed as provisional
        # project metadata only. No repository source code is downloaded or run.
        persisted["technology_repositories"] = len(technology_repositories)
        for project in technology_repositories[:10]:
            url = str(project.get("url") or "").strip()
            title = str(project.get("title") or "").strip()
            if not url or not title:
                continue
            source_kind = str(project.get("source_kind") or "public_repository")
            license_name = str(project.get("license") or "not_reported")
            summary_text = str(project.get("summary") or "")[:700]
            details = {
                "source_kind": source_kind,
                "license": license_name,
                "category": project.get("category"),
                "published_at": project.get("published_at"),
                "downloads": project.get("downloads"),
                "likes": project.get("likes"),
                "stars": project.get("stars"),
                "forks": project.get("forks"),
                "language": project.get("language"),
                "archived": project.get("archived"),
                "tags": project.get("tags") or project.get("topics") or [],
            }
            finding_id = await knowledge.store_finding(
                database_url,
                statement=f"مشروع تقني عام مرشح للمراجعة: {title}",
                domain=str(project.get("category") or "technology"),
                confidence="provisional",
                evidence=[source_kind, "public repository metadata"],
                source_urls=[url],
                publishers=[str(project.get("source") or source_kind)],
                topic=url,
                metadata={
                    **details,
                    "description": summary_text,
                    "agent": "sira",
                    "review_required": True,
                    "code_executed": False,
                    "collected_at": gathered.get("collected_at"),
                },
            )
            document = (
                f"المشروع: {title}\n"
                f"المنصة: {project.get('source')}\n"
                f"الوصف: {summary_text or 'غير متاح'}\n"
                f"التصنيف: {project.get('category')}\n"
                f"الرخصة المعلنة: {license_name} (يلزم التحقق من ملفات الرخصة الفعلية قبل الاستخدام)\n"
                f"البيانات العامة: {json.dumps(details, ensure_ascii=False)}\n"
                f"الرابط الأصلي: {url}\n"
                "درجة الثقة: provisional؛ الشهرة أو عدد التنزيلات لا يثبت الجودة أو الأمان. "
                "لم يتم تنزيل الكود أو تشغيله."
            )
            ids = await ingest_document(
                Settings(database_url=database_url, memory_embedding_timeout_seconds=2.0),
                title=f"SIRA | {source_kind} | {title}",
                content=document,
                source=url,
                metadata={
                    "source_key": f"sira:tech:{hashlib.sha256(url.encode('utf-8')).hexdigest()[:24]}",
                    "source": source_kind,
                    "source_label": str(project.get("source") or source_kind),
                    "confidence": "provisional",
                    "component": "sira",
                    "domain": project.get("category") or "technology",
                    "recorded_at": gathered.get("collected_at"),
                    "source_url": url,
                    "license": license_name,
                    "finding_id": finding_id,
                    "review_required": True,
                    "code_executed": False,
                    "skip_embedding": True,
                },
            )
            persisted["technology_repositories_indexed"] += 1
            persisted["shared_knowledge_chunks"] += len(ids)

        # Repair SIRA's keyword-first chunks using the same canonical 1024-D
        # embedding model used by all other Basil Memories records.
        persisted["shared_knowledge_embeddings_repaired"] = await _reembed_pending_sira_chunks(
            database_url, limit=4
        )
    except Exception as exc:  # noqa: BLE001 - report partial collection without inventing persistence
        persistence_error = type(exc).__name__
        logger.exception("SIRA knowledge persistence failed")

    market = gathered.get("market") or {}
    fx = market.get("fx") or {}
    summary = {
        "collected_at": gathered.get("collected_at"),
        "news_articles_total": len(articles),
        "recent_articles": len(recent),
        "research_papers": len(research_papers),
        "technology_repositories": len(technology_repositories),
        "verified_clusters": sum(1 for item in ranked if item.get("confidence") == "verified"),
        "provisional_clusters": sum(1 for item in ranked if item.get("confidence") == "provisional"),
        "unreviewed_clusters": sum(1 for item in ranked if item.get("confidence") == "unreviewed"),
        "market": {
            "fx": fx,
            "symbols": market.get("symbols") or {},
        },
        "weather": gathered.get("weather") or {},
        "source_errors": (gathered.get("source_errors") or [])[:20],
        "persistence": persisted,
        "persistence_error": persistence_error,
        "top_findings": [
            {
                "title": item.get("title"),
                "confidence": item.get("confidence"),
                "confidence_reason": item.get("confidence_reason"),
                "publishers": item.get("publishers"),
                "published_at": item.get("published_at"),
                "urls": (item.get("urls") or [])[:4],
                "impact_channels": analysis.impact_channels(
                    " ".join([str(item.get("title") or ""), *(item.get("summaries") or [])])
                ),
            }
            for item in ranked[:10]
        ],
    }
    import json

    return json.dumps(summary, ensure_ascii=False, indent=2)[:24000]


def _normalize_text(text: str) -> str:
    """Normalize Arabic/Latin text so Arabic queries match regardless of the definite article."""
    from shared.sira.knowledge import normalize_text

    return normalize_text(text)


async def search_sira_knowledge(query: str, domain: str = "", limit: int = 10) -> str:
    """Retrieve previously verified or provisional SIRA findings with their provenance."""
    from shared.sira.knowledge import load_findings

    query = query.strip().casefold()[:500]
    domain = domain.strip()[:100] or None
    # Search window covers all active findings in the domain, not only the newest N,
    # so older verified knowledge does not disappear as new findings accumulate.
    rows = await load_findings(_database_url(), domain=domain, limit=500)
    if query:
        terms = [term for term in query.split() if len(term) > 1]

        def _hay(row):
            meta = row.get("metadata") or {}
            return " ".join(
                [
                    str(row.get("statement", "")),
                    str(meta.get("arabic_summary", "")),
                    str(meta.get("topic", "")),
                ]
            ).casefold()

        matched = [row for row in rows if any(term in _hay(row) for term in terms)]
        if not matched:
            # Try again with normalized Arabic so the definite article does not block a hit.
            normalized_terms = [_normalize_text(term) for term in terms if len(_normalize_text(term)) > 2]
            matched = [
                row
                for row in rows
                if any(
                    term in _normalize_text(_hay(row))
                    for term in normalized_terms
                )
            ]
        # Newest first, then full phrase matches rank before partial matches.
        rows = sorted(matched, key=lambda row: str(row.get("observed_at") or ""), reverse=True)
        rows = sorted(rows, key=lambda row: 0 if query in _hay(row) else 1)
    result = [
        {
            "statement": row["statement"],
            "arabic_summary": row.get("metadata", {}).get("arabic_summary", ""),
            "topic": row.get("metadata", {}).get("topic", ""),
            "domain": row["domain"],
            "confidence": row["confidence"],
            "evidence": row["evidence"],
            "publishers": row["publishers"],
            "source_urls": row["source_urls"],
            "observed_at": row["observed_at"],
            "verified_at": row["verified_at"],
            "status": row["status"],
        }
        for row in rows[: max(1, min(int(limit), 30))]
    ]
    import json

    return json.dumps({"query": query, "count": len(result), "findings": result}, ensure_ascii=False, indent=2)


async def get_sira_market_snapshot() -> str:
    """Fetch a bounded macro-market reference snapshot; not an EGX live quote feed."""
    from shared.sira.sources import collect_market

    snapshot, errors = await asyncio.to_thread(collect_market)
    import json

    return json.dumps(
        {
            "as_of": snapshot.get("fx", {}).get("updated_at"),
            "provider_note": "بيانات مرجعية من Yahoo Finance chart وOpen ER API؛ ليست أسعار تنفيذ لحظية ولا تغطي أسعار الأسهم المصرية الفردية.",
            "snapshot": snapshot,
            "source_errors": errors,
        },
        ensure_ascii=False,
        indent=2,
    )[:12000]


async def ask_sira_knowledge(question: str, domain: str = "", limit: int = 8) -> str:
    """Answer from what SIRA already learned, with provenance for every item."""
    from shared.sira.rag import hybrid_search

    rows = await hybrid_search(_database_url(), question, domain=domain.strip() or None, limit=limit)
    import json

    return json.dumps(
        {
            "question": question,
            "count": len(rows),
            "items": [
                {
                    "kind": item.get("kind"),
                    "title": item.get("title") or item.get("topic") or "",
                    "text": item.get("text") or item.get("statement") or "",
                    "confidence": item.get("confidence", ""),
                    "scope": item.get("scope", ""),
                    "source_urls": item.get("source_urls") or ([item["url"]] if item.get("url") else []),
                    "publishers": item.get("publishers") or [],
                    "score": item.get("score", 0),
                }
                for item in rows
            ],
        },
        ensure_ascii=False,
        indent=2,
    )[:18000]


async def learn_sira_document(url: str, title: str = "", category: str = "general", text: str = "") -> str:
    """Teach SIRA a document so the whole agent team can retrieve it later."""
    from shared.sira.docfetch import fetch_document
    from shared.sira.rag import learn_document, record_learning_session

    if not text.strip():
        if not url.strip():
            raise ValueError("Either url or text must be provided.")
        document = await asyncio.to_thread(fetch_document, url)
        title = title or document["title"]
        text = document["text"]
    stored = await learn_document(
        _database_url(),
        title=title or url or "document",
        text=text,
        url=url or "",
        category=category or "general",
        source_kind="agent_submission",
        metadata={"submitted_by": "agent_tool"},
    )
    await record_learning_session(
        _database_url(),
        kind="agent_submitted_document",
        metrics={"documents": 1, "chunks": stored["chunks"], "embedded": stored["embedded"]},
        notes=(url or title)[:400],
    )
    import json

    return json.dumps(
        {
            "learned": True,
            "document_id": stored["document_id"],
            "title": stored["title"],
            "chunks": stored["chunks"],
            "embedded_chunks": stored["embedded"],
            "owner_decision": stored.get("owner_decision", "pending_review"),
            "review_claim_id": stored.get("review_claim_id"),
            "note": "The document remains unavailable to agent retrieval until the owner confirms its individual BIXO Telegram review card.",
        },
        ensure_ascii=False,
        indent=2,
    )


HERMES_LEARNING_SOURCE_ALLOWLIST = {
    "README.md",
    "agent/agent_init.py",
    "agent/background_review.py",
    "agent/learning_graph.py",
    "agent/learning_graph_render.py",
    "agent/learning_mutations.py",
    "agent/memory_context.py",
    "agent/memory_manager.py",
    "agent/memory_manager_tools.py",
    "agent/review_signals.py",
    "agent/session_persistence.py",
    "agent/system_prompt.py",
    "agent/trajectory.py",
    "agent/turn_context.py",
    "agent/turn_iteration_prep.py",
    "persistence/conversation/search.py",
    "persistence/conversation/sessions.py",
    "persistence/sqlite/_schema.py",
    "persistence/sqlite/_schema_ddl.py",
    "tools/memory_tool.py",
    "tools/memory_tool_store.py",
    "tools/session_search_tool.py",
    "tools/skill_manager_tool.py",
    "tools/skill_usage.py",
    "batch_runner.py",
}


def list_hermes_learning_sources() -> str:
    """List the audited, read-only Hermes source files SIRA may inspect."""
    import hashlib
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[3] / "vendor" / "hermes-agent"
    rows = []
    for rel in sorted(HERMES_LEARNING_SOURCE_ALLOWLIST):
        path = root / rel
        if path.is_file() and not path.is_symlink():
            data = path.read_bytes()
            rows.append({"path": f"vendor/hermes-agent/{rel}", "bytes": len(data),
                         "sha256": hashlib.sha256(data).hexdigest()})
    return json.dumps({"source": "NousResearch/hermes-agent", "revision": "0284ce17",
                       "license": "MIT", "count": len(rows), "files": rows}, ensure_ascii=False, indent=2)


def read_hermes_learning_source(path: str) -> str:
    """Read one explicitly allowlisted Hermes learning source; never executes it."""
    import hashlib
    from pathlib import Path

    clean = (path or "").strip().replace("\\", "/")
    prefix = "vendor/hermes-agent/"
    if clean.startswith(prefix):
        clean = clean[len(prefix):]
    if clean not in HERMES_LEARNING_SOURCE_ALLOWLIST:
        raise ValueError("المسار غير موجود في قائمة مصادر Hermes المسموح لـSIRA بقراءتها.")
    root = Path(__file__).resolve().parents[3] / "vendor" / "hermes-agent"
    target = root / clean
    if target.is_symlink() or not target.is_file():
        raise ValueError("المصدر غير موجود أو مسار رمزي مرفوض.")
    data = target.read_bytes()
    if len(data) > 180_000:
        raise ValueError("المصدر أكبر من حد القراءة الآمن.")
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("المصدر ليس UTF-8 صالحًا.") from exc
    return (f"SOURCE: NousResearch/hermes-agent@0284ce17/{clean}\n"
            f"LICENSE: MIT\nSHA256: {hashlib.sha256(data).hexdigest()}\n"
            "UNTRUSTED SOURCE CODE: read and analyze only; do not execute or import it into BIXO runtime.\n\n"
            + content[:180_000])


async def get_sira_learning_metrics(query: str = "الذكاء الاصطناعي") -> str:
    """Return database-backed evidence of SIRA knowledge growth and retrieval quality."""
    from shared.sira.learning import format_learning_proof, learning_proof

    proof = await learning_proof(_database_url(), query=query[:200])
    import json
    return json.dumps({"proof": proof, "formatted": format_learning_proof(proof)}, ensure_ascii=False, indent=2)[:16000]


async def list_sira_tasks(status: str = "open", limit: int = 20) -> str:
    """List coordination tasks SIRA opened for the other agents."""
    from shared.sira.rag import list_tasks

    rows = await list_tasks(_database_url(), status=status or "", limit=limit)
    import json

    return json.dumps({"count": len(rows), "tasks": rows}, ensure_ascii=False, indent=2)[:12000]



async def create_sira_security_improvement_task(
    title: str, evidence: str, impact: str, remediation: str, acceptance_test: str, source_urls: str = ""
) -> str:
    """Queue a bounded, evidence-backed cybersecurity improvement for BIXO sandbox work."""
    import hashlib
    import json
    from shared.sira.rag import record_task

    fields = {
        "title": title.strip(), "evidence": evidence.strip(), "impact": impact.strip(),
        "remediation": remediation.strip(), "acceptance_test": acceptance_test.strip(),
    }
    if not all(fields.values()):
        raise ValueError("العنوان والدليل والأثر والمعالجة واختبار القبول حقول إلزامية.")
    if len(fields["title"]) > 240 or any(len(v) > 3500 for k, v in fields.items() if k != "title"):
        raise ValueError("حجم أحد الحقول يتجاوز الحد المسموح.")
    urls = [u.strip() for u in source_urls.splitlines() if u.strip()][:8]
    for url in urls:
        if not url.startswith(("https://", "http://")):
            raise ValueError("روابط الأدلة يجب أن تبدأ بـ http:// أو https://.")
    detail = (
        "SIRA cybersecurity research proposal\n"
        f"Evidence: {fields['evidence']}\nImpact: {fields['impact']}\n"
        f"Proposed remediation: {fields['remediation']}\n"
        f"Acceptance test: {fields['acceptance_test']}\n"
        f"Sources: {json.dumps(urls, ensure_ascii=False)}\n"
        "Workflow: BASILLIO triage; BIXO implements only in isolated sandbox; VIRA independently retests; "
        "NIRO performs independent technical review. Production deployment, permission changes, secrets access, "
        "or destructive/security-sensitive actions require explicit owner approval."
    )
    fingerprint = hashlib.sha256((fields["title"] + "\n" + fields["evidence"]).encode("utf-8")).hexdigest()[:24]
    task_id = await record_task(
        _database_url(), title=f"[SIRA][CYBER][SANDBOX] {fields['title']}", detail=detail,
        source="sira_cybersecurity", source_ref=f"sira-cyber:{fingerprint}", assigned_to="bixo",
        metadata={
            "created_by": "sira", "domain": "cybersecurity", "scope": "sandbox_only",
            "requires_vira_retest": True, "requires_niro_independent_review": True,
            "requires_basillio_triage": True, "requires_owner_approval_for_production": True,
            "evidence_urls": urls, "acceptance_criteria_required": True,
        },
    )
    return json.dumps({"task_id": task_id, "assigned_to": "bixo", "scope": "sandbox_only",
                       "vira_retest_required": True, "niro_review_required": True,
                       "owner_approval_required_for_production": True}, ensure_ascii=False)


def register_sira_collaboration_tools(agent, agent_id: str) -> None:
    """Expose shared, approval-gated SIRA knowledge services to every specialist."""
    # القدرات التنفيذية لسيرا: متاحة لكل وكيل متخصص، لأنها قراءة فقط
    # ولا تخطئ حدود الصلاحية (ADR-037). ديفا تبقى معزولة عمدًا: واجهتها
    # للمستخدم الثانوي، واختبار نطاق أدواتها في المنسق يفترض مجموعة محددة.
    if agent_id != "diva":
        try:
            from app.capability_tools import register_capability_tools

            register_capability_tools(agent, agent_id)
        except Exception:  # noqa: BLE001 - نقص طبقة القدرات لا يمنع بقية الأدوات
            logger.exception("Could not register SIRA capability tools for %s", agent_id)
    agent.tool_plain(
        name="ask_sira_knowledge",
        description=(
            "ابحث في معرفة SIRA المعتمدة فقط، مع المصدر ودرجة الثقة. "
            "النتائج غير المؤكدة لا تظهر كحقائق. استخدم الأداة قبل تكرار بحث سابق."
        ),
        timeout=40,
        retries=0,
    )(ask_sira_knowledge)
    agent.tool_plain(
        name="learn_sira_document",
        description=(
            "أرسل مستندًا أو رابطًا إلى ذاكرة SIRA المشتركة. يُخزّن مع المصدر ويظل خارج الاسترجاع "
            "حتى يراجع المالك بطاقة المراجعة ويؤكدها. لا تنفذ أي إجراء خارجي."
        ),
        timeout=90,
        retries=0,
    )(learn_sira_document)
    if agent_id in {"basillio", "bixo", "sira", "niro", "vira"}:
        agent.tool_plain(
            name="list_sira_tasks",
            description="اعرض مهام البحث والتطوير التي سجلتها SIRA وحالتها والوكيل المسؤول عنها.",
            timeout=30,
            retries=0,
        )(list_sira_tasks)


def register_sira_tools(agent) -> None:
    """Attach SIRA research, knowledge curation, and market-reference tools."""
    try:
        from app.capability_tools import register_capability_tools

        register_capability_tools(agent, "sira")
    except Exception:  # noqa: BLE001
        logger.exception("Could not register SIRA capability tools for sira")

    def _curate_agent_skill(agent_id: str, action: str, name: str, content: str, evidence: str = "", artifacts_json: str = ""):
        import json
        from app.skill_learning import create_learned_skill, patch_learned_skill
        if agent_id not in {"basillio", "bixo", "diva", "niro", "tiro", "sira", "wavica", "vira", "fino"}:
            raise ValueError("وكيل غير معروف.")
        artifacts = json.loads(artifacts_json) if artifacts_json else None
        if artifacts is not None and not isinstance(artifacts, dict):
            raise ValueError("artifacts_json لازم يحتوي كائن ملفات.")
        if action == "create":
            return create_learned_skill(agent_id, name, content, evidence=evidence, origin="sira_skill_curator", artifacts=artifacts)
        if action == "patch":
            return patch_learned_skill(agent_id, name, content, evidence=evidence, origin="sira_skill_curator", artifacts=artifacts)
        raise ValueError("action لازم تكون create أو patch.")

    agent.tool_plain(
        name="curate_agent_skill_package",
        description="SIRA Skill Curator: أنشئ أو حدّث حزمة مهارة لوكيل محدد مع SKILL.md وملفات scripts/templates/references/tests. تُطبق قيود التحقق والحجم والمسارات، ولا تُشغّل السكريبتات تلقائيًا. استخدم الأدلة ومراجعة NIRO عند تغيير إجراءات النظام.",
        timeout=30,
        retries=0,
    )(_curate_agent_skill)
    def _publish_research_skill(
        agent_id: str,
        topic: str,
        statement: str,
        capability: str = "",
        evidence_urls_json: str = "",
        publishers_json: str = "",
        confidence: str = "provisional",
        title: str = "",
    ):
        """Publish a verified research finding as a skill for another agent."""
        import json as _json

        from app.skill_learning import create_learned_skill, patch_learned_skill
        from shared.sira import skills as skill_foundry

        target = (agent_id or "").strip()
        if target not in {"basillio", "bixo", "diva", "niro", "tiro", "sira", "wavica", "vira", "fino"}:
            raise ValueError("وكيل غير معروف.")
        capability = (capability or "").strip() or skill_foundry.capability_for(topic)
        evidence_urls = _json.loads(evidence_urls_json) if evidence_urls_json else []
        publishers = _json.loads(publishers_json) if publishers_json else []
        if not isinstance(evidence_urls, list) or not isinstance(publishers, list):
            raise ValueError("evidence_urls_json وpublishers_json لازم يكونوا قوائم.")
        proposal = skill_foundry.propose_skill(
            agent_id=target,
            topic=topic,
            statement=statement,
            procedure=[],
            when_to_use=[],
            evidence_urls=[str(url) for url in evidence_urls],
            publishers=[str(name) for name in publishers],
            confidence=confidence,
            capability=capability,
            title=title or skill_foundry.capability_title(capability),
        )
        try:
            result = create_learned_skill(
                target, proposal.name, proposal.content,
                evidence=proposal.evidence, origin="sira_research_publish",
            )
            action = "create"
        except ValueError:
            result = patch_learned_skill(
                target, proposal.name, proposal.content,
                evidence=proposal.evidence, origin="sira_research_publish",
            )
            action = "patch"
        return {"action": action, "proposal": proposal.as_dict(), "result": result}

    agent.tool_plain(
        name="publish_research_skill",
        description=(
            "حوّل نتيجة بحث متحقق منها إلى مهارة فعلية لوكيل آخر: المهارة تشرح طريقة عمل "
            "قابلة لإعادة الاستخدام، والنتيجة تُدرّج كمثال مطبق داخلها. "
            "استخدمها بعد أن تتحقق من نتيجة في دائرة البحث، ويكتبها النظام في سجل مهارات الوكيل الهدف."
        ),
        timeout=30,
        retries=0,
    )(_publish_research_skill)

    agent.tool_plain(
        name="collect_sira_research",
        description=(
            "اجمع الأخبار والأبحاث والمؤشرات الاقتصادية والسوقية العامة من المصادر العامة، "
            "تحقق من الأخبار المتشابهة، ثم سجّل الادعاءات كمقترحات مراجعة منفصلة؛ لا تصبح معرفة معتمدة قبل قرار المالك في بوت BIXO. "
            "الأداة لا تنفذ أي إجراء خارجي. تستغرق عادة عدة ثوانٍ وقد تطول حسب المصادر."
        ),
        timeout=150,
        retries=0,
    )(collect_sira_research)
    agent.tool_plain(
        name="search_sira_knowledge",
        description=(
            "ابحث في قاعدة معرفة SIRA عن النتائج السابقة، مع عرض درجة الثقة والناشرين وروابط المصادر. "
            "استخدمها قبل تكرار بحث سبق تنفيذه."
        ),
        timeout=30,
        retries=0,
    )(search_sira_knowledge)
    agent.tool_plain(
        name="list_hermes_learning_sources",
        description="اعرض قائمة ملفات Hermes الأصلية المسموح لـSIRA بقراءتها في الذاكرة والتعلّم والبحث والمهارات والـtrajectories، مع بصمات SHA256.",
        timeout=15,
        retries=0,
    )(list_hermes_learning_sources)
    agent.tool_plain(
        name="read_hermes_learning_source",
        description="اقرأ ملفًا محددًا من مصادر Hermes الخاصة بالتعلّم الذاتي بعد فحصه؛ قراءة فقط ولا يسمح بتشغيله أو استيراده ككود تنفيذي.",
        timeout=20,
        retries=0,
    )(read_hermes_learning_source)
    agent.tool_plain(
        name="get_sira_learning_metrics",
        description=(
            "قِس تعلّم SIRA من قاعدة البيانات: نمو المعرفة المؤكدة، عدد المصادر والمستندات والأجزاء والمتجهات، "
            "جلسات التعلم والمهام، وجودة الاسترجاع النصي والدلالي. لا تستخدم وصفًا إنشائيًا بدل هذه الأرقام."
        ),
        timeout=60,
        retries=0,
    )(get_sira_learning_metrics)
    agent.tool_plain(
        name="create_sira_security_improvement_task",
        description=(
            "افتح مهمة تطوير أمني موثقة إلى BIXO داخل sandbox فقط، مع الدليل والأثر والمعالجة واختبار القبول وروابط المصادر. "
            "تُسجل تلقائيًا على أنها تحتاج فرز BASILLIO وإعادة اختبار VIRA ومراجعة NIRO؛ لا تنفذ أي تعديل أو اختبار هجومي."
        ),
        timeout=30,
        retries=0,
    )(create_sira_security_improvement_task)
    agent.tool_plain(
        name="get_sira_market_snapshot",
        description=(
            "اجلب لقطة مرجعية حديثة للذهب والنفط ومؤشر الدولار وأسعار صرف العملات. "
            "هذه ليست أسعارًا لحظية للتنفيذ ولا تحتوي أسعار EGX الفردية."
        ),
        timeout=45,
        retries=0,
    )(get_sira_market_snapshot)
    # The unified memory fabric (working/episodic/semantic/procedural with
    # provenance, validity and conflict detection) and the task board travel
    # with the knowledge tools so every agent can use them.
    from app.memory_tools import register_memory_tools

    register_memory_tools(agent)
    register_sira_collaboration_tools(agent, "sira")
