"""Owner approval notifications over Telegram.

When a graph run stops at the approval gate, the owner should hear about it on
Telegram with one-tap buttons instead of having to discover it later. This module
owns that bridge:

- a short, URL/Telegram-safe code is minted per pending approval (Telegram caps
  ``callback_data`` at 64 bytes, and thread ids are longer than that);
- an in-process registry maps code -> thread id, with a TTL so stale codes cannot
  be approved hours later;
- the message is delivered best-effort: a Telegram outage must never block or
  fail the graph, because the approval gate is the security boundary, not the
  notifier.

Nothing here executes a task. Deciding only resumes the graph through the normal
owner approval endpoint, which re-checks ownership.
"""
from __future__ import annotations

import logging
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

log = logging.getLogger("bixoheroai.approval_notify")

TELEGRAM_API = "https://api.telegram.org"
PENDING_TTL_SECONDS = 3600.0
_MAX_REASON_CHARS = 700


@dataclass
class PendingApproval:
    code: str
    thread_id: str
    domain: str
    reason: str
    summary: str
    # Monotonic per thread: a Telegram card approved after the request changed must
    # not decide the newer request. The version travels in the button callback.
    version: int = 1
    created_at: float = field(default_factory=time.time)

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "thread_id": self.thread_id,
            "domain": self.domain,
            "reason": self.reason,
            "summary": self.summary,
            "version": self.version,
            "created_at": self.created_at,
            "age_seconds": int(time.time() - self.created_at),
        }


_PENDING: dict[str, PendingApproval] = {}
_VERSIONS: dict[str, int] = {}

# A resumed graph replays the approval node from the top, so the notifier would
# otherwise send a second card for the same decision. Remember which threads were
# already notified recently and stay quiet.
_NOTIFIED: dict[str, tuple[str, float]] = {}
RECENT_NOTIFY_WINDOW_SECONDS = 600.0


def _notified_recently(thread_id: str, now: float | None = None) -> str | None:
    now = time.time() if now is None else now
    for key, (code, sent_at) in list(_NOTIFIED.items()):
        if now - sent_at > RECENT_NOTIFY_WINDOW_SECONDS:
            _NOTIFIED.pop(key, None)
    entry = _NOTIFIED.get(thread_id)
    return entry[0] if entry else None


def _prune(now: float | None = None) -> None:
    now = time.time() if now is None else now
    for code, item in list(_PENDING.items()):
        if now - item.created_at > PENDING_TTL_SECONDS:
            _PENDING.pop(code, None)


def register_pending(thread_id: str, domain: str, reason: str, summary: str) -> PendingApproval:
    """Mint a short code for a pending approval, replacing any code for the same thread."""
    _prune()
    for code, item in list(_PENDING.items()):
        if item.thread_id == thread_id:
            _PENDING.pop(code, None)
    code = secrets.token_hex(4)
    while code in _PENDING:
        code = secrets.token_hex(4)
    version = _VERSIONS.get(thread_id, 0) + 1
    _VERSIONS[thread_id] = version
    item = PendingApproval(
        code=code,
        thread_id=thread_id,
        domain=domain,
        reason=reason[:_MAX_REASON_CHARS],
        summary=summary[:_MAX_REASON_CHARS],
        version=version,
    )
    _PENDING[code] = item
    return item


def resolve(code: str) -> PendingApproval | None:
    _prune()
    return _PENDING.get((code or "").strip().lower())


def drop(code: str) -> None:
    _PENDING.pop((code or "").strip().lower(), None)


def pending_list() -> list[dict[str, Any]]:
    _prune()
    return [item.as_dict() for item in _PENDING.values()]


def clear_pending_registry() -> None:
    _PENDING.clear()
    _NOTIFIED.clear()
    _VERSIONS.clear()


def build_approval_message(item: PendingApproval) -> tuple[str, dict[str, Any]]:
    text = (
        "🔐 *موافقة مطلوبة*\n"
        f"النطاق: `{item.domain}`\n"
        f"الطلب: {item.summary or '—'}\n"
        f"السبب: {item.reason or '—'}\n"
        f"الكود: `{item.code}`\n\n"
        "اضغط زرًّا، أو استخدم `/approve "
        f"{item.code}` أو `/reject {item.code}`."
    )
    keyboard = {
        "inline_keyboard": [[
            {"text": "✅ موافقة", "callback_data": f"apv:{item.code}:y"},
            {"text": "❌ رفض", "callback_data": f"apv:{item.code}:n"},
        ]]
    }
    return text, keyboard


async def send_telegram_message(
    bot_token: str,
    chat_id: int | str,
    text: str,
    reply_markup: dict[str, Any] | None = None,
    timeout: float = 10.0,
) -> bool:
    """Best-effort delivery. Returns True only when Telegram accepted the message."""
    if not bot_token or not chat_id:
        return False
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "Markdown",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=5.0)) as client:
            response = await client.post(f"{TELEGRAM_API}/bot{bot_token}/sendMessage", json=payload)
            if response.status_code == 200:
                return True
            # Markdown can legitimately break on agent-generated text; retry plainly.
            payload.pop("parse_mode", None)
            retry = await client.post(f"{TELEGRAM_API}/bot{bot_token}/sendMessage", json=payload)
            return retry.status_code == 200
    except httpx.HTTPError as exc:
        log.warning("Telegram approval notification failed (%s).", type(exc).__name__)
        return False


async def notify_owner_approval(
    settings: Any,
    *,
    thread_id: str,
    domain: str,
    reason: str,
    summary: str,
) -> dict[str, Any] | None:
    """Register the pending approval and push it to the owner. Never raises."""
    try:
        already = _notified_recently(thread_id)
        if already is not None:
            # Replay after a resume: the owner already has this card.
            return {"code": already, "thread_id": thread_id, "domain": domain,
                    "reason": reason, "summary": summary, "skipped": "already_notified"}
        item = register_pending(thread_id, domain, reason, summary)
        token = getattr(settings, "telegram_bot_token", "") or ""
        chat_id = getattr(settings, "telegram_owner_chat_id", "") or ""
        if not getattr(settings, "telegram_approval_notify", True):
            return item.as_dict()
        text, keyboard = build_approval_message(item)
        delivered = await send_telegram_message(token, chat_id, text, keyboard)
        _NOTIFIED[thread_id] = (item.code, time.time())
        record = item.as_dict()
        record["delivered"] = delivered
        return record
    except Exception:  # noqa: BLE001 - notification must never break the graph
        log.exception("Approval notification failed; the approval gate still holds.")
        return None
