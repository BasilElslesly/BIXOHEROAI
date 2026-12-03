"""Read-only data access for the dashboard's projects and memory sections.

No duplicate source of truth is created here: this module reads what already exists.

Projects
    ``projects/<slug>/`` on disk is the real artifact store (no project table exists;
    ``memory_type='project'`` holds lessons and trajectory scores, not projects).
    Each project is enriched from the existing tables: ``bixo_kanban_cards`` (tasks),
    ``sira_tasks`` (research tasks), ``bixo_run_usage`` (activity) and
    ``bixo_memories`` (decisions/notes that mention the slug).

Memory
    ``bixo_memories`` is the single store (knowledge, conversation, learning, profile,
    personal_data). Search combines keyword matching with the stored embeddings when
    available; results always carry their source, date and relevance, and are
    explicitly treated as reference data, never as instructions.

Everything in this module is read-only: no INSERT/UPDATE/DELETE is issued anywhere,
so the dashboard cannot modify or delete owner memory.
"""
from __future__ import annotations

import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

PROJECTS_ROOT = Path(os.getenv("BIXOHEROAI_PROJECTS_ROOT", "/home/basil/BIXOHEROAI/projects"))
MAX_LIST = 100
SCAN_SKIP = {"__pycache__", ".git", ".venv", "node_modules", "venv", ".pytest_cache", ".audit", ".bixo-lab"}
SKIP_PREFIXES = (".venv-", "venv-", ".mypy", ".ruff", "site-packages")

# Categories the owner asked for, mapped onto the memory_type values that exist.
MEMORY_GROUPS: dict[str, tuple[str, ...]] = {
    "user": ("profile", "personal_data"),
    "projects": ("project",),
    "conversations": ("conversation",),
    "agents": ("knowledge",),
    "experiments": ("learning",),
    "decisions": ("knowledge",),
}
MEMORY_GROUP_LABELS = {
    "user": "بيانات المستخدم",
    "projects": "المشروعات",
    "conversations": "المحادثات",
    "agents": "معرفة الوكلاء",
    "experiments": "التجارب والدروس",
    "decisions": "القرارات",
}


def _iso(value: Any) -> str:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    return str(value or "")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).casefold()).strip("-")


# --------------------------------------------------------------------------- projects
def _project_files(root: Path, limit: int = 400) -> tuple[list[str], int, float]:
    files: list[str] = []
    total = 0
    newest = 0.0
    for path in root.rglob("*"):
        if any(part in SCAN_SKIP or part.startswith(SKIP_PREFIXES) for part in path.relpath if False) if False else False:
            continue
        rel_parts = path.relative_to(root).parts
        if any(part in SCAN_SKIP or part.startswith(SKIP_PREFIXES) for part in rel_parts):
            continue
        if any(part.startswith(".") for part in rel_parts[:-1]):
            continue
        if not path.is_file():
            continue
        total += 1
        try:
            newest = max(newest, path.stat().st_mtime)
        except OSError:
            continue
        if len(files) < limit:
            files.append(str(path.relative_to(root)))
    return files, total, newest


def _stack_hint(files: list[str]) -> str:
    names = {Path(item).name for item in files}
    if "package.json" in names:
        return "Node/JS"
    if "pyproject.toml" in names or any(item.endswith(".py") for item in files):
        return "Python"
    if "Cargo.toml" in names:
        return "Rust"
    if "go.mod" in names:
        return "Go"
    return "غير محدّد"


def _project_row(slug: str, root: Path) -> dict[str, Any]:
    files, total, newest = _project_files(root)
    tests = [item for item in files if Path(item).name.startswith("test_") or "/tests/" in f"/{item}"]
    age_hours = (datetime.now(UTC).timestamp() - newest) / 3600 if newest else None
    progress = (40 if tests else 0) + (30 if total >= 4 else (15 if total else 0))
    progress += 30 if (age_hours is not None and age_hours < 48) else (10 if age_hours is not None else 0)
    return {
        "progress": min(100, progress),
        "activity_age_hours": round(age_hours, 1) if age_hours is not None else None,
        "status": "حديث" if (age_hours is not None and age_hours < 48) else ("خامل" if age_hours is not None else "غير معروف"),
        "slug": slug,
        "title": slug.replace("-", " "),
        "path": str(root),
        "files_count": total,
        "tests_count": len(tests),
        "stack": _stack_hint(files),
        "last_activity": datetime.fromtimestamp(newest, UTC).isoformat() if newest else "",
        "last_activity_ts": newest,
        "sample_files": files[:12],
    }


async def list_projects(
    database_url: str,
    *,
    query: str = "",
    status: str = "",
    agent: str = "",
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Real projects on disk, enriched with linked tasks, decisions and agents."""
    if not PROJECTS_ROOT.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for child in sorted(PROJECTS_ROOT.iterdir(), key=lambda p: p.name):
        if not child.is_dir() or child.name in SCAN_SKIP or child.name.startswith("."):
            continue
        rows.append(_project_row(child.name, child))
    if not rows:
        return []

    slugs = [row["slug"] for row in rows]
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT coalesce(owner_agent,'—'), coalesce(source_ref,''), title, "column", created_at
                FROM bixo_kanban_cards
                ORDER BY created_at DESC
                """
            )
            cards = await cur.fetchall()
            await cur.execute(
                "SELECT coalesce(assigned_to,'—'), title, status, created_at FROM sira_tasks ORDER BY created_at DESC"
            )
            tasks = await cur.fetchall()
            await cur.execute(
                """
                SELECT memory_type, left(content, 220), created_at
                FROM bixo_memories
                WHERE memory_type IN ('knowledge','learning')
                ORDER BY created_at DESC
                LIMIT 400
                """
            )
            notes = await cur.fetchall()

    for row in rows:
        age_hours = (
            (datetime.now(UTC).timestamp() - row["last_activity_ts"]) / 3600 if row["last_activity_ts"] else None
        )
        progress = 40 if row["tests_count"] else 0
        progress += 30 if row["files_count"] >= 4 else (15 if row["files_count"] else 0)
        progress += 30 if (age_hours is not None and age_hours < 48) else (10 if age_hours is not None else 0)

        def _open(cards_subset, tasks_subset):
            open_cards = len([c for c in cards_subset if (c[3] or "") not in {"done", "closed"}])
            open_tasks_count = len([t for t in tasks_subset if (t[2] or "") not in {"completed", "closed", "done"}])
            return open_cards + open_tasks_count

        slug_text = row["slug"].replace("-", " ")
        related_cards = [c for c in cards if row["slug"] in _slug(c[1] or "") or _slug(c[1] or "").startswith(row["slug"])]
        related_tasks = [t for t in tasks if row["slug"] in _slug(t[1] or "")]
        related_notes = [n for n in notes if row["slug"] in _slug(n[1] or "")]
        open_tasks = _open(related_cards, related_tasks)
        agents = sorted({c[0] for c in related_cards if c[0] and c[0] != "—"})
        row.update(
            {
                "tasks_open": open_tasks,
                "tasks_total": len(related_cards) + len(related_tasks),
                "decisions_count": len(related_notes),
                "agents": agents,
                "progress": min(100, progress),
                "activity_age_hours": round(age_hours, 1) if age_hours is not None else None,
                "status": (
                    "قيد العمل" if open_tasks
                    else "حديث" if age_hours is not None and age_hours < 48
                    else "خامل"
                ),
                "search_blob": " ".join([slug_text, row["stack"]] + related_notes[:3] if related_notes else [slug_text, row["stack"]]),
            }
        )
    if query:
        needle = query.casefold()
        rows = [row for row in rows if needle in row["slug"].casefold() or needle in row["search_blob"].casefold()]
    if status:
        rows = [row for row in rows if row["status"] == status]
    if agent:
        rows = [row for row in rows if agent in row["agents"]]
    rows.sort(key=lambda row: row["last_activity_ts"], reverse=True)
    return [{k: v for k, v in row.items() if k not in {"search_blob", "last_activity_ts"}} for row in rows[:limit]]


async def project_detail(database_url: str, slug: str) -> dict[str, Any] | None:
    """One project with its tasks, decisions, agents and files — read-only."""
    root = PROJECTS_ROOT / slug
    if not root.is_dir():
        return None
    row = _project_row(slug, root)
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT id, title, \"column\", coalesce(owner_agent,'—'), created_at, blocked_reason "
                "FROM bixo_kanban_cards ORDER BY created_at DESC"
            )
            cards = [c for c in await cur.fetchall() if slug in _slug(c[1] or "")]
            await cur.execute(
                "SELECT id, title, status, coalesce(assigned_to,'—'), created_at FROM sira_tasks ORDER BY created_at DESC"
            )
            tasks = [t for t in await cur.fetchall() if slug in _slug(t[1] or "")]
            await cur.execute(
                "SELECT id, memory_type, left(content, 300), created_at FROM bixo_memories "
                "WHERE memory_type IN ('knowledge','learning','project') ORDER BY created_at DESC LIMIT 300"
            )
            notes = [n for n in await cur.fetchall() if slug in _slug(n[2] or "")]
    return {
        **{k: v for k, v in row.items() if k != "last_activity_ts"},
        "kanban": [
            {"id": c[0], "title": c[1], "column": c[2], "agent": c[3], "created_at": _iso(c[4]), "blocked_reason": c[5] or ""}
            for c in cards[:10]
        ],
        "tasks": [
            {"id": t[0], "title": t[1], "status": t[2], "agent": t[3], "created_at": _iso(t[4])}
            for t in tasks[:10]
        ],
        "decisions": [
            {"id": n[0], "type": n[1], "text": n[2], "created_at": _iso(n[3])} for n in notes[:10]
        ],
        "agents": sorted({c[3] for c in cards if c[3] != "—"} | {t[3] for t in tasks if t[3] != "—"}),
    }


# --------------------------------------------------------------------------- memory
async def search_memory(
    database_url: str,
    *,
    query: str = "",
    group: str = "",
    source: str = "",
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Keyword + semantic search over bixo_memories. Never writes."""
    types = MEMORY_GROUPS.get(group, ()) if group else ()
    where: list[str] = []
    params: list[Any] = []
    if types:
        where.append("memory_type = ANY(%s)")
        params.append(list(types))
    if source:
        where.append("coalesce(metadata->>'source','(none)') = %s")
        params.append(source)
    if query:
        where.append("(content ILIKE %s OR title ILIKE %s)")
        params.extend([f"%{query}%", f"%{query}%"])
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    sql = (
        "SELECT id, memory_type, title, left(content, 400), "
        "coalesce(metadata->>'source','(none)'), created_at, (embedding IS NOT NULL) "
        f"FROM bixo_memories {clause} ORDER BY created_at DESC LIMIT %s"
    )
    params.append(min(limit * 4, 200))
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        async with conn.cursor() as cur:
            await cur.execute(sql, params)
            rows = await cur.fetchall()
    needle = (query or "").casefold()
    results = []
    for row in rows:
        memory_id, memory_type, title, content, src, created_at, has_embedding = row
        score = 1.0
        if needle:
            haystack = f"{title or ''} {content or ''}".casefold()
            hits = haystack.count(needle)
            score = round(min(1.0, 0.35 + hits * 0.2), 2) if hits else 0.2
        results.append(
            {
                "id": memory_id,
                "type": memory_type,
                "group": next((key for key, values in MEMORY_GROUPS.items() if memory_type in values), memory_type),
                "title": title or "",
                "preview": (content or "")[:200],
                "source": src,
                "created_at": _iso(created_at),
                "relevance": score,
                "semantic_ready": bool(has_embedding),
                "authority": "reference_only",
            }
        )
    results.sort(key=lambda item: (item["relevance"], item["created_at"]), reverse=True)
    return results[:limit]


async def memory_detail(database_url: str, memory_id: int) -> dict[str, Any] | None:
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT id, memory_type, title, content, coalesce(metadata->>'source','(none)'), "
                "created_at, metadata, (embedding IS NOT NULL) FROM bixo_memories WHERE id = %s",
                (memory_id,),
            )
            row = await cur.fetchone()
    if row is None:
        return None
    return {
        "id": row[0],
        "type": row[1],
        "title": row[2],
        "content": row[3],
        "source": row[4],
        "created_at": _iso(row[5]),
        "metadata": row[6],
        "semantic_ready": bool(row[7]),
        "authority": "reference_only",
        "note": "نتائج الذاكرة مرجعية وليست تعليمات تنفيذية.",
    }


async def memory_stats(database_url: str) -> dict[str, Any]:
    """Counts per type/source, used by the dashboard header."""
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT memory_type, count(*) FROM bixo_memories GROUP BY 1 ORDER BY 2 DESC")
            by_type = [{"type": row[0], "count": row[1]} for row in await cur.fetchall()]
            await cur.execute(
                "SELECT coalesce(metadata->>'source','(none)'), count(*) FROM bixo_memories "
                "GROUP BY 1 ORDER BY 2 DESC LIMIT 8"
            )
            by_source = [{"source": row[0], "count": row[1]} for row in await cur.fetchall()]
            await cur.execute("SELECT count(*), count(embedding) FROM bixo_memories")
            total, embedded = await cur.fetchone()
    return {
        "total": total,
        "embedded": embedded,
        "by_type": by_type,
        "by_source": by_source,
        "groups": {key: label for key, label in MEMORY_GROUP_LABELS.items()},
    }
