"""SIRA learning actions: teach itself documents, answer from what it learned,
build training material, evaluate retrieval, and absorb gaps reported by NIRO.

Every action is measurable: the learning session table stores what happened,
so "SIRA is learning" stays a number and not a claim.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from shared.sira import corpus as corpus_module
from shared.sira import docfetch
from shared.sira import rag as rag_module

SECRET_PROFILES = (
    "~/.config/bixoheroai/gemini.env",
    "~/.config/bixoheroai/diva-telegram.env",
)

NIRO_PROPOSALS = Path("/home/basil/BIXOHEROAI/data/niro/proposals.jsonl")
HERMES_LEARNING_REFERENCE = Path("/home/basil/BIXOHEROAI/docs/architecture/HERMES_SELF_LEARNING_ADOPTION_AR.md")

# مكتبة التعلّم الذاتي: أدوات تسرّع تعلّم SIRA ومواد مفاهيمية لمهام البحث
# والتحليل المالي. المصدر أولي ومفتوح، وكل ما يُدخَل يُستشهد به.
LEARNING_LIBRARY: tuple[tuple[str, str, str], ...] = (
    ("learning_tools", "Retrieval augmented generation", "https://en.wikipedia.org/wiki/Retrieval-augmented_generation"),
    ("learning_tools", "Fine-tuning (deep learning)", "https://en.wikipedia.org/wiki/Fine-tuning_(machine_learning)"),
    ("learning_tools", "Google Colab", "https://en.wikipedia.org/wiki/Google_Colab"),
    ("learning_tools", "Google Colab pricing and limits", "https://colab.google/pricing"),
    ("learning_tools", "Hugging Face", "https://en.wikipedia.org/wiki/Hugging_Face"),
    ("learning_tools", "Hugging Face Transformers", "https://huggingface.co/docs/transformers/index"),
    ("learning_tools", "Hugging Face Spaces", "https://huggingface.co/docs/hub/spaces"),
    ("learning_tools", "Kaggle", "https://en.wikipedia.org/wiki/Kaggle"),
    ("ml_concepts", "Vector database", "https://en.wikipedia.org/wiki/Vector_database"),
    ("ml_concepts", "Foundation model", "https://en.wikipedia.org/wiki/Foundation_model"),
    ("ml_concepts", "Graph neural network", "https://en.wikipedia.org/wiki/Graph_neural_network"),
    ("markets", "Moving average", "https://en.wikipedia.org/wiki/Moving_average"),
    ("markets", "Technical analysis", "https://en.wikipedia.org/wiki/Technical_analysis"),
    ("research_paper", "Attention Is All You Need", "https://arxiv.org/abs/1706.03762"),
)


async def learn_library(database_url: str, *, only: str = "") -> dict[str, Any]:
    """Fetch and learn the curated self-learning library."""
    results: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for category, title, url in LEARNING_LIBRARY:
        if only and only not in category and only not in url:
            continue
        try:
            document = await asyncio.to_thread(docfetch.fetch_document, url)
        except Exception as exc:  # noqa: BLE001 - a single dead link must not stop the run
            failures.append({"url": url, "error": str(exc)[:200]})
            continue
        stored = await rag_module.learn_document(
            database_url,
            title=document["title"] or title,
            text=document["text"],
            url=url,
            category=category,
            source_kind="reference",
            language="en",
            metadata={"purpose": "self_learning", "requested_title": title},
        )
        results.append({"url": url, **stored, "characters": len(document["text"])})
    metrics = {
        "documents_learned": len(results),
        "failed": len(failures),
        "chunks": sum(int(item.get("chunks") or 0) for item in results),
        "embedded_chunks": sum(int(item.get("embedded") or 0) for item in results),
        "pending_owner_review": sum(1 for item in results if item.get("owner_decision") != "confirmed"),
    }
    await rag_module.record_learning_session(
        database_url,
        kind="library_ingestion",
        metrics=metrics,
        notes="Library ingestion of the self-learning references.",
    )
    return {"learned": results, "failures": failures, "metrics": metrics}


async def learn_hermes_reference(database_url: str) -> dict[str, Any]:
    """Ingest the audited Hermes learning architecture as a pending SIRA reference."""
    if not HERMES_LEARNING_REFERENCE.is_file():
        raise FileNotFoundError("Hermes learning reference document is missing.")
    text = HERMES_LEARNING_REFERENCE.read_text(encoding="utf-8")
    stored = await rag_module.learn_document(
        database_url,
        title="Hermes self-learning architecture mapped to BIXO",
        text=text,
        url="bixo-internal://hermes-self-learning-adoption-v1",
        category="agent_self_learning",
        source_kind="internal_reference",
        language="ar",
        metadata={
            "purpose": "self_learning_architecture_reference",
            "upstream_repository": "NousResearch/hermes-agent",
            "upstream_revision": "0284ce17",
            "license": "MIT",
            "source_path": str(HERMES_LEARNING_REFERENCE),
            "owner_review_required": True,
        },
    )
    metrics = {"documents_learned": 1, "chunks": stored.get("chunks", 0),
               "embedded_chunks": stored.get("embedded", 0),
               "owner_decision": stored.get("owner_decision", "pending_review")}
    await rag_module.record_learning_session(
        database_url, kind="hermes_architecture_reference", metrics=metrics,
        notes="Imported the audited Hermes self-learning architecture mapping; pending owner review.",
    )
    return {"reference": str(HERMES_LEARNING_REFERENCE), **stored, "metrics": metrics}


async def learn_url(
    database_url: str,
    url: str,
    *,
    category: str = "general",
    title: str = "",
) -> dict[str, Any]:
    """Learn one document from a URL."""
    document = await asyncio.to_thread(docfetch.fetch_document, url)
    stored = await rag_module.learn_document(
        database_url,
        title=title or document["title"],
        text=document["text"],
        url=url,
        category=category,
        source_kind="reference",
        language="en",
        metadata={"purpose": "manual_learning"},
    )
    metrics = {"documents_learned": 1, "chunks": stored["chunks"], "embedded_chunks": stored["embedded"],
               "pending_owner_review": int(stored.get("owner_decision") != "confirmed")}
    await rag_module.record_learning_session(
        database_url, kind="single_document", metrics=metrics, notes=url[:500]
    )
    return {"learned": [stored], "failures": [], "metrics": metrics}


async def ask(database_url: str, question: str, *, domain: str = "", limit: int = 8) -> dict[str, Any]:
    """Answer a question from what SIRA already learned, with provenance."""
    results = await rag_module.hybrid_search(
        database_url, question, domain=domain or None, limit=limit
    )
    await rag_module.record_learning_session(
        database_url,
        kind="retrieval",
        metrics={"question": question[:200], "hits": len(results)},
        notes="Question answered from stored knowledge.",
    )
    return {"question": question, "hits": len(results), "results": results}


def format_answer(payload: dict[str, Any]) -> str:
    """Format an answer pack for the terminal."""
    lines = [f"سؤال: {payload.get('question', '')}", f"نتائج: {payload.get('hits', 0)}", ""]
    for index, item in enumerate(payload.get("results", []) or [], start=1):
        kind = item.get("kind")
        if kind == "finding":
            lines.append(f"{index}) [استنتاج] {item.get('topic', '')} — ثقة: {item.get('confidence')}")
            lines.append(f"   {str(item.get('statement', ''))[:300]}")
            sources = item.get("source_urls") or []
            if sources:
                lines.append(f"   المصدر: {sources[0]}")
        elif kind == "document_chunk":
            lines.append(f"{index}) [مستند تعلّم] {item.get('title')} — {item.get('category')}")
            lines.append(f"   {str(item.get('text', ''))[:260]}")
            if item.get("url"):
                lines.append(f"   الرابط: {item.get('url')}")
        else:
            lines.append(f"{index}) [ذاكرة] {item.get('title')}")
            lines.append(f"   {str(item.get('text', ''))[:260]}")
        lines.append("")
    return "\n".join(lines)


async def build_corpus(database_url: str, out_path: str = "") -> dict[str, Any]:
    """Build the instruction corpus and report the knowledge quality."""
    stats = await corpus_module.build_instruction_corpus(database_url, out_path=out_path)
    quality = await corpus_module.corpus_quality(database_url)
    return {"corpus": stats, "quality": quality, "out_path": out_path}


async def evaluate(database_url: str, *, limit: int = 20) -> dict[str, Any]:
    """Measure retrieval hit rate over the active knowledge."""
    result = await corpus_module.evaluate_retrieval(database_url, limit=limit)
    metrics = {
        "cases": result["cases"],
        "hits": result["hits"],
        "hit_rate": result["hit_rate"],
    }
    await rag_module.record_learning_session(
        database_url, kind="retrieval_evaluation", metrics=metrics, notes="Hit rate of the RAG layer."
    )
    return result


async def sync_niro(database_url: str) -> dict[str, Any]:
    """Absorb gaps NIRO reported into SIRA knowledge and open coordination tasks.

    NIRO's proposal log is read only. Nothing is written back to NIRO.
    """
    from shared.sira.knowledge import store_finding

    if not NIRO_PROPOSALS.is_file():
        return {"read": 0, "learned": 0, "tasks": [], "note": "no niro proposal log found"}
    learned: list[dict[str, Any]] = []
    tasks: list[int] = []
    read = 0
    for line in NIRO_PROPOSALS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            proposal = json.loads(line)
        except json.JSONDecodeError:
            continue
        read += 1
        source_ref = f"niro-proposal:{proposal.get('submitted_at')}:{str(proposal.get('title'))[:60]}"
        title = str(proposal.get("title") or "مقترح نيرو")
        body = str(proposal.get("body") or "")
        finding_id = await store_finding(
            database_url,
            statement=(
                f"أبلغ نيرو عن فجوة داخلية تحتاج معالجة في المنظومة: {title}. "
                f"الفئة: {proposal.get('category', 'غير محددة')}. تفاصيل الفجوة: {body[:1200]}"
            ),
            domain="niro_gaps",
            confidence="provisional",
            evidence=[f"سجل مقترحات نيرو بتاريخ {proposal.get('submitted_at', 'غير معروف')}"],
            source_urls=[],
            publishers=["niro"],
            topic=f"niro_gap_{str(title).casefold().replace(' ', '_')[:60]}",
            metadata={
                "kind": "internal_gap",
                "source_agent": "niro",
                "proposal_category": proposal.get("category", ""),
                "proposal_status": proposal.get("status", ""),
                "owner_scope": "internal_platform",
            },
        )
        task_id = await rag_module.record_task(
            database_url,
            title=(f"معالجة فجوة داخلية: {title}")[:300],
            detail=body[:4000],
            source="niro",
            source_ref=source_ref,
            finding_id=finding_id,
            assigned_to="basillio",
            metadata={"proposal_category": proposal.get("category", "")},
        )
        tasks.append(task_id)
        learned.append({"finding_id": finding_id, "task_id": task_id, "title": title})
    metrics = {"proposals_read": read, "findings_created": len(learned), "tasks_created": len(tasks)}
    await rag_module.record_learning_session(
        database_url, kind="niro_gap_ingestion", metrics=metrics, notes="NIRO gaps absorbed into SIRA knowledge."
    )
    return {"read": read, "learned": learned, "tasks": tasks, "metrics": metrics}


async def list_sira_tasks(database_url: str, *, status: str = "") -> list[dict[str, Any]]:
    return await rag_module.list_tasks(database_url, status=status)


