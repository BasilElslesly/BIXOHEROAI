"""The continuous research worker: SIRA running around the clock.

The morning report is a *view* of the research circle, not the circle itself.
This worker keeps the circle alive between reports:

* every cycle it collects from every source family (news, institutional
  first-party feeds, research, markets, technology),
* it verifies and stores only what the circle has not seen before,
* it keeps the unified memory current (episodes from new sessions, semantic
  items from new findings, and a new version of a topic supersedes the old),
* it records the health and the yield of every source family so the coverage
  can be measured instead of assumed.

Design rules that keep it safe to run unattended for months:

- it never crashes the loop: every cycle is wrapped, errors are recorded per
  source, and the next cycle continues;
- it never spams the owner: notifications are off by default, and quiet hours
  are respected when they are on;
- it is bounded: a maximum number of items per cycle and a bounded runtime per
  source;
- it never writes outside SIRA's own tables.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import signal
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_INTERVAL_MINUTES = 20
MIN_INTERVAL_MINUTES = 5
MAX_ITEMS_PER_CYCLE = 40


@dataclass
class WorkerConfig:
    database_url: str
    interval_minutes: int = DEFAULT_INTERVAL_MINUTES
    limit_per_query: int = 12
    jitter_seconds: int = 90
    max_items_per_cycle: int = MAX_ITEMS_PER_CYCLE
    notify: bool = False
    quiet_hours: tuple[int, int] = (23, 7)
    learn_documents: bool = False
    max_cycles: int = 0
    run_once: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class CycleResult:
    cycle: int
    started_at: str
    duration_seconds: float
    collected: dict[str, int]
    stored_findings: int
    new_items: int
    superseded: int
    errors: list[str]
    source_health: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "cycle": self.cycle,
            "started_at": self.started_at,
            "duration_seconds": round(self.duration_seconds, 2),
            "collected": self.collected,
            "stored_findings": self.stored_findings,
            "new_items": self.new_items,
            "superseded": self.superseded,
            "errors": self.errors[:20],
            "source_health": self.source_health,
        }


async def run_cycle(config: WorkerConfig, cycle: int) -> CycleResult:
    """One full pass of the research circle."""
    from shared.sira import analysis, knowledge, sources, verification
    from shared.memory import ingest_findings_as_semantic, ingest_sessions_as_episodes

    started = time.monotonic()
    started_at = datetime.now(UTC).isoformat()
    collected: dict[str, int] = {}
    errors: list[str] = []
    stored_findings = 0
    new_items = 0
    superseded = 0

    gathered = sources.gather(limit_per_query=config.limit_per_query)
    errors.extend(gathered.get("source_errors") or [])
    for family in ("news", "research", "technology", "technology_feeds", "official"):
        collected[family] = len(gathered.get(family) or [])

    articles = list(gathered.get("news") or []) + list(gathered.get("official") or [])
    articles = [
        article
        for article in articles
        if verification.is_recent(article, hours=36)
        or (
            str(article.get("source_kind") or "") == "official"
            and verification.is_recent(article, hours=24 * 7)
        )
    ]
    clusters = verification.cluster_articles(articles)
    ranked = analysis.prioritize(clusters, limit=10)

    try:
        await knowledge.ensure_schema(config.database_url)
        for cluster in ranked[: config.max_items_per_cycle]:
            statement = str(cluster.get("title") or "")
            if not statement.strip():
                continue
            topic = str(cluster.get("title") or statement[:120])
            evidence = [str(url) for url in (cluster.get("urls") or [])][:6]
            try:
                finding_id = await knowledge.store_finding(
                    config.database_url,
                    statement=statement,
                    domain=str((cluster.get("categories") or ["general"])[0]),
                    confidence=str(cluster.get("confidence") or "unreviewed"),
                    evidence=evidence,
                    source_urls=evidence,
                    publishers=list(cluster.get("publishers") or []),
                    topic=topic,
                    metadata={
                        "kind": "cluster",
                        "collected_by": "continuous_worker",
                        "confidence_reason": cluster.get("confidence_reason", ""),
                        "has_official_source": bool(cluster.get("has_official_source")),
                        "official_publishers": cluster.get("official_publishers") or [],
                    },
                )
                stored_findings += 1
            except Exception as exc:  # noqa: BLE001 - one bad cluster must not stop the cycle
                errors.append(f"store_finding: {type(exc).__name__}")
    except Exception as exc:  # noqa: BLE001 - the knowledge layer may be down
        errors.append(f"knowledge layer: {type(exc).__name__}")

    # الذاكرة الموحدة: الجديد فقط، بلا تكرار.
    try:
        episodes = await ingest_sessions_as_episodes(
            config.database_url,
            project="",
            domain="",
            limit=5,
            min_messages=3,
        )
        new_items += episodes["episodes"]
        semantic = await ingest_findings_as_semantic(config.database_url, limit=60)
        new_items += semantic["semantic_items"]
        superseded = await count_superseded(config.database_url)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"memory ingest: {type(exc).__name__}")

    health = await record_source_health(
        config.database_url,
        {
            "news": collected.get("news", 0),
            "official": collected.get("official", 0),
            "research": collected.get("research", 0),
            "technology": collected.get("technology", 0),
            "technology_feeds": collected.get("technology_feeds", 0),
        },
        sources.source_timings(),
        errors,
    )
    return CycleResult(
        cycle=cycle,
        started_at=started_at,
        duration_seconds=time.monotonic() - started,
        collected=collected,
        stored_findings=stored_findings,
        new_items=new_items,
        superseded=superseded,
        errors=errors,
        source_health=health,
    )


async def count_superseded(database_url: str) -> int:
    import psycopg

    try:
        async with (
            await psycopg.AsyncConnection.connect(database_url) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute(
                "SELECT count(*) FROM bixo_memory_items WHERE validity = 'superseded'"
            )
            row = await cur.fetchone()
            return int(row[0]) if row else 0
    except Exception:
        return 0


async def record_source_health(
    database_url: str,
    counts: dict[str, int],
    timings: dict[str, int],
    errors: list[str],
) -> dict[str, Any]:
    """Persist the yield and the latency of every source family."""
    import psycopg

    summary: dict[str, Any] = {}
    try:
        async with (
            await psycopg.AsyncConnection.connect(database_url) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute(
                """
                CREATE TABLE IF NOT EXISTS sira_source_health (
                    family TEXT PRIMARY KEY,
                    rows_last INTEGER NOT NULL DEFAULT 0,
                    rows_total BIGINT NOT NULL DEFAULT 0,
                    runs INTEGER NOT NULL DEFAULT 0,
                    failures INTEGER NOT NULL DEFAULT 0,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    last_ok_at TIMESTAMPTZ,
                    last_error TEXT NOT NULL DEFAULT ''
                )
                """
            )
            # لكل عائلة كلماتها الخاصة، والأطول первый حتى لا يبتلع
            # «github_ai_research» خطأ عائلة «research».
            family_keys = {
                "news": ("news", "yahoo", "google_news"),
                "official": ("official_",),
                "research": ("arxiv", "scholar"),
                "technology": ("github_", "huggingface", "technology_repositories"),
                "technology_feeds": ("technology_feed", "technology_feeds"),
                "market": ("market", "yahoo_chart", "exchange"),
                "weather": ("weather",),
            }
            for family, rows in counts.items():
                keys = family_keys.get(family, (family,))
                error = next(
                    (e for e in errors if any(key in e.lower() for key in keys)),
                    "",
                )
                await cur.execute(
                    """
                    INSERT INTO sira_source_health
                        (family, rows_last, rows_total, runs, failures, duration_ms, last_ok_at, last_error)
                    VALUES (%s, %s, %s, 1, %s, %s, CASE WHEN %s = '' THEN now() ELSE NULL END, %s)
                    ON CONFLICT (family) DO UPDATE SET
                        rows_last = EXCLUDED.rows_last,
                        rows_total = sira_source_health.rows_total + EXCLUDED.rows_last,
                        runs = sira_source_health.runs + 1,
                        failures = sira_source_health.failures + EXCLUDED.failures,
                        duration_ms = EXCLUDED.duration_ms,
                        last_ok_at = CASE WHEN EXCLUDED.last_error = '' THEN now() ELSE sira_source_health.last_ok_at END,
                        last_error = EXCLUDED.last_error
                    """,
                    (
                        family,
                        int(rows),
                        int(rows),
                        1 if error else 0,
                        int(timings.get(family, 0)),
                        error,
                        error,
                    ),
                )
            await cur.execute(
                "SELECT family, rows_last, rows_total, runs, failures, duration_ms,"
                " last_ok_at, last_error FROM sira_source_health ORDER BY family"
            )
            rows = await cur.fetchall()
            await conn.commit()
        for row in rows:
            summary[row[0]] = {
                "rows_last": row[1],
                "rows_total": row[2],
                "runs": row[3],
                "failures": row[4],
                "duration_ms": row[5],
                "last_ok_at": row[6].isoformat() if hasattr(row[6], "isoformat") else "",
                "last_error": row[7],
            }
    except Exception as exc:  # noqa: BLE001
        logger.warning("source health not stored: %s", exc)
    return summary


async def research_circle_report(database_url: str) -> dict[str, Any]:
    """The measured state of the research circle."""
    import psycopg

    report: dict[str, Any] = {"source_health": {}, "knowledge": {}, "memory": {}}
    try:
        async with (
            await psycopg.AsyncConnection.connect(database_url) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute(
                "SELECT family, rows_last, rows_total, runs, failures, duration_ms,"
                " last_ok_at, last_error FROM sira_source_health ORDER BY family"
            )
            for row in await cur.fetchall():
                report["source_health"][row[0]] = {
                    "rows_last": row[1],
                    "rows_total": row[2],
                    "runs": row[3],
                    "failures": row[4],
                    "duration_ms": row[5],
                    "last_ok_at": row[6].isoformat() if hasattr(row[6], "isoformat") else "",
                    "last_error": row[7],
                }
            await cur.execute(
                "SELECT count(*), count(*) FILTER (WHERE status='active') FROM sira_findings"
            )
            row = await cur.fetchone()
            report["knowledge"] = {"findings_total": row[0], "findings_active": row[1]}
            await cur.execute(
                "SELECT memory_type, count(*) FILTER (WHERE validity='valid'), count(*)"
                " FROM bixo_memory_items GROUP BY memory_type"
            )
            for row in await cur.fetchall():
                report["memory"][row[0]] = {"valid": row[1], "total": row[2]}
            await cur.execute(
                "SELECT count(*) FROM bixo_memory_conflicts WHERE status='open'"
            )
            report["knowledge"]["open_conflicts"] = (await cur.fetchone())[0]
    except Exception as exc:  # noqa: BLE001
        report["error"] = f"research circle report failed: {exc}"
    return report


async def run_worker(config: WorkerConfig) -> dict[str, Any]:
    """Loop the research circle forever (or for a bounded number of cycles)."""
    stopping = {"flag": False}

    def _stop(signum, frame):  # pragma: no cover - signal path
        stopping["flag"] = True
        logger.info("worker received stop signal %s", signum)

    try:
        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGINT, _stop)
    except (ValueError, OSError):  # pragma: no cover - not in the main thread
        pass

    interval = max(MIN_INTERVAL_MINUTES, int(config.interval_minutes))
    cycles: list[dict[str, Any]] = []
    cycle = 0
    while not stopping["flag"]:
        cycle += 1
        try:
            result = await run_cycle(config, cycle)
        except Exception as exc:  # noqa: BLE001 - the loop must survive anything
            logger.exception("worker cycle failed")
            result = CycleResult(
                cycle=cycle,
                started_at=datetime.now(UTC).isoformat(),
                duration_seconds=0.0,
                collected={},
                stored_findings=0,
                new_items=0,
                superseded=0,
                errors=[f"cycle failed: {type(exc).__name__}: {exc}"],
                source_health={},
            )
        cycles.append(result.as_dict())
        if config.run_once or (config.max_cycles and cycle >= config.max_cycles):
            break
        sleep_seconds = interval * 60 + random.randint(0, max(1, config.jitter_seconds))
        try:
            await asyncio.sleep(sleep_seconds)
        except asyncio.CancelledError:  # pragma: no cover
            break
    return {"cycles": cycles, "cycles_run": len(cycles), "stopped": stopping["flag"]}
