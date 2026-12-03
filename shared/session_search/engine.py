"""The four session-search shapes, rebuilt from the Hermes agent contract.

Hermes searches its own SQLite session store with FTS5. BIXO has no such
store, so this module searches the local FTS5 index built by
``shared.session_search.index`` and returns the same kinds of payloads. No LLM
call is involved: every returned message is a real stored message.
"""
from __future__ import annotations

import re
import math
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from .index import (
    DEFAULT_LOG_ROOTS,
    connect,
    default_index_path,
    load_memory_conversations,
    normalize_text,
    refresh_index,
)

_RELATIVE_BOUND_RE = re.compile(r"^(\d+)\s*([hdw])$", re.IGNORECASE)
_UNIT_SECONDS = {"h": 3600.0, "d": 86400.0, "w": 604800.0}
_FTS_SPECIAL = re.compile(r'["\'():^*\-]')


@dataclass(frozen=True)
class SearchLimits:
    max_results: int = 5
    max_content_chars: int = 2000
    snippet_chars: int = 260
    memory_limit: int = 200
    max_index_sessions: int = 500
    hydrate_head: int = 8
    hydrate_tail: int = 6
    hydrate_anchor_window: int = 3


def _clamp(value: Any, low: int, high: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _truncate(text: str, limit: int) -> str:
    if not text:
        return ""
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _parse_bound(value: str | None, now: float) -> float | None:
    """ISO date/datetime or a relative window ("7d", "24h", "2w")."""
    if not value or not str(value).strip():
        return None
    raw = str(value).strip()
    match = _RELATIVE_BOUND_RE.match(raw)
    if match:
        amount = int(match.group(1))
        seconds = _UNIT_SECONDS[match.group(2).lower()]
        return now - amount * seconds
    text = raw.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = datetime.strptime(raw, "%Y-%m-%d")
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _fts_expression(query: str) -> str:
    """Build a safe FTS5 MATCH expression from free text (OR of quoted terms)."""
    normalized = normalize_text(query)
    terms = [t for t in normalized.split() if t]
    if not terms:
        return ""
    cleaned = [_FTS_SPECIAL.sub(" ", t).strip() for t in terms]
    cleaned = [t for t in cleaned if t]
    if not cleaned:
        return ""
    return " OR ".join(f'"{t}"' for t in cleaned)


def _message_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "msg_index": row["msg_index"],
        "role": row["role"],
        "ts": row["ts"],
        "content": row["content"],
    }


def _session_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "session_id": row["session_id"],
        "source": row["source"],
        "title": row["title"],
        "started_at": row["started_at"],
        "message_count": row["message_count"],
    }


def _hydrate(
    conn: sqlite3.Connection,
    session_id: str,
    limit: SearchLimits,
    anchor_index: int | None = None,
) -> dict[str, Any]:
    """Bounded view of a session: head, tail and the anchor window.

    A long session must not flood the caller, so the payload keeps the first
    and last messages plus the neighbourhood of the anchor.
    """
    session = conn.execute(
        "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
    ).fetchone()
    if session is None:
        return {}
    total = conn.execute(
        "SELECT COUNT(*) FROM messages WHERE session_id = ?", (session_id,)
    ).fetchone()[0]
    head_n = min(limit.hydrate_head, total)
    tail_n = min(limit.hydrate_tail, max(0, total - head_n))
    rows = conn.execute(
        "SELECT * FROM messages WHERE session_id = ? ORDER BY msg_index ASC", (session_id,)
    ).fetchall()
    picked = list(rows[:head_n])
    if anchor_index is not None:
        window = limit.hydrate_anchor_window
        for row in rows:
            if abs(row["msg_index"] - anchor_index) <= window and row not in picked:
                    picked.append(row)
    if tail_n:
        picked.extend(rows[-tail_n:])
    picked.sort(key=lambda r: r["msg_index"])
    payload = _session_row(session)
    payload["total_messages"] = total
    payload["messages"] = [
        {**_message_row(row), "content": _truncate(row["content"], limit.max_content_chars)}
        for row in picked
    ]
    return payload


def _anchor_for(conn: sqlite3.Connection, session_id: str, msg_index: int, limit: SearchLimits) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM messages WHERE session_id = ? AND msg_index = ?", (session_id, msg_index)
    ).fetchone()
    if row is None:
        return {}
    data = _message_row(row)
    data["content"] = _truncate(data["content"], limit.snippet_chars)
    return data


def discover_sessions(
    conn: sqlite3.Connection,
    query: str,
    *,
    limit: int = 3,
    sort: str | None = None,
    detail: str = "adaptive",
    after: str | None = None,
    before: str | None = None,
    exclude_session_ids: Iterable[str] | None = None,
    limits: SearchLimits | None = None,
) -> dict[str, Any]:
    """DISCOVERY shape: ranked sessions that match the query."""
    limits = limits or SearchLimits()
    limit = _clamp(limit, 1, 10, 3)
    excluded = {str(s) for s in (exclude_session_ids or [])}
    now = time.time()
    after_ts = _parse_bound(after, now)
    before_ts = _parse_bound(before, now)

    expression = _fts_expression(query)
    hits: list[sqlite3.Row] = []
    if expression:
        hits = conn.execute(
            "SELECT rowid, session_id, msg_index, role, bm25(messages_fts) AS score"
            " FROM messages_fts WHERE messages_fts MATCH ? ORDER BY score LIMIT ?",
            (expression, limits.max_index_sessions),
        ).fetchall()
    if not hits:
        like = f"%{normalize_text(query)}%"
        hits = conn.execute(
            "SELECT rowid, session_id, msg_index, role, 0 AS score FROM messages"
            " WHERE norm LIKE ? LIMIT ?",
            (like, limits.max_index_sessions),
        ).fetchall()

    best: dict[str, dict[str, Any]] = {}
    for hit in hits:
        session_id = hit["session_id"]
        if session_id in excluded:
            continue
        length = conn.execute(
            "SELECT LENGTH(content) FROM messages WHERE session_id = ? AND msg_index = ?",
            (session_id, hit["msg_index"]),
        ).fetchone()[0] or 0
        # Longer messages score lower: a 50 KB context handoff that repeats
        # the query word must not outrank the short message that answers it.
        affinity = -float(hit["score"])          # bm25 is negative; higher is better
        adjusted = affinity / (1.0 + math.log1p(length / 400.0))
        if hit["role"] == "user":
            # a user message is first-hand evidence, slightly preferred
            adjusted *= 1.15
        elif hit["role"] == "toolResult":
            adjusted *= 0.8
        entry = best.get(session_id)
        if entry is None or adjusted > entry["score"]:
            best[session_id] = {
                "score": adjusted,
                "msg_index": hit["msg_index"],
                "role": hit["role"],
                "matches": entry["matches"] + 1 if entry else 1,
            }
        else:
            entry["matches"] += 1

    results: list[dict[str, Any]] = []
    for session_id, entry in best.items():
        session = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        if session is None:
            continue
        started = session["started_ts"] or 0
        if after_ts is not None and started and started < after_ts:
            continue
        if before_ts is not None and started and started > before_ts:
            continue
        anchor = _anchor_for(conn, session_id, entry["msg_index"], limits)
        record = {
            **_session_row(session),
            "score": round(entry["score"], 4),
            "matched_messages": entry["matches"],
            "anchor": anchor,
        }
        if detail == "full":
            record["session"] = _hydrate(conn, session_id, limits, entry["msg_index"])
        results.append(record)

    if sort == "newest":
        results.sort(key=lambda r: (r.get("started_at") or "", r["score"]), reverse=True)
    elif sort == "oldest":
        results.sort(key=lambda r: (r.get("started_at") or "", r["score"]))
    else:
        results.sort(key=lambda r: (-r["score"], -r["matched_messages"]))

    results = results[:limit]
    if detail == "adaptive" and results:
        top = results[0]
        top["session"] = _hydrate(conn, top["session_id"], limits, top.get("anchor", {}).get("msg_index"))
    return {
        "shape": "discover",
        "query": query,
        "results": results,
        "total_matched_sessions": len(best),
    }


def scroll_session(
    conn: sqlite3.Connection,
    session_id: str,
    around_message_id: int,
    *,
    window: int = 5,
    limits: SearchLimits | None = None,
) -> dict[str, Any]:
    """SCROLL shape: a window of messages around an anchor."""
    limits = limits or SearchLimits()
    window = _clamp(window, 1, 50, 5)
    anchor = _clamp(around_message_id, 0, 10**9, 0)
    session = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
    if session is None:
        return {"shape": "scroll", "error": f"unknown session_id: {session_id}", "results": []}
    rows = conn.execute(
        "SELECT * FROM messages WHERE session_id = ? AND msg_index BETWEEN ? AND ? ORDER BY msg_index ASC",
        (session_id, anchor - window, anchor + window),
    ).fetchall()
    return {
        "shape": "scroll",
        "session": _session_row(session),
        "anchor": anchor,
        "window": window,
        "results": [
            {**_message_row(row), "content": _truncate(row["content"], limits.max_content_chars)}
            for row in rows
        ],
    }


def read_session(
    conn: sqlite3.Connection,
    session_id: str,
    *,
    head: int = 20,
    tail: int = 10,
    limits: SearchLimits | None = None,
) -> dict[str, Any]:
    """READ shape: the head and tail of one session."""
    limits = limits or SearchLimits()
    head = _clamp(head, 1, 200, 20)
    tail = _clamp(tail, 0, 200, 10)
    session = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
    if session is None:
        return {"shape": "read", "error": f"unknown session_id: {session_id}", "results": []}
    rows = conn.execute(
        "SELECT * FROM messages WHERE session_id = ? ORDER BY msg_index ASC", (session_id,)
    ).fetchall()
    payload = _session_row(session)
    chosen = rows[:head]
    if tail and len(rows) > head:
        chosen = list(rows[:head]) + list(rows[-tail:])
    return {
        "shape": "read",
        "session": payload,
        "total_messages": len(rows),
        "results": [
            {**_message_row(row), "content": _truncate(row["content"], limits.max_content_chars)}
            for row in chosen
        ],
    }


def browse_sessions(
    conn: sqlite3.Connection,
    *,
    limit: int = 10,
    limits: SearchLimits | None = None,
) -> dict[str, Any]:
    """BROWSE shape: the most recent sessions."""
    limits = limits or SearchLimits()
    limit = _clamp(limit, 1, 25, 10)
    rows = conn.execute(
        "SELECT * FROM sessions ORDER BY started_ts DESC, message_count DESC LIMIT ?", (limit,)
    ).fetchall()
    results = []
    for row in rows:
        record = _session_row(row)
        anchor = conn.execute(
            "SELECT * FROM messages WHERE session_id = ? AND role = 'user' ORDER BY msg_index ASC LIMIT 1",
            (row["session_id"],),
        ).fetchone()
        if anchor is not None:
            record["first_message"] = _truncate(anchor["content"], limits.snippet_chars)
        results.append(record)
    return {"shape": "browse", "results": results}


def search_sessions(
    query: str = "",
    *,
    session_id: str | None = None,
    around_message_id: int | None = None,
    limit: int | None = None,
    sort: str | None = None,
    detail: str = "adaptive",
    after: str | None = None,
    before: str | None = None,
    exclude_session_ids: Iterable[str] | None = None,
    window: int = 5,
    include_memory: bool = True,
    refresh: bool = True,
    database_url: str | None = None,
    index_path: Path | str | None = None,
    log_roots: Iterable[Path] = DEFAULT_LOG_ROOTS,
    limits: SearchLimits | None = None,
) -> dict[str, Any]:
    """Run the session search and return a JSON-serializable payload.

    The shape is inferred from the arguments exactly like the Hermes tool:
    ``query`` -> discovery, ``session_id`` + anchor -> scroll, ``session_id``
    alone -> read, nothing -> browse.
    """
    limits = limits or SearchLimits()
    index_path = index_path or default_index_path()
    index_stats: dict[str, Any] = {}
    if refresh:
        memory_rows = []
        if include_memory and database_url:
            memory_rows = load_memory_conversations(database_url, limits.memory_limit)
        index_stats = refresh_index(index_path, log_roots, memory_rows)

    try:
        conn = connect(index_path)
    except sqlite3.Error:
        try:
            # the index may be readable but not writable (sandboxed service)
            conn = connect(index_path, read_only=True)
        except sqlite3.Error as exc:
            return {
                "success": False,
                "shape": "error",
                "error": f"session index unavailable: {exc}",
                "index": index_stats,
            }
    try:
        if session_id and around_message_id is not None:
            payload = scroll_session(conn, session_id, around_message_id, window=window, limits=limits)
        elif session_id:
            payload = read_session(conn, session_id, limits=limits)
        elif query and query.strip():
            payload = discover_sessions(
                conn,
                query,
                limit=limit or 3,
                sort=sort,
                detail=detail,
                after=after,
                before=before,
                exclude_session_ids=exclude_session_ids,
                limits=limits,
            )
        else:
            payload = browse_sessions(conn, limit=limit or 10, limits=limits)
    finally:
        conn.close()
    payload["success"] = "error" not in payload
    payload["index"] = index_stats
    payload["searched_at"] = datetime.now(timezone.utc).isoformat()
    return payload


def parse_relative_window(hours: int) -> tuple[str, str]:
    """Helper for callers that want an explicit time frame."""
    now = datetime.now(timezone.utc)
    return (now - timedelta(hours=hours)).isoformat(), now.isoformat()
