"""Profile-aware ingestion: feed each project from its own sources.

The general seeding that existed before fed every project from everything.
The owner ruled for per-project feeding plus a shared general layer, so this
module reads the profiles in ``shared/memory/profiles.py`` and pulls only the
sources each project declares.

Every source kind reports what it produced and what it could not produce.
Sources that do not exist yet stay declared gaps: they are never estimated and
never silently skipped.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]


async def _ingest_sessions(
    database_url: str, project: str, limit: int, *, query: str = ""
) -> dict[str, Any]:
    """Bring the past sessions of this project in as episodic context.

    The query decides relevance: without it every project would inherit
    whichever sessions happened to be the most recent ones.
    """
    from shared.memory.ingest import ingest_sessions_as_episodes

    result = await ingest_sessions_as_episodes(
        database_url, project=project, limit=limit, min_messages=3, query=query
    )
    return {
        "source": "sessions",
        "created": result.get("episodes", 0),
        "query": query or "(الأحدث)",
    }


async def _ingest_findings(
    database_url: str, project: str, domains: tuple[str, ...], limit: int
) -> dict[str, Any]:
    """Ingest findings of several domains, each tagged with its domain."""
    import psycopg

    from shared.memory.store import write_item

    if not domains:
        return {"source": "sira_findings", "created": 0, "note": "لا مجالات محددة"}
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """SELECT id, domain, statement, confidence, source_urls, publishers, observed_at
               FROM sira_findings
               WHERE status = 'active' AND confidence <> 'unreviewed'
                 AND domain = ANY(%s)
               ORDER BY observed_at DESC LIMIT %s""",
            (list(domains), max(1, min(int(limit), 400))),
        )
        rows = await cur.fetchall()

    created = 0
    for row in rows:
        domain = str(row[1])
        statement = str(row[2] or "").strip()
        if not statement:
            continue
        try:
            await write_item(
                database_url,
                memory_type="semantic",
                content=statement,
                topic=f"{project}:{domain}",
                project=project,
                domain=domain,
                confidence="verified" if str(row[3]) == "verified" else "provisional",
                source_ref=f"sira_finding:{row[0]}",
                source_urls=list(row[4] or []),
                publisher=", ".join(str(p) for p in (row[5] or [])[:3]),
                observed_at=str(row[6] or "") or None,
                tags=["sira_finding", domain, project],
            )
            created += 1
        except Exception:  # noqa: BLE001 - one bad row must not stop the feed
            continue
    return {"source": "sira_findings", "created": created, "domains": list(domains)}


_ADR_HEADING = re.compile(r"^##\s+(ADR-\d+)\s+[—-]\s*(.+)$", re.M)


async def _ingest_bixo_memories(
    database_url: str, project: str, limit: int
) -> dict[str, Any]:
    """Read the confirmed knowledge mirror (where FINO's findings live today)."""
    import psycopg

    from shared.memory.store import write_item

    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """SELECT id, title, content, memory_type, metadata, created_at
               FROM bixo_memories
               WHERE memory_type = 'knowledge'
               ORDER BY id DESC LIMIT %s""",
            (max(1, min(int(limit), 300)),),
        )
        rows = await cur.fetchall()

    created = 0
    for row in rows:
        content = str(row[2] or "").strip()
        if not content:
            continue
        metadata = row[4] if isinstance(row[4], dict) else {}
        source_urls = metadata.get("source_urls") or []
        if isinstance(source_urls, str):
            source_urls = [source_urls]
        try:
            await write_item(
                database_url,
                memory_type="semantic",
                content=content,
                topic=f"{project}:knowledge:{row[0]}",
                title=str(row[1] or "")[:200],
                project=project,
                domain=str(metadata.get("domain") or "knowledge"),
                confidence="verified",
                source_ref=f"bixo_memory:{row[0]}",
                source_urls=[str(url) for url in source_urls if url],
                publisher=str(metadata.get("publisher") or ""),
                observed_at=str(row[5] or "") or None,
                tags=["bixo_memory", project],
            )
            created += 1
        except Exception:  # noqa: BLE001
            continue
    return {"source": "bixo_memories", "created": created}


async def _ingest_decision_log(
    database_url: str, project: str, paths: tuple[str, ...], limit: int
) -> dict[str, Any]:
    """Turn each recorded decision into a semantic item for the project."""
    import psycopg

    from shared.memory.store import write_item

    created = 0
    missing: list[str] = []
    for relative in paths:
        path = REPO_ROOT / relative
        if not path.is_file():
            missing.append(relative)
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        matches = list(_ADR_HEADING.finditer(text))
        for index, match in enumerate(matches[: max(1, int(limit))]):
            number = match.group(1)
            title = match.group(2).strip()
            start = match.end()
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            body = text[start:end].strip()
            summary = body[:1200]
            try:
                await write_item(
                    database_url,
                    memory_type="semantic",
                    content=f"{number} — {title}\n{summary}",
                    topic=f"{project}:decision:{number}",
                    title=title[:200],
                    project=project,
                    domain="decision",
                    confidence="verified",
                    source_ref=f"decision_log:{number}",
                    source_urls=[],
                    publisher="قرارات المشروع",
                    tags=["decision", project, number],
                )
                created += 1
            except Exception:  # noqa: BLE001
                continue
    return {"source": "decision_log", "created": created, "missing_files": missing}


async def _ingest_change_requests(
    database_url: str, project: str, paths: tuple[str, ...], limit: int
) -> dict[str, Any]:
    """Turn the change/gap registry into episodic items for the project."""
    from shared.memory.store import write_item

    created = 0
    missing: list[str] = []
    for relative in paths:
        path = REPO_ROOT / relative
        if not path.is_file():
            missing.append(relative)
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines()[-max(1, int(limit)):]:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            summary = record.get("summary") or record.get("title") or ""
            if not summary:
                continue
            kind = str(record.get("kind") or record.get("type") or "change")
            try:
                await write_item(
                    database_url,
                    memory_type="episodic",
                    content=f"{kind}: {summary}",
                    topic=f"{project}:change:{record.get('id') or summary[:60]}",
                    project=project,
                    domain="development",
                    confidence="verified",
                    source_ref=f"change_request:{record.get('id') or summary[:40]}",
                    tags=["change_request", kind, project],
                )
                created += 1
            except Exception:  # noqa: BLE001
                continue
    return {"source": "change_requests", "created": created, "missing_files": missing}


async def _ingest_reference_data(
    database_url: str, project: str, limit: int
) -> dict[str, Any]:
    """Read the repo-resident reference corpora (already curated, not duplicated)."""
    import psycopg

    from shared.memory.store import write_item

    directory = REPO_ROOT / "shared" / "sira" / "reference_data"
    if not directory.is_dir():
        return {"source": "reference_data", "created": 0, "note": "لا مجلد مراجع"}
    files = sorted(directory.glob("*.json"))
    created = 0
    for path in files[:6]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        records = payload if isinstance(payload, list) else payload.get("findings") or payload.get("items") or []
        for record in records[: max(1, int(limit) // max(1, len(files)))]:
            if not isinstance(record, dict):
                continue
            statement = str(record.get("statement") or record.get("claim") or record.get("title") or "").strip()
            if not statement:
                continue
            try:
                await write_item(
                    database_url,
                    memory_type="semantic",
                    content=statement,
                    topic=f"{project}:reference:{path.stem}",
                    project=project,
                    domain=str(record.get("domain") or "reference"),
                    confidence=str(record.get("confidence") or "provisional"),
                    source_ref=f"reference_data:{path.stem}",
                    source_urls=[str(url) for url in (record.get("source_urls") or []) if url],
                    publisher=str(record.get("publisher") or ""),
                    tags=["reference_data", project],
                )
                created += 1
            except Exception:  # noqa: BLE001
                continue
    return {"source": "reference_data", "created": created, "files": [f.name for f in files]}


async def ingest_project_profile(
    database_url: str,
    project: str,
    *,
    limit_per_source: int = 0,
) -> dict[str, Any]:
    """Feed one project from its declared sources."""
    from shared.memory.profiles import profile
    from shared.memory.schema import ensure_schema

    target = profile(project)
    if target is None:
        return {"error": f"لا يوجد ملف معرفة للمشروع: {project}"}
    await ensure_schema(database_url)

    results: list[dict[str, Any]] = []
    total = 0
    for source in target.available_sources():
        limit = limit_per_source or source.limit
        try:
            if source.kind == "sessions":
                outcome = await _ingest_sessions(
                    database_url, project, limit,
                    query=getattr(target, "session_query", "") or "",
                )
            elif source.kind == "sira_findings":
                outcome = await _ingest_findings(database_url, project, source.domains, limit)
            elif source.kind == "bixo_memories":
                outcome = await _ingest_bixo_memories(database_url, project, limit)
            elif source.kind == "decision_log":
                outcome = await _ingest_decision_log(database_url, project, source.paths, limit)
            elif source.kind == "change_requests":
                outcome = await _ingest_change_requests(database_url, project, source.paths, limit)
            elif source.kind == "reference_data":
                outcome = await _ingest_reference_data(database_url, project, limit)
            else:
                outcome = {"source": source.kind, "created": 0, "note": "نوع مصدر غير معروف"}
        except Exception as exc:  # noqa: BLE001 - one source failing must not stop the feed
            outcome = {"source": source.kind, "created": 0, "error": f"{type(exc).__name__}: {str(exc)[:120]}"}
        outcome["label"] = source.label
        results.append(outcome)
        total += int(outcome.get("created") or 0)

    return {
        "project": project,
        "title": target.title,
        "owner_agent": target.owner_agent,
        "created": total,
        "sources": results,
        "declared_gaps": list(target.gaps),
        "missing_sources": [source.label for source in target.missing_sources()],
    }


async def ingest_all_profiles(
    database_url: str,
    *,
    limit_per_source: int = 0,
) -> dict[str, Any]:
    """Feed every project plus the shared general layer."""
    from shared.memory.profiles import PROJECT_PROFILES

    reports = []
    for project in list(PROJECT_PROFILES) + ["general"]:
        reports.append(await ingest_project_profile(database_url, project, limit_per_source=limit_per_source))
    return {
        "projects": reports,
        "total_created": sum(int(report.get("created") or 0) for report in reports),
        "declared_gaps": {
            report["project"]: report.get("declared_gaps", []) for report in reports
        },
    }
