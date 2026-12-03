"""Training data and evaluation for SIRA.

Two artefacts are produced from the knowledge base:

1. An instruction corpus (``JSONL``) built from verified findings. It is the
   input any fine-tuning run needs later, and it is also a regression guard:
   every generated answer must keep its sources and its confidence label.
   The corpus deliberately contains three answer styles:
   - facts with sources (``verified`` / ``provisional``),
   - corrections, pairing a superseded version with the newer one so a model
     learns that knowledge has a version and which one wins,
   - honest refusals for open gaps, so a model never invents a number.
2. A retrieval evaluation that measures hit rate of the RAG layer, which is
   the honest metric for "learning speed": can SIRA find what it already
   learned, in the wording a colleague would use?
"""

from __future__ import annotations

import json
from typing import Any

from shared.sira.knowledge import normalize_text
from shared.sira.rag import hybrid_search

CONFIDENCE_ORDER = {"verified": 0, "provisional": 1, "unreviewed": 2}


def _question_variants(topic: str, arabic_summary: str, statement: str) -> list[str]:
    """Build natural question phrasings for one knowledge item."""
    questions: list[str] = []
    if arabic_summary:
        questions.append(arabic_summary.split(":", 1)[0].strip() + "؟")
        questions.append(f"ما الذي تعرفه عن {topic.replace('_', ' ')}؟")
    questions.append(f"What do you know about {topic.replace('_', ' ')}?")
    headline = statement.split(".")[0].strip()
    if len(headline) > 20:
        questions.append(headline)
    return [q for q in questions if len(q) > 3]


async def build_instruction_corpus(
    database_url: str,
    *,
    out_path: str = "",
    include_unverified: bool = False,
) -> dict[str, Any]:
    """Build the instruction corpus from the knowledge base."""
    import psycopg

    rows_out: list[dict[str, Any]] = []
    stats = {"facts": 0, "corrections": 0, "gaps": 0, "skipped": 0}

    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """
            SELECT id, topic_key, domain, statement, confidence, evidence, source_urls,
                   observed_at, metadata, status, superseded_by
              FROM sira_findings
             ORDER BY observed_at ASC
            """
        )
        findings = await cur.fetchall()
        await conn.close()

    by_topic: dict[str, list[Any]] = {}
    for row in findings:
        by_topic.setdefault(row[1], []).append(row)

    for topic, versions in by_topic.items():
        active = [row for row in versions if row[9] == "active"]
        superseded = [row for row in versions if row[9] == "superseded"]
        for row in active:
            meta = row[8] or {}
            statement = str(row[3] or "")
            # a readable label beats the internal hash topic key
            label = str(meta.get("topic") or "").strip() or statement[:70].strip() or topic
            confidence = str(row[4] or "")
            arabic = str(meta.get("arabic_summary") or "")
            sources = row[6] or []
            evidence = row[5] or []
            if meta.get("owner_decision") != "confirmed":
                stats["gaps"] += 1
                rows_out.append(
                    {
                        "instruction": f"ما مصدر المعلومة عن {label[:70]}؟",
                        "input": "",
                        "output": (
                            "هذه فجوة بحث مفتوحة لم تُتحقق بعد، وأي رقم أو تاريخ فيها "
                            "افتراض غير مسموح. يلزم مصدر رسمي ومراجعة محاسب قبل الاستخدام."
                        ),
                        "metadata": {"kind": "gap", "topic": label, "finding_id": row[0],
                                     "status": row[9], "owner_decision": meta.get("owner_decision")},
                    }
                )
                continue
            answer_parts = [statement]
            if arabic:
                answer_parts.append(arabic)
            if evidence:
                answer_parts.append("الأدلة: " + " | ".join(str(item) for item in evidence[:4]))
            if sources:
                answer_parts.append("المصادر: " + " | ".join(str(item) for item in sources[:4]))
            answer_parts.append(f"درجة الثقة: {confidence}")
            for question in _question_variants(label, arabic, statement):
                rows_out.append(
                    {
                        "instruction": "أجب اعتمادًا على معرفتك الموثّقة فقط، واذكر المصادر.",
                        "input": question,
                        "output": "\n".join(answer_parts),
                        "metadata": {
                            "kind": "fact",
                            "topic": label,
                            "domain": row[2],
                            "finding_id": row[0],
                            "confidence": confidence,
                        },
                    }
                )
                stats["facts"] += 1
            if superseded:
                old = superseded[-1]
                old_answer = (
                    f"هذه نسخة أقدم من المعرفة بتاريخ {old[7]}, وقد تم تجاوزها "
                    f"بالنسخة الأحدث رقم {row[0]}. النسخة الصحيحة هي:\n{statement}"
                )
                rows_out.append(
                    {
                        "instruction": "أجب اعتمادًا على معرفتك الموثّقة فقط، واذكر المصادر.",
                        "input": str(old[3] or "")[:220],
                        "output": old_answer,
                        "metadata": {
                            "kind": "correction",
                            "topic": label,
                            "superseded_finding_id": old[0],
                            "current_finding_id": row[0],
                        },
                    }
                )
                stats["corrections"] += 1

    if out_path:
        with open(out_path, "w", encoding="utf-8") as stream:
            for row in rows_out:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    stats["total"] = len(rows_out)
    return stats


async def evaluate_retrieval(
    database_url: str,
    *,
    limit: int = 20,
    domain: str | None = None,
) -> dict[str, Any]:
    """Measure whether the RAG layer can find what SIRA already learned.

    Questions are generated from the active findings, so the evaluation always
    reflects real knowledge instead of a hand written checklist.
    """
    import psycopg

    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        clause = "status = 'active'"
        params: list[Any] = []
        if domain:
            clause += " AND domain = %s"
            params.append(domain)
        await cur.execute(
            f"""
            SELECT id, topic_key, statement, metadata FROM sira_findings
             WHERE {clause} AND confidence='verified'
               AND metadata->>'owner_decision'='confirmed'
             ORDER BY observed_at DESC LIMIT 60
            """,
            tuple(params),
        )
        rows = await cur.fetchall()
        await conn.close()

    cases: list[dict[str, Any]] = []
    for row in rows:
        meta = row[3] or {}
        statement = str(row[2] or "")
        label = str(meta.get("topic") or "").strip() or statement[:70].strip() or row[1]
        questions = _question_variants(label, str(meta.get("arabic_summary") or ""), statement)
        if not questions:
            continue
        cases.append({"question": questions[-1], "finding_id": row[0], "topic": label})

    hits = 0
    scored = 0
    details: list[dict[str, Any]] = []
    for case in cases[:limit]:
        results = await hybrid_search(database_url, case["question"], domain=domain, limit=8)
        found = any(
            int(item.get("finding_id") or 0) == int(case["finding_id"]) for item in results
        )
        hits += 1 if found else 0
        scored += 1
        details.append(
            {
                "question": case["question"][:120],
                "topic": case["topic"],
                "found": found,
                "top_kind": results[0]["kind"] if results else "",
            }
        )
    return {
        "cases": scored,
        "hits": hits,
        "hit_rate": round(hits / scored, 3) if scored else 0.0,
        "details": details,
    }


async def corpus_quality(database_url: str) -> dict[str, Any]:
    """Summarise the knowledge base from a training data point of view."""
    import psycopg

    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """
            SELECT confidence, status, count(*) FROM sira_findings GROUP BY 1, 2
            """
        )
        distribution = {(row[0], row[1]): row[2] for row in await cur.fetchall()}
        await cur.execute(
            """
            SELECT count(*), count(DISTINCT topic_key) FROM sira_findings
             WHERE status='active' AND confidence='verified'
               AND metadata->>'owner_decision'='confirmed'
            """
        )
        active_row = await cur.fetchone()
        await cur.execute("SELECT count(*) FROM sira_documents")
        documents = int((await cur.fetchone())[0])
        await cur.execute("SELECT count(*) FROM sira_chunks")
        chunks = int((await cur.fetchone())[0])
        await cur.execute("SELECT count(*) FROM sira_chunks WHERE embedding IS NOT NULL")
        embedded = int((await cur.fetchone())[0])
        await cur.close()
    counts = {f"{key[0]}_{key[1]}": value for key, value in distribution.items()}
    return {
        "active_findings": int(active_row[0]),
        "active_topics": int(active_row[1]),
        "confidence_distribution": counts,
        "documents": documents,
        "chunks": chunks,
        "embedded_chunks": embedded,
        "trainable_share": round(
            (counts.get("verified_active", 0) + counts.get("provisional_active", 0))
            / max(1, int(active_row[0])),
            3,
        ),
    }


def normalize_question(text: str) -> str:
    """Public helper so callers normalise the same way the retriever does."""
    return normalize_text(text)
