"""Backup owner bot for the trading and accounting pair (TIRO + FINO).

A dedicated inbox keeps investments and books separate from the engineering and
creative bots, and gives the owner a working channel if either of those goes down.
It is a purpose-built adapter rather than a clone of the BIXO bot so the two cannot
silently drift apart in behaviour.

Setup: create the bot with @BotFather, then put its token in
``~/.config/bixoheroai/tino-telegram.env`` as ``TINO_TELEGRAM_BOT_TOKEN``. The
service stays idle (and logs a clear reason) until that file exists.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import signal
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

log = logging.getLogger("bixoheroai.tino")

BOT_TOKEN = os.getenv("TINO_TELEGRAM_BOT_TOKEN", "")
OWNER_ID = int(os.getenv("TINO_OWNER_TELEGRAM_ID", "0") or 0)
ORCHESTRATOR_URL = os.getenv("BIXOHEROAI_ORCHESTRATOR_URL", "http://127.0.0.1:8034").rstrip("/")
OWNER_API_TOKEN = os.getenv("BIXOHEROAI_OWNER_API_TOKEN", "")
OWNER_HEADERS = {"X-BIXOHEROAI-Owner-Token": OWNER_API_TOKEN} if OWNER_API_TOKEN else {}
TELEGRAM_API = "https://api.telegram.org"
POLL_TIMEOUT_SECONDS = 25
MAX_TEXT = 4000
STATE_FILE = Path(os.getenv("TINO_STATE_FILE", str(Path.home() / ".local/state/bixoheroai/tino-telegram.json")))

try:
    from apps.assistant import bot_menu, conversation_context
except ImportError:  # script execution: this directory is on sys.path
    import bot_menu
    import conversation_context

PROFILE = "tino"
# The backup inbox may still be used for anything the owner types; these are the
# domains it prefers when the message clearly belongs to its pair.
PAIR_DOMAINS = {"tiro": "trading", "fino": "fino", "sira": "sira", "bixo": "coding"}


def load_state() -> dict[str, Any]:
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(state, dict):
            return state
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    return {"offset": 0}


def save_state(state: dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(STATE_FILE)


def thread_id_for(state: dict[str, Any]) -> str:
    return state.setdefault("thread_id", f"tino-private-{OWNER_ID}")


def archive_turn(thread_id: str, message: str, answer: str, provider: str) -> None:
    """Keep the same transcript format so continuity works across every inbox."""
    archive = Path(os.getenv("TELEGRAM_ARCHIVE_FILE", "/home/basil/BIXOHEROAI/data/conversations/telegram.jsonl"))
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", thread_id)
    directory = archive.parent / "threads"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / f"{safe}.md"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as stream:
        stream.write(
            f"\n## {datetime.now(UTC).isoformat()}\n\n"
            f"- Provider: `{provider}`\n- Inbox: `tino`\n\n"
            f"### User\n\n{message}\n\n### Assistant\n\n{answer}\n\n---\n"
        )


class TelegramAPI:
    def __init__(self, token: str, client: httpx.AsyncClient):
        self.token = token
        self.client = client

    async def call(self, method: str, payload: dict[str, Any] | None = None) -> Any:
        response = await self.client.post(f"{TELEGRAM_API}/bot{self.token}/{method}", json=payload or {})
        body = response.json()
        if not body.get("ok"):
            raise RuntimeError(f"Telegram {method} failed: {body.get('description')}")
        return body.get("result")

    async def send(self, chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> Any:
        text = (text or "").strip() or "مفيش رد نصي."
        result = None
        for start in range(0, len(text), MAX_TEXT):
            payload: dict[str, Any] = {
                "chat_id": chat_id,
                "text": text[start:start + MAX_TEXT],
                "disable_web_page_preview": True,
            }
            if reply_markup and start == 0:
                payload["reply_markup"] = reply_markup
            result = await self.call("sendMessage", payload)
        return result


async def run_task(api: TelegramAPI, state: dict[str, Any], text: str) -> str:
    thread_id = thread_id_for(state)
    payload: dict[str, Any] = {
        "message": text,
        "thread_id": thread_id,
        "entry_agent": "bixo",
    }
    preferred = state.get("preferred_agent")
    mapped = PAIR_DOMAINS.get(preferred) if preferred else None
    if mapped:
        payload["domain"] = mapped
    history = conversation_context.history_records(thread_id, limit=conversation_context.TRANSCRIPT_TURNS)
    if history:
        payload["history"] = history
    response = await api.client.post(
        f"{ORCHESTRATOR_URL}/v1/basillio/run",
        json=payload,
        headers=OWNER_HEADERS,
        timeout=httpx.Timeout(600.0, connect=5.0),
    )
    response.raise_for_status()
    envelope = response.json()
    result = envelope.get("result") if isinstance(envelope.get("result"), dict) else envelope
    answer = str(result.get("answer") or "معرفتش أطلع رد واضح.")
    if result.get("status") == "awaiting_approval":
        answer += "\n\nمحتاج موافقتك. ابعت /approvals لعرض الطلبات."
    archive_turn(thread_id, text, answer, str(result.get("provider") or envelope.get("supervisor") or "tino"))
    return answer


async def handle_message(api: TelegramAPI, message: dict[str, Any], state: dict[str, Any]) -> None:
    sender = message.get("from") or {}
    chat = message.get("chat") or {}
    sender_id, chat_id = sender.get("id"), chat.get("id")
    if not isinstance(sender_id, int) or not isinstance(chat_id, int):
        return
    if sender_id != OWNER_ID or chat_id != OWNER_ID or chat.get("type") != "private":
        log.warning("Rejected a TINO update outside the private owner allowlist.")
        return
    text = message.get("text")
    if not isinstance(text, str) or not text.strip():
        await api.send(chat_id, "بوت التداول والمحاسبة بيدعم الرسائل النصية.")
        return
    text = text.strip()
    command = text.split(maxsplit=1)[0].split("@", 1)[0].lower()

    if command in {"/start", "/help"}:
        await api.send(
            chat_id,
            "📊 بوت التداول والمحاسبة (احتياطي)\n"
            "• تيرو TIRO — الأسهم والاستثمار\n"
            "• فينو FINO — المحاسبة والفواتير\n\n"
            "/menu القائمة · /new محادثة جديدة · /approvals الموافقات\n"
            "أي طلب تحليلي أو محاسبي ابعته عادي.",
        )
        return
    if command == "/menu":
        await api.send(chat_id, bot_menu.menu_text(PROFILE, preferred=state.get("preferred_agent")),
                       reply_markup=bot_menu.menu_keyboard(PROFILE))
        return
    if command == "/new":
        state["thread_id"] = f"tino-private-{OWNER_ID}-{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"
        save_state(state)
        await api.send(chat_id, "بدأنا محادثة جديدة.")
        return
    if command == "/approvals":
        response = await api.client.get(f"{ORCHESTRATOR_URL}/v1/agent/approvals", headers=OWNER_HEADERS, timeout=20.0)
        items = response.json().get("approvals", []) if response.status_code == 200 else []
        if not items:
            await api.send(chat_id, "مفيش موافقات معلقة حاليًا.")
            return
        rows = [[{"text": f"✅ {item['code']}", "callback_data": f"apv:{item['code']}:y"},
                 {"text": f"❌ {item['code']}", "callback_data": f"apv:{item['code']}:n"}] for item in items[:8]]
        listing = "\n".join(f"• `{i['code']}` — {i['domain']}: {(i.get('summary') or '')[:60]}" for i in items)
        await api.send(chat_id, "🔐 الموافقات المعلقة:\n" + listing, reply_markup={"inline_keyboard": rows})
        return
    if command in {"/approve", "/reject"}:
        code = text.partition(" ")[2].strip().lower()
        if not code:
            await api.send(chat_id, "استخدم /approve <code> أو /reject <code> بعد /approvals.")
            return
        response = await api.client.post(
            f"{ORCHESTRATOR_URL}/v1/agent/approvals/{code}/decide",
            json={"approved": command == "/approve"}, headers=OWNER_HEADERS, timeout=300.0,
        )
        if response.status_code == 200:
            await api.send(chat_id, str(response.json().get("answer") or "تم تسجيل القرار."))
        else:
            await api.send(chat_id, "تعذر تنفيذ القرار. الكود غير صالح أو انتهت صلاحيته.")
        return

    await api.send(chat_id, "استلمت طلبك، بجهّزه الآن…")
    try:
        answer = await run_task(api, state, text)
    except httpx.HTTPError as exc:
        log.error("TINO task failed (%s).", type(exc).__name__)
        await api.send(chat_id, "تعذر الوصول للمنسق الآن. جرّب تاني.")
        return
    await api.send(chat_id, answer)


async def handle_callback(api: TelegramAPI, callback: dict[str, Any], state: dict[str, Any]) -> None:
    sender = callback.get("from") or {}
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    if sender.get("id") != OWNER_ID:
        await api.call("answerCallbackQuery", {"callback_query_id": callback.get("id"), "text": "غير مصرح."})
        return
    data = str(callback.get("data") or "")
    if data.startswith("apv:"):
        _, code, verdict = data.split(":", 2)
        response = await api.client.post(
            f"{ORCHESTRATOR_URL}/v1/agent/approvals/{code}/decide",
            json={"approved": verdict == "y"}, headers=OWNER_HEADERS, timeout=300.0,
        )
        ok = response.status_code == 200
        await api.call("answerCallbackQuery", {
            "callback_query_id": callback.get("id"),
            "text": "تم التنفيذ." if ok else "تعذر تنفيذ القرار.",
            "show_alert": True,
        })
        if ok:
            await api.send(chat.get("id"), str(response.json().get("answer") or "تم تسجيل القرار."))
        return
    if not data.startswith("pick:"):
        await api.call("answerCallbackQuery", {"callback_query_id": callback.get("id"), "text": "اختيار غير معروف."})
        return
    choice = data.split(":", 1)[1]
    if choice == "menu":
        await api.call("editMessageText", {
            "chat_id": chat.get("id"), "message_id": message.get("message_id"),
            "text": bot_menu.menu_text(PROFILE, preferred=state.get("preferred_agent")),
            "reply_markup": bot_menu.menu_keyboard(PROFILE), "disable_web_page_preview": True,
        })
        await api.call("answerCallbackQuery", {"callback_query_id": callback.get("id"), "text": "القائمة"})
        return
    if bot_menu.MENU.get(choice) is None:
        await api.call("answerCallbackQuery", {"callback_query_id": callback.get("id"), "text": "اختيار غير معروف."})
        return
    state["preferred_agent"] = choice
    save_state(state)
    await api.call("editMessageText", {
        "chat_id": chat.get("id"), "message_id": message.get("message_id"),
        "text": bot_menu.agent_card(choice), "disable_web_page_preview": True,
    })
    await api.call("answerCallbackQuery", {
        "callback_query_id": callback.get("id"), "text": f"تم اختيار {bot_menu.MENU[choice].title}",
    })


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not BOT_TOKEN:
        log.error(
            "TINO_TELEGRAM_BOT_TOKEN is missing. Create the bot with @BotFather and write the token "
            "to ~/.config/bixoheroai/tino-telegram.env, then restart this service."
        )
        return
    if OWNER_ID <= 0:
        log.error("TINO_OWNER_TELEGRAM_ID is missing; refusing to start without an owner allowlist.")
        return
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    state = load_state()
    async with httpx.AsyncClient(timeout=httpx.Timeout(70.0, connect=10.0)) as client:
        api = TelegramAPI(BOT_TOKEN, client)
        try:
            await api.call("getMe")
            await client.get(f"{ORCHESTRATOR_URL}/health", timeout=5.0)
        except (httpx.HTTPError, RuntimeError) as exc:
            log.error("Startup check failed (%s).", type(exc).__name__)
            return
        log.info("TINO (trading + accounting) adapter online for the owner allowlist.")
        while not stop.is_set():
            try:
                updates = await api.call("getUpdates", {
                    "offset": int(state.get("offset", 0)),
                    "timeout": POLL_TIMEOUT_SECONDS,
                    "allowed_updates": ["message", "callback_query"],
                })
                for update in updates:
                    message = update.get("message")
                    if isinstance(message, dict):
                        await handle_message(api, message, state)
                    callback = update.get("callback_query")
                    if isinstance(callback, dict):
                        await handle_callback(api, callback, state)
                    state["offset"] = int(update["update_id"]) + 1
                    save_state(state)
            except (httpx.HTTPError, RuntimeError, ValueError, KeyError) as exc:
                log.error("Polling cycle failed (%s); retrying.", type(exc).__name__)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=5.0)
                except TimeoutError:
                    pass
    log.info("TINO adapter stopped.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
