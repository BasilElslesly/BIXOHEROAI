"""دليل تعلّم قابل للتحقق لـ SIRA.

الوحدة لا تصف التعلّم ولا تدّعيه، بل تقيسه من قاعدة البيانات نفسها.
كل بند في التقرير المقابل يقابله استعلام حقيقي، وأي بند لا يمكن
التحقق منه يظهر كـ«غير متاح» بدل تقدير.
"""

from __future__ import annotations

import json
from typing import Any

import psycopg


async def _fetch(conn: psycopg.AsyncConnection, query: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    async with conn.cursor() as cur:
        await cur.execute(query, params)
        rows = await cur.fetchall()
    return list(rows)


async def knowledge_growth(database_url: str) -> dict[str, Any]:
    """نمو مخزن المعرفة عبر الزمن: كم سطر، كم موضوع، كم مُصحَّح."""
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        per_day = await _fetch(
            conn,
            "SELECT date(observed_at)::text, count(*), count(DISTINCT topic_key) "
            "FROM sira_findings WHERE status='active' AND confidence='verified' "
            "AND metadata->>'owner_decision'='confirmed' GROUP BY 1 ORDER BY 1",
        )
        totals = await _fetch(
            conn,
            "SELECT count(*), count(DISTINCT topic_key), "
            "count(*) FILTER (WHERE status = 'active' AND confidence='verified' AND metadata->>'owner_decision'='confirmed'), "
            "count(*) FILTER (WHERE status = 'superseded'), "
            "count(*) FILTER (WHERE verified_at IS NOT NULL AND metadata->>'owner_decision'='confirmed') "
            "FROM sira_findings",
        )
        sources = await _fetch(conn, "SELECT count(*) FROM sira_sources")
        memories = await _fetch(
            conn,
            "SELECT count(*), count(*) FILTER (WHERE embedding IS NOT NULL) "
            "FROM bixo_memories WHERE metadata->>'component' = 'sira'",
        )
    row = totals[0] if totals else (0, 0, 0, 0, 0)
    return {
        "per_day": [
            {"day": day, "findings": int(count), "topics": int(topics)}
            for day, count, topics in per_day
        ],
        "total_findings": int(row[0]),
        "distinct_topics": int(row[1]),
        "active_findings": int(row[2]),
        "superseded_findings": int(row[3]),
        "verified_findings": int(row[4]),
        "sources_stored": int(sources[0][0]) if sources else 0,
        "memory_rows": int(memories[0][0]) if memories else 0,
        "memory_rows_with_embedding": int(memories[0][1]) if memories else 0,
    }


async def correction_trail(database_url: str, limit: int = 5) -> list[dict[str, Any]]:
    """أمثلة حقيقية على التصحيح: النسخة القديمة والنسخة الأحدث لنفس الموضوع."""
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        rows = await _fetch(
            conn,
            """
            SELECT old.topic_key, old.statement AS old_statement, old.observed_at AS old_seen,
                   new.id AS new_id, new.statement AS new_statement, new.observed_at AS new_seen,
                   new.confidence, new.publishers
              FROM sira_findings old
              JOIN sira_findings new ON new.id = old.superseded_by
             WHERE old.superseded_by IS NOT NULL
               AND new.metadata->>'owner_decision'='confirmed'
             ORDER BY new.observed_at DESC
             LIMIT %s
            """,
            (max(1, min(int(limit), 20)),),
        )
    return [
        {
            "topic_key": topic_key,
            "label": " ".join(str(old_statement or "").split()[:8]),
            "previous_statement": old_statement,
            "previous_seen_at": old_seen.isoformat() if old_seen else None,
            "current_statement": new_statement,
            "current_seen_at": new_seen.isoformat() if new_seen else None,
            "confidence": confidence,
            "publishers": publishers,
        }
        for topic_key, old_statement, old_seen, _new_id, new_statement, new_seen, confidence, publishers in rows
    ]


async def retrieval_probe(database_url: str, query: str, limit: int = 5) -> dict[str, Any]:
    """اختبار استرجاع حقيقي: هل تصل معرفة SIRA السابقة عند السؤال عنها؟"""
    from shared.sira.knowledge import load_findings

    from shared.sira.knowledge import normalize_text

    rows = await load_findings(database_url, limit=500)
    terms = [term for term in query.casefold().split() if len(term) > 2]
    normalized_terms = [normalize_text(term) for term in terms if len(normalize_text(term)) > 2]

    def _hay(row: dict[str, Any]) -> str:
        meta = row.get("metadata") or {}
        return " ".join(
            [
                str(row.get("statement") or ""),
                str(meta.get("arabic_summary") or ""),
                str(meta.get("topic") or ""),
            ]
        ).casefold()

    hits = []
    for row in rows:
        hay = _hay(row)
        matched = any(term in hay for term in terms)
        if not matched:
            norm_hay = normalize_text(hay)
            matched = any(term in norm_hay for term in normalized_terms)
        if not (terms and matched):
            continue
        meta = row.get("metadata") or {}
        hits.append(
            {
                "statement": str(row.get("statement") or ""),
                "arabic_summary": str(meta.get("arabic_summary") or ""),
                "topic": str(meta.get("topic") or ""),
                "confidence": row.get("confidence"),
                "observed_at": str(row.get("observed_at") or ""),
            }
        )
    return {
        "query": query,
        "candidates_scanned": len(rows),
        "hits": hits[: max(1, min(int(limit), 20))],
        "hit_count": len(hits),
    }


async def semantic_probe(database_url: str, query: str, limit: int = 5) -> dict[str, Any]:
    """اختبار استرجاع دلالي من الذاكرة الموحّدة (vector) إن توفّر."""
    try:
        import sys
        from pathlib import Path

        orchestrator_root = Path(__file__).resolve().parents[2] / "core" / "agent-orchestrator"
        if str(orchestrator_root) not in sys.path:
            sys.path.insert(0, str(orchestrator_root))
        from app.config import Settings
        from app.memory import search_memories
    except Exception:  # noqa: BLE001 - غياب المنسّق لا يعني غياب التعلّم
        return {"available": False, "reason": "orchestrator_import_failed", "hits": []}

    try:
        settings = Settings(database_url=database_url)
        rows = await search_memories(settings, "basil", query, limit=limit, memory_types=["knowledge"])
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": type(exc).__name__, "hits": []}
    sira_rows = [row for row in rows if (row.get("metadata") or {}).get("component") == "sira"]
    return {
        "available": True,
        "returned": len(rows),
        "sira_hits": len(sira_rows),
        "hits": [
            {
                "title": str(row.get("title") or "")[:140],
                "score": round(float(row.get("score") or 0.0), 4),
                "confidence": (row.get("metadata") or {}).get("confidence"),
            }
            for row in sira_rows
        ],
    }


async def baseline_state(database_url: str, current: dict[str, int] | None = None) -> dict[str, Any]:
    """خط الأساس المتحرّك (متوسط متحرك) مقارنة بتوزيع اليوم."""
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        rows = await _fetch(conn, "SELECT domain, count, observed_at FROM sira_baseline ORDER BY domain")
    baseline = {
        str(domain): int(count) for domain, count, _observed in rows
    }
    comparison: list[dict[str, Any]] = []
    for domain, count in (current or {}).items():
        base = baseline.get(domain)
        if not base:
            continue
        ratio = count / base
        comparison.append(
            {
                "domain": domain,
                "current": count,
                "baseline": base,
                "ratio": round(ratio, 2),
                "spike": ratio >= 2.0,
            }
        )
    return {"baseline": baseline, "comparison": comparison}


async def rag_state(database_url: str) -> dict[str, Any]:
    """قياسات طبقة التعلّم: مستندات متعلَّمة، أجزاء متجهة، مهام، جلسات."""
    try:
        import psycopg

        async with (
            await psycopg.AsyncConnection.connect(database_url) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute("SELECT count(*) FROM sira_documents")
            documents = int((await cur.fetchone())[0])
            await cur.execute("SELECT count(*) FROM sira_chunks")
            chunks = int((await cur.fetchone())[0])
            await cur.execute("SELECT count(*) FROM sira_chunks WHERE embedding IS NOT NULL")
            embedded = int((await cur.fetchone())[0])
            await cur.execute("SELECT count(*) FROM sira_tasks WHERE status = 'open'")
            open_tasks = int((await cur.fetchone())[0])
            await cur.execute("SELECT count(*) FROM sira_tasks")
            tasks = int((await cur.fetchone())[0])
            await cur.execute("SELECT count(*) FROM sira_learning_sessions")
            sessions = int((await cur.fetchone())[0])
            await cur.execute(
                "SELECT category, count(*) FROM sira_documents GROUP BY 1 ORDER BY 2 DESC"
            )
            categories = {str(row[0]): int(row[1]) for row in await cur.fetchall()}
            await cur.close()
    except Exception as exc:  # noqa: BLE001 - the layer may be missing on an old database
        return {"available": False, "reason": type(exc).__name__}
    return {
        "available": True,
        "documents": documents,
        "chunks": chunks,
        "embedded_chunks": embedded,
        "open_tasks": open_tasks,
        "tasks": tasks,
        "learning_sessions": sessions,
        "document_categories": categories,
    }

async def trajectory_state(database_url: str, domain: str = "sira") -> dict[str, Any]:
    """Measure persisted trajectory evaluations for one research/agent domain."""
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        rows = await _fetch(
            conn,
            """SELECT count(*),
                      round(avg(NULLIF(metadata->>'score','')::numeric), 1),
                      count(*) FILTER (WHERE metadata->>'verdict'='strong'),
                      count(*) FILTER (WHERE metadata->>'verdict' IN ('weak','failed'))
                 FROM bixo_memories
                WHERE user_id='basil'
                  AND metadata->>'lesson'='trajectory_evaluation'
                  AND metadata->>'domain' = %s""",
            (domain,),
        )
    row = rows[0] if rows else (0, None, 0, 0)
    return {"domain": domain, "evaluations": int(row[0]), "average_score": float(row[1]) if row[1] is not None else None,
            "strong": int(row[2]), "weak_or_failed": int(row[3])}


async def learning_proof(
    database_url: str,
    *,
    query: str = "الدولار",
    current_distribution: dict[str, int] | None = None,
) -> dict[str, Any]:
    """يبني تقرير التعلّم كاملًا من استعلامات حقيقية."""
    if not database_url:
        return {"available": False, "reason": "no_database_url"}
    growth = await knowledge_growth(database_url)
    corrections = await correction_trail(database_url)
    retrieval = await retrieval_probe(database_url, query)
    semantic = await semantic_probe(database_url, query)
    baseline = await baseline_state(database_url, current_distribution)
    stack = await rag_state(database_url)
    trajectories = await trajectory_state(database_url, domain="sira")
    return {
        "available": True,
        "knowledge_growth": growth,
        "correction_trail": corrections,
        "retrieval": retrieval,
        "semantic_retrieval": semantic,
        "baseline": baseline,
        "learning_stack": stack,
        "trajectory_evaluations": trajectories,
    }


def format_learning_proof(proof: dict[str, Any]) -> str:
    """صياغة الدليل بالعربية بصيغة قابلة للقراءة في الطرفية أو تليجرام."""
    if not proof.get("available"):
        return f"تعذّر التحقق من التعلّم: {proof.get('reason', 'غير معروف')}"
    growth = proof["knowledge_growth"]
    retrieval = proof["retrieval"]
    semantic = proof["semantic_retrieval"]
    baseline = proof["baseline"]
    stack = proof.get("learning_stack") or {}
    trajectories = proof.get("trajectory_evaluations") or {}
    lines = [
        "دليل تعلّم SIRA (مقيس من قاعدة البيانات لا من الوعد)",
        f"• السطور المخزّنة: {growth['total_findings']} | موضوعات مختلفة: {growth['distinct_topics']}",
        f"• نشطة: {growth['active_findings']} | مُصحَّحة (superseded): {growth['superseded_findings']} | مؤكَّدة: {growth['verified_findings']}",
        f"• مصادر محفوظة: {growth['sources_stored']} | ذاكرة موحّدة: {growth['memory_rows']} (منها {growth['memory_rows_with_embedding']} بتضمين vector)",
    ]
    if stack.get("available"):
        lines.append(
            f"• طبقة التعلّم: {stack['documents']} مستند متعلَّم | {stack['chunks']} جزء "
            f"({stack['embedded_chunks']} متجه) | مهام تنسيق مفتوحة: {stack['open_tasks']} | جلسات تعلّم مسجّلة: {stack['learning_sessions']}"
        )
        if stack.get("document_categories"):
            lines.append(
                "• ما تعلّمته: "
                + "، ".join(f"{name}: {count}" for name, count in list(stack["document_categories"].items())[:5])
            )
    if trajectories:
        lines.append(
            f"• تقييم مسارات أبحاث SIRA: {trajectories.get('evaluations', 0)} | "
            f"متوسط الدرجة: {trajectories.get('average_score') if trajectories.get('average_score') is not None else 'غير متاح'} | "
            f"قوية: {trajectories.get('strong', 0)} | ضعيفة/فاشلة: {trajectories.get('weak_or_failed', 0)}"
        )
    if growth["per_day"]:
        lines.append("• التوزيع اليومي: " + "، ".join(
            f"{item['day']}: {item['findings']} سطر / {item['topics']} موضوع" for item in growth["per_day"]
        ))
    for example in proof["correction_trail"][:3]:
        lines.append(
            f"• تصحيح على موضوع «{example.get('label') or example['topic_key'][:40]}»: "
            f"النسخة السابقة ({example['previous_seen_at']}) ← النسخة الأحدث ({example['current_seen_at']})، "
            f"درجة الثقة الآن {example['confidence']}"
        )
    lines.append(
        f"• الاسترجاع بالمفتاح عن «{retrieval['query']}»: {retrieval['hit_count']} نتيجة من {retrieval['candidates_scanned']} موضوع مفحوص"
    )
    if semantic.get("available"):
        lines.append(f"• الاسترجاع الدلالي: {semantic.get('sira_hits', 0)} نتيجة SIRA من {semantic.get('returned', 0)} نتيجة")
    else:
        lines.append(f"• الاسترجاع الدلالي: غير متاح ({semantic.get('reason')})")
    spikes = [item for item in baseline["comparison"] if item["spike"]]
    if spikes:
        lines.append("• ارتفاع غير معتاد مقارنة بخط الأساس: " + "، ".join(
            f"{item['domain']} {item['current']} مقابل {item['baseline']} (×{item['ratio']})" for item in spikes
        ))
    else:
        lines.append("• لا ارتفاعات غير معتادة مقارنة بخط الأساس اليوم.")
    return "\n".join(lines)


if __name__ == "__main__":  # pragma: no cover - أداة يدوية
    import asyncio

    url = "postgresql:///bixoheroai_orchestrator?user=basil"
    print(format_learning_proof(asyncio.run(learning_proof(url))))
