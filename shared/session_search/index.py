"""Local SQLite FTS5 index over past conversations.

The index is a rebuildable cache: it lives outside the repository
(``~/.cache/bixoheroai/session_index.sqlite``) and is rebuilt from the real
sources, so losing it costs time and nothing else.

Two sources are indexed:

* ``assistant_logs`` — the JSONL transcripts of previous assistant sessions.
* ``memory`` — conversation rows of the orchestrator memory table, when a
  database URL is available.

Only normalized text is indexed for matching; the original text is kept in a
plain table so results can be hydrated with the real message content.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

DEFAULT_INDEX_DIR = Path("~/.cache/bixoheroai").expanduser()
DEFAULT_LOG_ROOTS = (
    Path("~/.deepai-code/userdata/deepai/pi/deepai/sessions").expanduser(),
    Path("~/.pi/sessions").expanduser(),
)


def default_index_path() -> Path:
    """Where the local index lives.

    The orchestrator runs with ``ProtectHome=read-only`` and only the workspace
    tree is writable, so the index belongs inside the repository workspace
    (``.cache`` is already git-ignored) and not in the home cache.
    """
    override = os.getenv("BIXOHEROAI_SESSION_INDEX_PATH")
    if override:
        return Path(override).expanduser()
    repo_root = Path(__file__).resolve().parents[2]
    if repo_root.is_dir():
        return repo_root / ".cache" / "session_index.sqlite"
    return DEFAULT_INDEX_DIR / "session_index.sqlite"


DEFAULT_INDEX_PATH = default_index_path()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY,
    mtime REAL NOT NULL,
    size INTEGER NOT NULL,
    indexed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL DEFAULT '',
    started_ts REAL NOT NULL DEFAULT 0,
    message_count INTEGER NOT NULL DEFAULT 0,
    path TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS messages (
    session_id TEXT NOT NULL,
    msg_index INTEGER NOT NULL,
    role TEXT NOT NULL,
    ts TEXT NOT NULL DEFAULT '',
    ts_epoch REAL NOT NULL DEFAULT 0,
    content TEXT NOT NULL,
    norm TEXT NOT NULL,
    PRIMARY KEY (session_id, msg_index)
);
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    norm,
    session_id UNINDEXED,
    msg_index UNINDEXED,
    role UNINDEXED,
    tokenize = "unicode61 remove_diacritics 2"
);
CREATE INDEX IF NOT EXISTS sessions_started_idx ON sessions(started_ts DESC);
"""

_SECRET_PATTERNS = (
    re.compile(r"\b\d{8,12}:[A-Za-z0-9_-]{30,}\b"),          # telegram bot token
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),                # api key shape
    re.compile(
        r"(?i)\b(bot[_-]?token|api[_-]?key|secret|password|passwd|access[_-]?token|client[_-]?secret)"
        r"(\s*[:=]\s*|\"\s*:\s*\")([A-Za-z0-9_\-./+=]{8,})"
    ),
    re.compile(r"\bowner[_-]?token\b(\s*[:=]\s*)(\S{8,})", re.IGNORECASE),
    re.compile(r"\b[A-Fa-f0-9]{40,}\b"),                     # long hex blobs
)


def redact_secrets(text: str) -> str:
    """Mask credential-shaped strings before anything is written to the index."""
    if not text:
        return ""
    masked = text
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 3:
            masked = pattern.sub(lambda m: f"{m.group(1)}{m.group(2)}***", masked)
        elif pattern.groups == 2:
            masked = pattern.sub(lambda m: f"{m.group(1)}***", masked)
        else:
            masked = pattern.sub("***", masked)
    return masked


def normalize_text(text: str) -> str:
    """Casefold, strip Arabic diacritics/tatweel, unify alef/ya/ta-marbuta.

    Reuses the SIRA normalizer so Arabic matching behaves identically in both
    subsystems, and so the rules live in exactly one place.
    """
    from shared.sira.knowledge import normalize_text as _sira_normalize

    return _sira_normalize(text)


@dataclass(frozen=True)
class IndexedMessage:
    session_id: str
    msg_index: int
    role: str
    ts: str
    ts_epoch: float
    content: str


@dataclass(frozen=True)
class IndexedSession:
    session_id: str
    source: str
    title: str
    started_at: str
    started_ts: float
    message_count: int
    path: str


def connect(index_path: Path | str = DEFAULT_INDEX_PATH, read_only: bool = False) -> sqlite3.Connection:
    path = Path(index_path).expanduser()
    if read_only:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def _iter_log_files(roots: Iterable[Path]) -> list[Path]:
    files: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        files.extend(sorted(root.rglob("*.jsonl")))
    return files


def _text_of(content: Any) -> str:
    """Collect the text blocks of a message payload."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "text" and isinstance(block.get("text"), str):
            parts.append(block["text"])
        elif kind == "toolResult":
            nested = block.get("content")
            if isinstance(nested, list):
                for item in nested:
                    if isinstance(item, dict) and item.get("type") == "text":
                        parts.append(str(item.get("text") or ""))
            elif isinstance(nested, str):
                parts.append(nested)
    return "\n".join(p for p in parts if p)


def _epoch(ts: Any, fallback: str = "") -> float:
    if isinstance(ts, (int, float)) and ts > 0:
        # pi stores milliseconds in message.timestamp
        value = float(ts)
        return value / 1000.0 if value > 1e11 else value
    if isinstance(ts, str) and ts:
        try:
            from datetime import datetime

            return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
    if fallback:
        try:
            from datetime import datetime

            return datetime.fromisoformat(fallback.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return 0.0
    return 0.0


def parse_log_file(path: Path) -> tuple[IndexedSession | None, list[IndexedMessage]]:
    """Extract one session (header + messages) from a JSONL transcript."""
    session_id = path.stem
    title = ""
    started_at = ""
    messages: list[IndexedMessage] = []
    index = 0
    try:
        handle = path.open(encoding="utf-8", errors="replace")
    except OSError:
        return None, []
    with handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            kind = obj.get("type")
            if kind == "session":
                session_id = str(obj.get("id") or session_id)
                started_at = str(obj.get("timestamp") or "")
                continue
            if kind != "message":
                continue
            payload = obj.get("message") or {}
            role = str(payload.get("role") or "")
            if role not in {"user", "assistant", "toolResult"}:
                continue
            text = _text_of(payload.get("content"))
            if not text.strip():
                continue
            ts = str(obj.get("timestamp") or "")
            messages.append(
                IndexedMessage(
                    session_id=session_id,
                    msg_index=index,
                    role=role,
                    ts=ts,
                    ts_epoch=_epoch(payload.get("timestamp"), ts),
                    content=redact_secrets(text),
                )
            )
            index += 1
            if role == "user" and not title:
                title = text.strip().splitlines()[0][:160]
    if not messages:
        return None, []
    session = IndexedSession(
        session_id=session_id,
        source="assistant_logs",
        title=title,
        started_at=started_at or messages[0].ts,
        started_ts=_epoch(None, started_at) or messages[0].ts_epoch,
        message_count=len(messages),
        path=str(path),
    )
    return session, messages


def _write_session(conn: sqlite3.Connection, session: IndexedSession, messages: list[IndexedMessage]) -> None:
    conn.execute("DELETE FROM messages WHERE session_id = ?", (session.session_id,))
    conn.execute("DELETE FROM messages_fts WHERE session_id = ?", (session.session_id,))
    conn.execute(
        "INSERT OR REPLACE INTO sessions (session_id, source, title, started_at, started_ts, message_count, path)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            session.session_id,
            session.source,
            session.title,
            session.started_at,
            session.started_ts,
            session.message_count,
            session.path,
        ),
    )
    conn.executemany(
        "INSERT OR REPLACE INTO messages (session_id, msg_index, role, ts, ts_epoch, content, norm)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (m.session_id, m.msg_index, m.role, m.ts, m.ts_epoch, m.content, normalize_text(m.content))
            for m in messages
        ],
    )
    conn.executemany(
        "INSERT INTO messages_fts (norm, session_id, msg_index, role) VALUES (?, ?, ?, ?)",
        [
            (normalize_text(m.content), m.session_id, m.msg_index, m.role)
            for m in messages
        ],
    )


def refresh_index(
    index_path: Path | str = DEFAULT_INDEX_PATH,
    log_roots: Iterable[Path] = DEFAULT_LOG_ROOTS,
    memory_rows: list[tuple[str, str, str, float]] | None = None,
) -> dict[str, Any]:
    """Rebuild what changed and return index statistics.

    A read-only or unavailable index is not fatal: the caller can still search
    the previous index, so the failure is reported instead of raised.
    """
    stats = {"files_indexed": 0, "files_skipped": 0, "sessions": 0, "messages": 0, "memory_sessions": 0}
    try:
        conn = connect(index_path)
    except sqlite3.Error:
        stats["error"] = "index unavailable for writing"
        return stats
    try:
        known = {
            row["path"]: (row["mtime"], row["size"])
            for row in conn.execute("SELECT path, mtime, size FROM files")
        }
        seen: set[str] = set()
        for path in _iter_log_files(log_roots):
            key = str(path)
            seen.add(key)
            try:
                stat = path.stat()
            except OSError:
                continue
            if known.get(key) == (stat.st_mtime, stat.st_size):
                stats["files_skipped"] += 1
                continue
            session, messages = parse_log_file(path)
            if session is None:
                conn.execute("DELETE FROM files WHERE path = ?", (key,))
                continue
            _write_session(conn, session, messages)
            conn.execute(
                "INSERT OR REPLACE INTO files (path, mtime, size, indexed_at) VALUES (?, ?, ?, ?)",
                (key, stat.st_mtime, stat.st_size, time.time()),
            )
            stats["files_indexed"] += 1
        for stale in set(known) - seen:
            conn.execute("DELETE FROM files WHERE path = ?", (stale,))
        for session_id, title, content, created in memory_rows or []:
            if not content or not content.strip():
                continue
            message = IndexedMessage(
                session_id=session_id,
                msg_index=0,
                role="conversation",
                ts="",
                ts_epoch=float(created or 0),
                content=redact_secrets(content),
            )
            session = IndexedSession(
                session_id=session_id,
                source="memory",
                title=redact_secrets(title)[:160],
                started_at=(
                    datetime.fromtimestamp(float(created), tz=timezone.utc).isoformat()
                    if created
                    else ""
                ),
                started_ts=float(created or 0),
                message_count=1,
                path="",
            )
            _write_session(conn, session, [message])
            stats["memory_sessions"] += 1
        conn.commit()
        stats["sessions"] = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        stats["messages"] = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    except sqlite3.Error as exc:
        stats.setdefault("error", f"index refresh failed: {exc}")
    finally:
        conn.close()
    return stats


def load_memory_conversations(database_url: str, limit: int = 200) -> list[tuple[str, str, str, float]]:
    """Read conversation memories as ``(session_id, title, content, created_at)``."""
    try:
        import psycopg
    except ImportError:
        return []
    try:
        with psycopg.connect(database_url, connect_timeout=5) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, title, content, EXTRACT(EPOCH FROM created_at) FROM bixo_memories"
                    " WHERE memory_type = 'conversation' ORDER BY created_at DESC LIMIT %s",
                    (limit,),
                )
                rows = cur.fetchall()
        return [(f"memory:{r[0]}", r[1] or "", r[2] or "", float(r[3] or 0.0)) for r in rows]
    except Exception:
        return []
