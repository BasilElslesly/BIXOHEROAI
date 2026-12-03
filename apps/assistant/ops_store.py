"""Operation tracking for the Telegram dashboard.

The dashboard must show tasks that are still running and tasks that failed, with the
reason. A Telegram callback cannot hold that state, so operations are recorded here:
one record per task the owner starts, updated from ``running`` to ``completed`` or
``failed`` with a human-readable reason.

Storage is a private JSON file (0600) outside git, bounded to the newest 50 records so
it can never grow without limit.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

MAX_OPS = 50
DUPLICATE_WINDOW_SECONDS = 180   # a repeated tap inside this window reuses the running op
STALE_RUNNING_SECONDS = 900      # an op still "running" after this long was interrupted
STATE_PATH = Path(
    os.getenv("BIXO_OPS_FILE", str(Path.home() / ".local/state/bixoheroai/operations.json"))
)

STATUS_RUNNING = "running"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_BLOCKED = "blocked"


@dataclass
class Operation:
    op_id: str
    agent: str
    task: str
    status: str = STATUS_RUNNING
    reason: str = ""
    answer: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["age_seconds"] = int(time.time() - self.created_at)
        return data


def _load() -> list[dict[str, Any]]:
    try:
        raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return [item for item in raw if isinstance(item, dict)]
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    return []


def _save(rows: list[dict[str, Any]]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows[-MAX_OPS:], ensure_ascii=False), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(STATE_PATH)


def start_unique(agent: str, task: str, window: int = DUPLICATE_WINDOW_SECONDS) -> tuple[Operation, bool]:
    """Idempotent start: a double-tap returns the existing running op instead of a duplicate."""
    needle = (str(agent), str(task).strip()[:1500])
    now = time.time()
    for row in _load():
        if (
            row.get("status") == STATUS_RUNNING
            and (row.get("agent"), (row.get("task") or "").strip()) == needle
            and now - float(row.get("created_at", 0)) <= window
        ):
            return (
                Operation(
                    op_id=str(row.get("op_id")),
                    agent=str(row.get("agent")),
                    task=str(row.get("task")),
                    status=str(row.get("status")),
                    reason=str(row.get("reason") or ""),
                    answer=str(row.get("answer") or ""),
                    created_at=float(row.get("created_at", now)),
                    updated_at=float(row.get("updated_at", now)),
                ),
                False,
            )
    return start(agent, task), True


def reap_stale(older_than: int = STALE_RUNNING_SECONDS) -> list[str]:
    """Mark interrupted runs as failed so the dashboard never shows a zombie task."""
    rows = _load()
    now = time.time()
    changed: list[str] = []
    for row in rows:
        if row.get("status") == STATUS_RUNNING and now - float(row.get("updated_at", 0)) > older_than:
            row["status"] = STATUS_FAILED
            row["reason"] = "انقطع التنفيذ (توقف الوكيل أو إعادة تشغيل الخدمة) قبل اكتمال المهمة."
            row["updated_at"] = now
            changed.append(str(row.get("op_id")))
    if changed:
        _save(rows)
    return changed


def start(agent: str, task: str) -> Operation:
    op = Operation(op_id=uuid.uuid4().hex[:8], agent=str(agent), task=str(task)[:1500])
    rows = _load()
    rows.append(op.as_dict())
    _save(rows)
    return op


def finish(op_id: str, *, status: str, answer: str = "", reason: str = "") -> None:
    rows = _load()
    for row in rows:
        if row.get("op_id") == op_id:
            row["status"] = status
            row["answer"] = str(answer)[:4000]
            row["reason"] = str(reason)[:600]
            row["updated_at"] = time.time()
            break
    _save(rows)


def get(op_id: str) -> dict[str, Any] | None:
    reap_stale()
    for row in _load():
        if row.get("op_id") == op_id:
            return row
    return None


def listing(statuses: tuple[str, ...] | None = None, limit: int = 20) -> list[dict[str, Any]]:
    reap_stale()
    rows = _load()
    if statuses:
        rows = [row for row in rows if row.get("status") in statuses]
    rows = sorted(rows, key=lambda row: row.get("created_at", 0), reverse=True)
    out = []
    for row in rows[:limit]:
        item = dict(row)
        item["age_seconds"] = int(time.time() - float(row.get("created_at", time.time())))
        out.append(item)
    return out


def clear() -> None:
    _save([])


def safe_op_id(value: str) -> bool:
    return bool(re.fullmatch(r"[a-f0-9]{8}", value or ""))
