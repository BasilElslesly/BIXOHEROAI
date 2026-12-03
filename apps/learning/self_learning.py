"""BIXO self-learning engine (owner-scheduled knowledge ingestion).

Consumes:
1. The agent learning queue: data/learning/queue.jsonl (pending items from BIXO
   tool ``queue_learning_topic``).
2. The topic curriculum: apps/learning/topics.json (Wikipedia REST summaries).

For each item it fetches a verified public source, records full metadata
(source name, URL, license, fetched date, confidence=provisional), and ingests
into the shared knowledge base through the orchestrator's owner-token API.
Nothing here claims model training. Raw HTTP only; no scraping beyond the
documented endpoints.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit, unquote

import httpx

ROOT = Path("/home/basil/BIXOHEROAI")
sys.path.insert(0, str(ROOT / "core/agent-orchestrator"))

from app.learning_tools import (
    ALLOWED_TOPICS,
    TOPIC_AGENT_MAP,
    TOPIC_LEARNING_OBJECTIVES,
    queue_file_path,
    read_pending_items,
)

logging.basicConfig(level=os.getenv("LEARNING_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("bixoheroai.learning")

ORCHESTRATOR_URL = os.getenv("BIXOHEROAI_ORCHESTRATOR_URL", "http://127.0.0.1:8034").rstrip("/")
OWNER_TOKEN = os.getenv("BIXOHEROAI_OWNER_API_TOKEN", "")
TOPICS_FILE = Path(os.getenv("BIXOHEROAI_LEARNING_TOPICS_FILE", str(ROOT / "apps/learning/topics.json")))
STATE_DIR = ROOT / "data/learning"
STATE_FILE = STATE_DIR / "state.jsonl"
LAST_RUN_FILE = STATE_DIR / "last_run.json"
WIKI_SUMMARY = "https://{lang}.wikipedia.org/api/rest_v1/page/summary/{title}"
USER_AGENT = "BIXOHeroAI-Learning/0.1 (local; contact: owner)"
DEFAULT_LIMIT = 3


def load_topics(path: Path = TOPICS_FILE) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    topics = []
    for topic in data.get("topics", []):
        if topic.get("key") not in ALLOWED_TOPICS:
            continue
        topics.append(topic)
    return topics


def state_key(source_url: str) -> str:
    return hashlib.sha256(source_url.encode()).hexdigest()[:24]


def normalize_source_url(url: str) -> str:
    """Normalize Wikipedia URL variants before checking the processed-source ledger."""
    try:
        parsed = urlsplit(url.strip())
        path = quote(unquote(parsed.path), safe="/@:+-._~!$&'()*+,;=")
        return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), path, parsed.query, ""))
    except ValueError:
        return url.strip()


def load_processed_urls() -> set[str]:
    if not STATE_FILE.is_file():
        return set()
    processed = set()
    for line in STATE_FILE.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        for key in ("url", "canonical_url", "request_url"):
            value = record.get(key)
            if value:
                processed.add(normalize_source_url(str(value)))
    return processed


def load_unresolved_counts() -> dict[str, int]:
    if not STATE_FILE.is_file():
        return {}
    counts: dict[str, int] = {}
    for line in STATE_FILE.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("kind") == "queue" and record.get("status") == "unresolved":
            key = record.get("requested_at", "")
            if key:
                counts[key] = counts.get(key, 0) + 1
    return counts


def append_state(record: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(STATE_FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def build_candidates(topics: list[dict], processed_urls: set[str], unresolved_counts: dict[str, int] | None = None) -> list[dict]:
    """Owner-queue items first; already-processed curriculum items are dropped."""
    queue: list[dict] = []
    curriculum: list[dict] = []
    for topic in topics:
        for article in topic.get("articles", []):
            url = WIKI_SUMMARY.format(lang=article["lang"], title=quote(article["title"], safe=""))
            canonical_url = f"https://{article['lang']}.wikipedia.org/wiki/{quote(article['title'].replace(' ', '_'), safe='')}"
            if normalize_source_url(url) in processed_urls or normalize_source_url(canonical_url) in processed_urls:
                continue
            curriculum.append({
                "kind": "wiki",
                "topic": topic["key"],
                "topic_label": topic.get("label", ALLOWED_TOPICS[topic["key"]]),
                "lang": article["lang"],
                "title": article["title"],
                "url": url,
                "canonical_url": canonical_url,
                "note": "",
                "assigned_agent": topic.get("assigned_agent") or TOPIC_AGENT_MAP.get(topic["key"], "sira"),
                "learning_objective": TOPIC_LEARNING_OBJECTIVES.get(topic["key"], "تعلم متقدم وتطبيق عملي"),
                "learning_track": "advanced_practical_project_based",
            })
    for item in read_pending_items():
        # Give an unresolvable queue item at most 2 attempts before parking it.
        item_key = item.get("requested_at", "")
        if unresolved_counts and item_key and unresolved_counts.get(item_key, 0) >= 2:
            continue
        queue.append({
            "kind": "queue",
            "topic": item.get("topic", "ai"),
            "topic_label": item.get("topic_label", ""),
            "note": item.get("note", ""),
            "title": item.get("note", item.get("topic", "")),
            "url": "",
            "requested_at": item.get("requested_at", ""),
            "assigned_agent": item.get("assigned_agent") or TOPIC_AGENT_MAP.get(item.get("topic", ""), "sira"),
            "learning_objective": item.get("learning_objective", TOPIC_LEARNING_OBJECTIVES.get(item.get("topic", ""), "تعلم متقدم وتطبيق عملي")),
            "learning_track": item.get("learning_track", "advanced_practical_project_based"),
        })
    return queue + curriculum


def fetch_wiki_summary(client: httpx.Client, url: str) -> dict | None:
    try:
        response = client.get(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, json.JSONDecodeError) as exc:
        log.warning("Wikipedia fetch failed %s (%s)", url, type(exc).__name__)
        return None


def resolve_queue_item(client: httpx.Client, item: dict) -> dict | None:
    """Queue items are free-form; resolve them to a Wikipedia article by title search."""
    query = (item.get("note") or item.get("title") or "").strip()
    if not query:
        return None
    lang = "ar" if any("\u0600" <= ch <= "\u06FF" for ch in query) else "en"
    try:
        response = client.get(
            f"https://{lang}.wikipedia.org/w/rest.php/v1/search/title",
            params={"q": query, "limit": 1},
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        response.raise_for_status()
        pages = response.json().get("pages", [])
        if not pages:
            return None
        title = pages[0].get("key") or pages[0].get("title", "")
        if not title:
            return None
        from urllib.parse import quote, urlsplit, urlunsplit, unquote

        url = WIKI_SUMMARY.format(lang=lang, title=quote(title, safe=""))
        return fetch_wiki_summary(client, url)
    except (httpx.HTTPError, json.JSONDecodeError) as exc:
        log.warning("Queue resolution failed for %r (%s)", query, type(exc).__name__)
        return None


def ingest_item(client: httpx.Client, item: dict, payload: dict, dry_run: bool) -> bool:
    content = (payload.get("extract") or "").strip()
    if not content:
        return False
    title = payload.get("title") or item.get("title", "معلومة")
    source_url = payload.get("content_urls", {}).get("desktop", {}).get("page") or item.get("url", "")
    document = (
        f"{title}\n\n{content}\n\n"
        f"المصدر: {source_url}\n"
        f"الرخصة: CC BY-SA 3.0 (Wikipedia)\n"
        f"تاريخ الجلب: {datetime.now(UTC).isoformat()}\n"
        f"الموضوع: {item.get('topic_label') or item.get('topic', '')}\n"
        f"مسار التعلم: {item.get('learning_track', 'advanced_practical_project_based')}\n"
        f"الوكيل المختص: {item.get('assigned_agent', 'sira')}\n"
        f"هدف التعلم: {item.get('learning_objective', '')}\n"
        + (f"ملاحظة المالك: {item['note']}\n" if item.get("note") else "")
    )
    if dry_run:
        log.info("[dry-run] كان هيترجع لقاعدة المعرفة: %s", title)
        return True
    if not OWNER_TOKEN:
        log.error("BIXOHEROAI_OWNER_API_TOKEN missing; cannot ingest.")
        return False
    try:
        response = client.post(
            f"{ORCHESTRATOR_URL}/v1/knowledge/ingest",
            headers={"X-BIXOHEROAI-Owner-Token": OWNER_TOKEN},
            json={
                "title": f"[تعلم] {item.get('topic_label', item.get('topic', 'عام'))}: {title}",
                "content": document,
                "source": source_url,
                "metadata": {
                    "topic": item.get("topic", ""),
                    "license": "CC BY-SA 3.0",
                    "confidence": "provisional",
                    "source_name": "Wikipedia REST",
                    "fetched_at": datetime.now(UTC).isoformat(),
                    "requested_by": item.get("kind", "wiki"),
                    "source_agent": "sira",
                    "assigned_agent": item.get("assigned_agent", "sira"),
                    "learning_objective": item.get("learning_objective", ""),
                    "governed_by": "basillio",
                    "learning_track": item.get("learning_track", "advanced_practical_project_based"),
                    "owner_scope": "basil_memories_shared_owner",
                },
            },
            timeout=60,
        )
        response.raise_for_status()
        # Store a lifecycle/progress event separately from the knowledge chunks.
        # The source material itself remains indexed exactly once as knowledge.
        learning_digest = hashlib.sha256(source_url.encode("utf-8")).hexdigest()
        progress = client.post(
            f"{ORCHESTRATOR_URL}/v1/memory",
            headers={"X-BIXOHEROAI-Owner-Token": OWNER_TOKEN},
            json={
                "memory_type": "learning",
                "title": f"Learning completed: {title}",
                "content": f"تم التحقق من المصدر وفهرسة محتواه في قاعدة المعرفة المشتركة.\nالموضوع: {item.get('topic_label') or item.get('topic', '')}\nالمصدر: {source_url}",
                "source_label": "BIXO self-learning pipeline",
                "confidence": "provisional",
                "metadata": {
                    "source": "self_learning_pipeline",
                    "source_id": f"learning-complete:{learning_digest}",
                    "topic": item.get("topic", ""),
                    "assigned_agent": item.get("assigned_agent", "sira"),
                    "learning_objective": item.get("learning_objective", ""),
                    "source_agent": "sira",
                    "governed_by": "basillio",
                    "learning_track": item.get("learning_track", "advanced_practical_project_based"),
                    "status": "indexed",
                    "learning_stage": "knowledge_searchable",
                    "knowledge_source_url": source_url,
                    "recorded_at": datetime.now(UTC).isoformat(),
                },
            },
            timeout=30,
        )
        progress.raise_for_status()
        return True
    except (httpx.HTTPError, ValueError) as exc:
        log.error("Ingest failed for %s (%s)", title, type(exc).__name__)
        return False


def collect_sira_knowledge(client: httpx.Client, limit_per_query: int = 6) -> dict:
    """Trigger SIRA's owner-authenticated research and shared-knowledge indexing."""
    if not OWNER_TOKEN:
        return {"status": "skipped", "reason": "owner_token_missing"}
    try:
        response = client.post(
            f"{ORCHESTRATOR_URL}/v1/sira/collect",
            headers={"X-BIXOHEROAI-Owner-Token": OWNER_TOKEN},
            json={"limit_per_query": max(3, min(int(limit_per_query), 20))},
            timeout=180,
        )
        response.raise_for_status()
        payload = response.json()
        return {"status": payload.get("status", "unknown"), **(payload.get("result") or {})}
    except (httpx.HTTPError, ValueError) as exc:
        log.error("SIRA research collection failed (%s)", type(exc).__name__)
        return {"status": "failed", "error": type(exc).__name__}


def run(limit: int = DEFAULT_LIMIT, dry_run: bool = False) -> dict:
    processed_urls = load_processed_urls()
    unresolved_counts = load_unresolved_counts()
    topics = load_topics()
    candidates = build_candidates(topics, processed_urls, unresolved_counts)
    results = {"attempted": 0, "ingested": 0, "would_ingest": 0, "failed": 0, "skipped_duplicates": 0, "items": []}

    with httpx.Client(timeout=30) as client:
        for item in candidates[: max(1, limit)]:
            results["attempted"] += 1
            if item["kind"] == "wiki":
                payload = fetch_wiki_summary(client, item["url"])
                if payload is None or payload.get("type") == "disambiguation":
                    results["failed"] += 1
                    results["items"].append({"title": item["title"], "status": "fetch_failed"})
                    continue
                source_url = payload.get("content_urls", {}).get("desktop", {}).get("page", item["url"])
            else:
                payload = resolve_queue_item(client, item)
                if payload is None:
                    results["failed"] += 1
                    results["items"].append({"title": item.get("note", ""), "status": "unresolved"})
                    append_state({
                        "kind": "queue",
                        "requested_at": item.get("requested_at", ""),
                        "topic": item.get("topic", ""),
                        "note": item.get("note", ""),
                        "status": "unresolved",
                        "at": datetime.now(UTC).isoformat(),
                    })
                    continue
                source_url = payload.get("content_urls", {}).get("desktop", {}).get("page", "")

            if not source_url:
                results["failed"] += 1
                results["items"].append({"title": payload.get("title", ""), "status": "no_source_url"})
                continue
            if (normalize_source_url(source_url) in processed_urls
                    or normalize_source_url(item.get("url", "")) in processed_urls
                    or normalize_source_url(item.get("canonical_url", "")) in processed_urls):
                results["skipped_duplicates"] = results.get("skipped_duplicates", 0) + 1
                results["items"].append({"title": payload.get("title", ""), "status": "already_processed"})
                if item["kind"] == "queue":
                    from app.learning_tools import mark_items_processed
                    key = json.dumps(
                        {
                            "requested_at": item.get("requested_at", ""),
                            "topic": item.get("topic", ""),
                            "note": item.get("note", ""),
                        },
                        sort_keys=True,
                    )
                    mark_items_processed({key})
                continue
            if ingest_item(client, item, payload, dry_run):
                if dry_run:
                    results["would_ingest"] += 1
                    results["items"].append({"title": payload.get("title", ""), "url": source_url, "status": "would_ingest"})
                    continue
                results["ingested"] += 1
                results["items"].append({"title": payload.get("title", ""), "url": source_url, "status": "ingested"})
                append_state({
                    "url": source_url,
                    "canonical_url": source_url,
                    "request_url": item.get("url", ""),
                    "topic": item.get("topic", ""),
                    "title": payload.get("title", ""),
                    "processed_at": datetime.now(UTC).isoformat(),
                })
                processed_urls.add(normalize_source_url(source_url))
                if item.get("url"):
                    processed_urls.add(normalize_source_url(item["url"]))
                if item["kind"] == "queue":
                    from app.learning_tools import mark_items_processed

                    key = json.dumps(
                        {
                            "requested_at": item.get("requested_at", ""),
                            "topic": item.get("topic", ""),
                            "note": item.get("note", ""),
                        },
                        sort_keys=True,
                    )
                    mark_items_processed({key})
            else:
                results["failed"] += 1

        # Refresh SIRA's research and source-backed knowledge before the morning report.
        if dry_run:
            results["sira_collection"] = {"status": "skipped", "reason": "dry_run"}
        else:
            results["sira_collection"] = collect_sira_knowledge(client, limit_per_query=6)

    if not dry_run:
        STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        LAST_RUN_FILE.write_text(
            json.dumps({"finished_at": datetime.now(UTC).isoformat(), **results}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    log.info(
        "Learning run finished: attempted=%d ingested=%d failed=%d dry_run=%s",
        results["attempted"], results["ingested"], results["failed"], dry_run,
    )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="BIXO self-learning knowledge ingestion")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not TOPICS_FILE.is_file():
        log.error("Topics file missing: %s", TOPICS_FILE)
        return 1
    if not queue_file_path().parent.exists():
        queue_file_path().parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    run(limit=args.limit, dry_run=args.dry_run)
    # Failures are logged and recorded in last_run.json; the timer must keep scheduling.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
