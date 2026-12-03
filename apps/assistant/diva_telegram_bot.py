"""Private multi-user Telegram adapter for DIVA inside BIXO.

Only explicitly allowlisted private Telegram accounts can use the assistant.
Each account gets a stable pseudonymous BIXO memory key and its own thread IDs.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import mimetypes
import os
import re
import signal
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

logging.basicConfig(
    level=os.getenv("DIVA_TELEGRAM_LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
log = logging.getLogger("bixo.diva.telegram")

BOT_TOKEN = os.environ["DIVA_TELEGRAM_BOT_TOKEN"]
BOT_MENU_PROFILE = os.getenv("BIXO_TELEGRAM_PROFILE", "diva")

try:
    from apps.assistant import bot_menu as BOT_MENU
    from apps.assistant import conversation_context, document_text
except ImportError:  # script execution: this directory is on sys.path
    import bot_menu as BOT_MENU
    import conversation_context
    import document_text
OWNER_ID = int(os.environ["DIVA_OWNER_TELEGRAM_ID"])
SECONDARY_IDS = {
    int(value.strip())
    for value in os.getenv("DIVA_SECONDARY_TELEGRAM_IDS", "").split(",")
    if value.strip().isdigit() and int(value.strip()) > 0
}
ORCHESTRATOR_URL = os.getenv("DIVA_ORCHESTRATOR_URL", "http://127.0.0.1:8034").rstrip(
    "/"
)
DIVA_API_TOKEN = os.getenv(
    "BIXOHEROAI_DIVA_API_TOKEN",
    os.getenv("BASILAI_DIVA_API_TOKEN", ""),
)
OWNER_API_TOKEN = os.getenv("BIXOHEROAI_OWNER_API_TOKEN", "")
STATE_DIR = Path(
    os.getenv(
        "DIVA_STATE_DIR",
        str(Path.home() / ".local/state/bixoheroai-diva-telegram"),
    )
)


def diva_headers(user_key: str, role: str = "secondary") -> dict[str, str]:
    # The allowlisted owner Telegram account uses the owner principal and shared
    # Basil Memories. Secondary DIVA accounts retain their own tenant identity.
    if role == "owner":
        if not OWNER_API_TOKEN:
            raise RuntimeError("Owner agent authentication is not configured for DIVA.")
        return {
            "X-BIXOHEROAI-Owner-Token": OWNER_API_TOKEN,
            "X-BIXOHEROAI-Agent": "diva",
        }
    if not DIVA_API_TOKEN:
        return {}
    signature = hmac.new(
        DIVA_API_TOKEN.encode("utf-8"), user_key.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return {
        "X-BIXOHEROAI-Diva-Token": DIVA_API_TOKEN,
        "X-BIXOHEROAI-Diva-User": user_key,
        "X-BIXOHEROAI-Diva-Signature": signature,
    }


STATE_FILE = STATE_DIR / "state.json"
IDENTITY_KEY_FILE = STATE_DIR / "identity.key"
MEDIA_ROOT = Path("/home/basil/BIXOHEROAI/library/media/generated")
MAX_TELEGRAM_TEXT = 3900
MAX_INBOUND_BYTES = 20 * 1024 * 1024
POLL_TIMEOUT_SECONDS = 20
ARCHIVE_DIR = STATE_DIR / "archive"
RECENT_MEDIA_LIMIT = 8
MEDIA_USAGE_FILE = Path("/home/basil/BIXOHEROAI/library/media/.provider-usage.json")


class TelegramAPI:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client
        self.base = f"https://api.telegram.org/bot{BOT_TOKEN}"

    async def call(self, method: str, payload: dict[str, Any] | None = None) -> Any:
        # 429 is throttling, not failure: honour retry_after instead of dropping the
        # message. Never use raise_for_status: the exception text embeds the bot
        # token because the URL contains it, and journald keeps logs.
        for attempt in range(7):
            try:
                response = await self.client.post(f"{self.base}/{method}", json=payload or {})
            except httpx.HTTPError:
                raise RuntimeError("telegram_transport_error") from None
            if response.status_code == 429 and attempt < 6:
                try:
                    retry_after = int((response.json().get("parameters") or {}).get("retry_after", 5))
                except (ValueError, AttributeError):
                    retry_after = 5
                await asyncio.sleep(min(max(retry_after, 1), 60))
                continue
            if response.status_code >= 400:
                try:
                    description = str((response.json() or {}).get("description", ""))[:120]
                except ValueError:
                    description = ""
                raise RuntimeError(f"telegram_http_{response.status_code}:{description}")
            try:
                data = response.json()
            except ValueError:
                raise RuntimeError("telegram_bad_response") from None
            if not data.get("ok"):
                raise RuntimeError(f"Telegram API method failed: {method}")
            return data.get("result")
        raise RuntimeError(f"telegram_rate_limited: {method}")

    async def send(
        self,
        chat_id: int,
        text: str,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str | None = None,
    ) -> Any:
        text = text.strip() or "مش قادر أطلع رد نصي."
        result = None
        for start in range(0, len(text), MAX_TELEGRAM_TEXT):
            payload: dict[str, Any] = {
                "chat_id": chat_id,
                "text": text[start : start + MAX_TELEGRAM_TEXT],
                "disable_web_page_preview": True,
            }
            if parse_mode and start == 0:
                payload["parse_mode"] = parse_mode
            if reply_markup and start == 0:
                payload["reply_markup"] = reply_markup
            result = await self.call("sendMessage", payload)
        return result

    async def send_typing(self, chat_id: int) -> None:
        try:
            await self.call("sendChatAction", {"chat_id": chat_id, "action": "typing"})
        except (RuntimeError, ValueError):
            log.debug("Typing indicator could not be sent.")

    async def send_media(self, chat_id: int, path: Path) -> None:
        suffix = path.suffix.lower()
        if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
            method, field = "sendPhoto", "photo"
        elif suffix == ".mp4":
            method, field = "sendVideo", "video"
        elif suffix in {".mp3", ".m4a", ".ogg", ".oga", ".opus"}:
            method, field = "sendAudio", "audio"
        elif suffix == ".wav":
            method, field = "sendDocument", "document"
        else:
            raise ValueError("Unsupported DIVA media output type")
        if path.stat().st_size > 49 * 1024 * 1024:
            method, field = "sendDocument", "document"
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        with path.open("rb") as stream:
            response = await self.client.post(
                f"{self.base}/{method}",
                data={"chat_id": str(chat_id)},
                files={field: (path.name, stream, mime)},
                timeout=httpx.Timeout(120.0, connect=10.0),
            )
        if response.status_code >= 400:
            raise RuntimeError(f"telegram_media_{response.status_code}")
        payload = response.json()
        if not payload.get("ok"):
            raise RuntimeError(f"Telegram media delivery failed: {method}")

    async def download(self, file_id: str, limit: int = MAX_INBOUND_BYTES) -> bytes:
        info = await self.call("getFile", {"file_id": file_id})
        remote = info.get("file_path") if isinstance(info, dict) else None
        if not remote:
            raise RuntimeError("Telegram did not return a file path.")
        size = int(info.get("file_size") or 0)
        if size > limit:
            raise ValueError("Attachment exceeds the DIVA size limit.")
        url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{remote}"
        response = await self.client.get(url, timeout=httpx.Timeout(120.0, connect=10.0))
        if response.status_code >= 400:
            raise RuntimeError(f"telegram_download_{response.status_code}")
        if len(response.content) > limit:
            raise ValueError("Attachment exceeds the DIVA size limit.")
        return response.content


def _identity_key() -> bytes:
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        fd = os.open(IDENTITY_KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return IDENTITY_KEY_FILE.read_bytes()
    key = os.urandom(32)
    with os.fdopen(fd, "wb") as stream:
        stream.write(key)
        stream.flush()
        os.fsync(stream.fileno())
    return key


def private_user_key(telegram_id: int) -> str:
    digest = hmac.new(
        _identity_key(), str(telegram_id).encode(), hashlib.sha256
    ).hexdigest()
    return f"diva:{digest[:32]}"


def load_state() -> dict[str, Any]:
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        value = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(value, dict):
            value.setdefault("offset", 0)
            value.setdefault("threads", {})
            return value
    except FileNotFoundError, json.JSONDecodeError, OSError:
        pass
    return {"offset": 0, "threads": {}}


def save_state(state: dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = STATE_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state), encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(STATE_FILE)
    STATE_FILE.chmod(0o600)


def archive_turn(
    message: str,
    answer: str,
    result: dict[str, Any],
    state: dict[str, Any],
    user_key: str,
    thread_id: str,
    role: str,
) -> None:
    """Append a complete DIVA turn to the private per-thread archive.

    The archive is the source of continuity that ``conversation_context`` reads
    back into the next request, and it lives inside the adapter state directory so
    it stays writable under the service sandbox and out of the repository.
    """
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "source": "diva_telegram",
        "account_role": role,
        "user_scope": hashlib.sha256(user_key.encode("utf-8")).hexdigest()[:20],
        "thread_id": thread_id,
        "user_message": message,
        "assistant_message": answer,
        "provider": result.get("provider", "unknown"),
        "domain": result.get("domain", "unknown"),
    }
    jsonl = ARCHIVE_DIR / "telegram.jsonl"
    fd = os.open(jsonl, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())

    safe_thread = re.sub(r"[^A-Za-z0-9_.-]", "_", thread_id or "unknown")
    thread_dir = ARCHIVE_DIR / "threads"
    thread_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    md_fd = os.open(thread_dir / f"{safe_thread}.md", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(md_fd, "a", encoding="utf-8") as stream:
        stream.write(
            f"\n## {record['timestamp']}\n\n"
            f"- Provider: `{record['provider']}`\n"
            f"- Domain: `{record['domain']}`\n\n"
            f"### User\n\n{message}\n\n"
            f"### Assistant\n\n{answer}\n\n---\n"
        )
        stream.flush()
        os.fsync(stream.fileno())


def user_media_scope(user_key: str) -> Path | None:
    """Resolve the user's private media folder without following symlinks."""
    folder = MEDIA_ROOT / hashlib.sha256(user_key.encode("utf-8")).hexdigest()[:20]
    if folder.is_symlink():
        return None
    try:
        return folder.resolve(strict=True)
    except OSError:
        return None


def recent_media_files(user_key: str, limit: int = RECENT_MEDIA_LIMIT) -> list[Path]:
    folder = user_media_scope(user_key)
    if folder is None:
        return []
    allowed = {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mp3", ".wav", ".ogg"}
    found: list[Path] = []
    for path in folder.iterdir():
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in allowed:
            continue
        try:
            path.resolve().relative_to(folder)
        except (OSError, ValueError):
            continue
        found.append(path)
    found.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    return found[:limit]


def media_usage_summary() -> str:
    try:
        state = json.loads(MEDIA_USAGE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "لا يوجد سجل استخدام وسائط لليوم."
    counts = state.get("counts") or {}
    if not counts:
        return "لا يوجد استخدام وسائط مسجل لليوم."
    labels = {
        "pollinations": "صور (SANA)",
        "flux_space": "صور (FLUX)",
        "ltx_space": "فيديو (LTX)",
        "gemini_tts": "صوت (Gemini)",
        "edge_tts": "صوت (Edge)",
        "local_whisper": "تفريغ محلي",
        "gemini_vision": "فهم صور",
    }
    lines = [f"استخدام وسائط اليوم ({state.get('date', '—')}):"]
    for name, used in sorted(counts.items(), key=lambda item: -int(item[1])):
        lines.append(f"• {labels.get(name, name)}: {int(used)}")
    return "\n".join(lines)


def account_role(telegram_id: int) -> str | None:
    if telegram_id == OWNER_ID:
        return "owner"
    if telegram_id in SECONDARY_IDS:
        return "secondary"
    return None


def extract_private_media(answer: str, user_key: str) -> tuple[str, list[Path]]:
    """Extract only DIVA assets inside the authenticated user's private media folder."""
    scope = hashlib.sha256(user_key.encode("utf-8")).hexdigest()[:20]
    marker = re.compile(r"(?m)^MEDIA_FILE:\s*(.+?)\s*$")
    media_dir = MEDIA_ROOT / scope
    if media_dir.is_symlink():
        return marker.sub("", answer).strip(), []
    media_dir = media_dir.resolve()
    accepted: list[Path] = []
    for match in marker.finditer(answer):
        raw = Path(match.group(1).strip())
        if raw.is_symlink():
            continue
        try:
            resolved = raw.resolve(strict=True)
            resolved.relative_to(media_dir)
        except (OSError, ValueError):
            continue
        if resolved.is_file() and resolved.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mp3", ".wav"}:
            accepted.append(resolved)
    clean = marker.sub("", answer).strip()
    return clean, accepted


async def inspect_incoming_media(
    api: TelegramAPI, user_key: str, filename: str, mime: str, data: bytes, kind: str,
    role: str = "secondary",
) -> dict[str, Any]:
    """Ask the orchestrator to transcribe/describe an inbound attachment."""
    response = await api.client.post(
        f"{ORCHESTRATOR_URL}/v1/diva/media/inspect",
        headers=diva_headers(user_key, role),
        data={"kind": kind, "language": "ar", "question": ""},
        files={"file": (filename, data, mime)},
        timeout=httpx.Timeout(600.0, connect=5.0),
    )
    response.raise_for_status()
    return response.json()


def _extract_attachment(message: dict[str, Any]) -> tuple[str, str, str, str] | None:
    """Return (file_id, filename, mime, kind) for a supported inbound attachment."""
    voice = message.get("voice")
    if isinstance(voice, dict) and voice.get("file_id"):
        return str(voice["file_id"]), "voice.ogg", "audio/ogg", "audio"
    audio = message.get("audio")
    if isinstance(audio, dict) and audio.get("file_id"):
        return (
            str(audio["file_id"]),
            audio.get("file_name") or "audio.mp3",
            audio.get("mime_type") or "audio/mpeg",
            "audio",
        )
    document = message.get("document")
    if isinstance(document, dict) and document.get("file_id"):
        mime = document.get("mime_type") or ""
        filename = document.get("file_name") or "attachment"
        if mime.startswith(("image/", "audio/")):
            return (
                str(document["file_id"]),
                filename,
                mime,
                "image" if mime.startswith("image/") else "audio",
            )
        if Path(filename).suffix.lower() in document_text.SUPPORTED_SUFFIXES:
            return str(document["file_id"]), filename, mime, "document"
        return None
    photo = message.get("photo")
    if isinstance(photo, list) and photo:
        best = max((item for item in photo if isinstance(item, dict)), key=lambda item: item.get("file_size") or 0)
        if best.get("file_id"):
            return str(best["file_id"]), "photo.jpg", "image/jpeg", "image"
    return None


def _is_private(message: dict[str, Any]) -> bool:
    sender = message.get("from") or {}
    chat = message.get("chat") or {}
    return (
        chat.get("type") == "private"
        and isinstance(sender.get("id"), int)
        and sender.get("id") == chat.get("id")
    )


async def _owner_pending_approvals(api: TelegramAPI) -> list[dict[str, Any]]:
    """Read the owner approval inbox; only the owner principal can call this."""
    response = await api.client.get(
        f"{ORCHESTRATOR_URL}/v1/agent/approvals",
        headers=diva_headers("basil", "owner"),
        timeout=httpx.Timeout(30.0, connect=5.0),
    )
    if response.status_code == 404:
        return []
    response.raise_for_status()
    return list((response.json() or {}).get("approvals") or [])


async def _approval_code_for_thread(api: TelegramAPI, thread_id: str) -> str:
    if not thread_id:
        return ""
    try:
        for item in await _owner_pending_approvals(api):
            if str(item.get("thread_id") or "") == thread_id:
                return str(item.get("code") or "")
    except (httpx.HTTPError, ValueError, RuntimeError):
        log.warning("Could not read the owner approval inbox.")
    return ""


def _approval_keyboard(code: str) -> dict[str, Any]:
    return {
        "inline_keyboard": [[
            {"text": "✅ موافقة", "callback_data": f"apv:{code}:y"},
            {"text": "❌ رفض", "callback_data": f"apv:{code}:n"},
        ]]
    }


async def _decide_owner_approval(
    api: TelegramAPI, chat_id: int, code: str, approved: bool
) -> None:
    """Resume an owner approval from the DIVA chat, with the owner token only."""
    code = (code or "").strip().lower()
    if not code:
        await api.send(chat_id, "استخدم /approvals لعرض الأكواد، ثم /approve الكود.")
        return
    try:
        response = await api.client.post(
            f"{ORCHESTRATOR_URL}/v1/agent/approvals/{code}/decide",
            json={"approved": approved},
            headers=diva_headers("basil", "owner"),
            timeout=httpx.Timeout(300.0, connect=5.0),
        )
        if response.status_code == 404:
            await api.send(chat_id, "انتهت صلاحية كود الموافقة أو استُخدم بالفعل. لم يتم تنفيذ قرار جديد.")
            return
        if response.status_code == 403:
            await api.send(chat_id, "هذا الطلب غير قابل للموافقة من ديفا. لم يتم تنفيذ أي تغيير.")
            return
        response.raise_for_status()
        answer = str((response.json() or {}).get("answer") or "").strip()
        note = "تمت الموافقة واكتملت العملية." if approved else "تم الرفض ولم يُنفَّذ شيء."
        if answer:
            note += "\n\n" + answer[:2800]
        await api.send(chat_id, note)
    except httpx.HTTPStatusError as exc:
        log.error("DIVA approval endpoint returned HTTP %s.", exc.response.status_code)
        await api.send(chat_id, "تعذر استكمال العملية بعد القرار. راجع /approvals قبل المحاولة مرة أخرى.")
    except (httpx.HTTPError, ValueError, RuntimeError):
        log.error("DIVA approval request failed.")
        await api.send(chat_id, "تعذر الاتصال بخدمة الموافقات. العملية ما زالت معلقة.")


async def handle_message(
    api: TelegramAPI, message: dict[str, Any], state: dict[str, Any]
) -> None:
    sender = message.get("from") or {}
    chat = message.get("chat") or {}
    sender_id = sender.get("id")
    chat_id = chat.get("id")
    if (
        not _is_private(message)
        or not isinstance(sender_id, int)
        or not isinstance(chat_id, int)
    ):
        return

    text = message.get("text")
    command = (
        text.strip().split(maxsplit=1)[0].split("@", 1)[0].lower()
        if isinstance(text, str) and text.strip()
        else ""
    )

    # Identity lookup reveals only the sender's own Telegram ID. It grants no access.
    if command == "/id":
        await api.send(chat_id, f"رقم حسابك في تيليجرام: {sender_id}")
        return

    role = account_role(sender_id)
    if role is None:
        if command in {"/start", "/help"}:
            await api.send(
                chat_id, "DIVA خاصة بحسابات محددة. ابعت /id لمالك النظام عشان يضيف حسابك."
            )
        return

    user_key = private_user_key(sender_id)
    preferred = state.setdefault("preferred_agents", {}).get(user_key)

    if command in {"/approvals", "/موافقات"}:
        if role != "owner":
            await api.send(chat_id, "الموافقات متاحة للمالك فقط.")
            return
        try:
            items = await _owner_pending_approvals(api)
        except (httpx.HTTPError, ValueError, RuntimeError):
            await api.send(chat_id, "تعذر قراءة صندوق الموافقات الآن.")
            return
        if not items:
            await api.send(chat_id, "مفيش موافقات معلقة حاليًا.")
            return
        lines = ["طلبات الموافقة المعلقة:", ""]
        for item in items[:10]:
            age = int(item.get("age_seconds") or 0)
            lines.append(f"• {item.get('code')} — {item.get('domain') or '—'} — {age // 60} دقيقة")
            reason = str(item.get("reason") or "").strip()
            if reason:
                lines.append(f"  {reason[:180]}")
        lines.append("\nللموافقة: /approve الكود · للرفض: /reject الكود")
        await api.send(chat_id, "\n".join(lines))
        return

    if command in {"/approve", "/reject"}:
        if role != "owner":
            await api.send(chat_id, "الموافقات متاحة للمالك فقط.")
            return
        code_argument = text.partition(" ")[2].strip().lower()
        if not code_argument:
            await api.send(chat_id, "استخدم /approvals لعرض الأكواد، ثم /approve الكود أو /reject الكود.")
            return
        await _decide_owner_approval(api, chat_id, code_argument, command == "/approve")
        return

    if command == "/menu":
        await api.send(
            chat_id,
            BOT_MENU.menu_text(BOT_MENU_PROFILE, role, preferred),
            reply_markup=BOT_MENU.menu_keyboard(BOT_MENU_PROFILE, role),
        )
        return
    if command in {"/start", "/help"}:
        if role == "owner":
            access = (
                "كمالك، أوامرك تمر على BASILLIO وكل الوكلاء والأدوات متاحة لك عبر ديفا، "
                "وأي فعل مدمّر يحتاج موافقة صريحة منك ولقطة استرجاع.\n"
            )
        else:
            access = (
                "حسابك الثانوي محدود بأدوات ديفا الآمنة، ولا يصل إلى ملفات المالك أو أسراره.\n"
            )
        await api.send(
            chat_id,
            "أنا ديفا، واجهة التواصل اليومية للبحث والأخبار والمحتوى والإبداع. طلبات المالك بتمر أولًا على BASILLIO للتوجيه والتنسيق مع الوكيل المختص.\n"
            "ابعتلي رسالة صوتية وأنا أفرّغها وأقدر أنفّذ منها طلب إنشاء صورة أو فيديو، أو ابعت صورة وأنا أقرأها وأوصفها.\n"
            + access
            + "/menu — قائمة الوكلاء بالأزرار\n"
            "/status — حالة الحساب واستخدام الوسائط\n"
            "/files — آخر ملفاتك مع إعادة الإرسال\n"
            "/new — بدء محادثة جديدة\n"
            "/approvals — طلبات الموافقة المعلقة (للمالك)\n"
            "/approve الكود — موافقة (للمالك)\n"
            "/reject الكود — رفض (للمالك)\n"
            "/id — عرض رقم حسابك",
        )
        return

    if command == "/new":
        state["threads"][user_key] = f"diva-{user_key}-{uuid.uuid4()}"
        save_state(state)
        await api.send(chat_id, "بدأنا محادثة جديدة خاصة بحسابك.")
        return

    if command in {"/status", "/حالة"}:
        thread_id = state["threads"].setdefault(user_key, f"diva-{user_key}")
        health = "غير معروف"
        try:
            probe = await api.client.get(f"{ORCHESTRATOR_URL}/health", timeout=5.0)
            health = (probe.json() or {}).get("status", "?") if probe.status_code == 200 else f"HTTP {probe.status_code}"
        except (httpx.HTTPError, ValueError):
            health = "غير متاح"
        files = recent_media_files(user_key)
        access_line = (
            "• الصلاحية: المالك — كل الوكلاء والأدوات متاحة؛ الأفعال المدمّرة بموافقة صريحة\n"
            if role == "owner"
            else "• الصلاحية: مستخدم ثانوي — أدوات ديفا الآمنة فقط\n"
        )
        await api.send(
            chat_id,
            "حالة ديفا:\n"
            f"• حسابك: {'المالك' if role == 'owner' else 'مستخدم ثانوي'}\n"
            + access_line
            + f"• المحادثة الحالية: {thread_id[-12:]}\n"
            f"• خدمة التنسيق: {health}\n"
            f"• ملفاتك المحفوظة: {len(files)}\n"
            "• الصور والصوت مجانيان افتراضيًا، والفيديو يحتاج توكن Hugging Face مجاني.\n\n"
            + media_usage_summary(),
        )
        return

    if command in {"/files", "/ملفات"}:
        files = recent_media_files(user_key)
        if not files:
            await api.send(chat_id, "لسه مفيش ملفات وسائط في حسابك. اطلب صورة أو تعليق صوتي أو فيديو الأول.")
            return
        rows: list[list[dict[str, str]]] = []
        for index, path in enumerate(files):
            stamp = datetime.fromtimestamp(path.stat().st_mtime, UTC).strftime("%m-%d %H:%M")
            rows.append([{"text": f"{path.suffix[1:].upper()} · {stamp}", "callback_data": f"file:{index}"}])
        await api.send(
            chat_id,
            "آخر ملفاتك. دوس على أي ملف لإعادة إرساله:",
            reply_markup={"inline_keyboard": rows},
        )
        state.setdefault("file_lists", {})[user_key] = [str(path) for path in files]
        save_state(state)
        return

    attachment = _extract_attachment(message)
    if attachment is not None:
        file_id, filename, mime, kind = attachment
        caption = (message.get("caption") or "").strip()
        try:
            payload = await api.download(file_id)
            if kind == "document":
                document = document_text.extract_document(filename, payload)
                text = document.model_text(caption)
                log.info(
                    "Document read: kind=%s chars=%s parts=%s truncated=%s",
                    document.kind, document.chars, len(document.parts), document.truncated,
                )
            else:
                analysis = await inspect_incoming_media(
                    api, user_key, filename, mime, payload, kind, role
                )
                body = (analysis.get("text") or "").strip()
                if kind == "audio":
                    composed = f"[رسالة صوتية من المستخدم — تفريغ تلقائي]\n{body}"
                else:
                    composed = f"[صورة أرسلها المستخدم — قراءة تلقائية]\n{body}"
                if caption:
                    composed += f"\nتعليق المستخدم على المرفق: {caption}"
                composed += "\nمسار المرفق في مساحة حسابك: " + str(analysis.get("path", ""))
                text = composed
        except ValueError as exc:
            await api.send(chat_id, str(exc))
            return
        except httpx.HTTPStatusError as exc:
            log.error("Media inspection returned HTTP %s.", exc.response.status_code)
            await api.send(chat_id, "وصلني الملف لكن تحليله فشل مؤقتًا. جرّب تاني أو ابعته كملف نصي/صورة أوضح.")
            return
        except (httpx.HTTPError, RuntimeError) as exc:
            log.error("Media download failed (%s).", type(exc).__name__)
            await api.send(chat_id, "تعذر تنزيل المرفق من تيليجرام. جرّب تاني بعد شوية.")
            return

    if not isinstance(text, str) or not text.strip():
        await api.send(
            chat_id,
            "بدعم النص والرسائل الصوتية والصور وملفات TXT وMD وPDF وDOCX وCSV وXLSX.",
        )
        return

    text = text.strip()
    thread_id = state["threads"].setdefault(user_key, f"diva-{user_key}")
    payload = {
        "message": text,
        "thread_id": thread_id,
    }
    # Continuity comes only from this thread's own archive file, so a secondary
    # account can never see another tenant's transcript.
    history = conversation_context.history_records(
        thread_id, limit=conversation_context.TRANSCRIPT_TURNS, archive_dir=ARCHIVE_DIR
    )
    if history:
        payload["history"] = history
    if role == "owner":
        payload["entry_agent"] = "diva"
        mapped = MENU_AGENT_DOMAIN.get(preferred) if preferred else None
        if mapped:
            # Routing hint from the owner's menu choice; permissions are unchanged.
            payload["domain"] = mapped
    typing = getattr(api, "send_typing", None)
    if typing is not None:
        await typing(chat_id)
    try:
        # The owner's DIVA inbox enters through the BASILLIO control plane. The
        # orchestrator keeps ordinary chat/creative work in DIVA's own persona and
        # sends tool-backed tasks to the supervisor; secondary DIVA tenants remain
        # isolated and continue using the direct DIVA endpoint.
        if role == "owner":
            endpoint = f"{ORCHESTRATOR_URL}/v1/basillio/run"
            request_headers = diva_headers(user_key, role)
        else:
            endpoint = f"{ORCHESTRATOR_URL}/v1/agent/run"
            request_headers = diva_headers(user_key, role)
        response = None
        for attempt in range(6):
            try:
                response = await api.client.post(
                    endpoint,
                    json=payload,
                    headers=request_headers,
                    timeout=httpx.Timeout(960.0, connect=5.0),
                )
                break
            except (httpx.ConnectError, httpx.ConnectTimeout):
                # Only retry a connection failure: the request never reached the
                # orchestrator, so a duplicate turn cannot be created.
                if attempt == 5:
                    raise
                await asyncio.sleep(min(2 ** attempt, 10))
        response.raise_for_status()
        envelope = response.json()
        result = envelope.get("result", envelope) if role == "owner" else envelope
        answer = result.get("answer") or "مش قادر أطلع رد واضح."
        approval_code = ""
        if result.get("requires_approval"):
            reason = result.get("approval_reason") or "الطلب محتاج موافقة."
            answer += f"\n\nمحتاج موافقة قبل أي تنفيذ: {reason}"
            if role == "owner":
                approval_code = await _approval_code_for_thread(api, str(result.get("thread_id") or thread_id))
                if approval_code:
                    answer += (
                        f"\n\nللموافقة: /approve {approval_code}\n"
                        f"للرفض: /reject {approval_code}"
                    )
        clean_answer, media_files = extract_private_media(answer, "basil" if role == "owner" else user_key)
        try:
            archive_turn(text, clean_answer, result, state, user_key, thread_id, role)
        except Exception:
            log.exception("Could not archive the DIVA conversation turn.")
        await api.send(
            chat_id,
            clean_answer,
            reply_markup=_approval_keyboard(approval_code) if approval_code else None,
        )
        for media_path in media_files:
            try:
                await api.send_media(chat_id, media_path)
            except (OSError, httpx.HTTPError, RuntimeError, ValueError) as exc:
                log.error("DIVA media delivery failed (%s).", type(exc).__name__)
                await api.send(chat_id, "تم إنشاء الملف، لكن تعذر إرساله كمرفق. اطلب مسار الملف أو جرّب تاني.")
    except httpx.TimeoutException:
        await api.send(chat_id, "الطلب أخد وقت أطول من المتوقع. جرّب تاني بعد دقيقة.")
    except httpx.HTTPStatusError as exc:
        log.error("Orchestrator returned HTTP %s.", exc.response.status_code)
        await api.send(chat_id, "حصل خطأ مؤقت في الخدمة. حاول تاني بعد شوية.")
    except (httpx.HTTPError, ValueError, RuntimeError) as exc:
        log.error("Request processing failed (%s).", type(exc).__name__)
        await api.send(chat_id, "حصل خطأ اتصال مؤقت. حاول تاني.")


MENU_AGENT_DOMAIN = {
    "diva": "content_design",
    "wavica": "accounting",
    "sira": "sira",
    "bixo": "coding",
    "niro": "niro",
    "vira": "vira",
    "tiro": "trading",
    "fino": "fino",
    "basillio": None,
}


async def handle_callback(api: TelegramAPI, callback: dict[str, Any], state: dict[str, Any]) -> None:
    """Handle inline menu taps for any allowlisted account.

    Taps only route the next message or re-send a file the caller already owns;
    they never grant a tool or reveal another tenant's data.
    """
    sender = callback.get("from") or {}
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    sender_id = sender.get("id")
    chat_id = chat.get("id")
    role = account_role(sender_id) if isinstance(sender_id, int) else None
    if role is None or not isinstance(chat_id, int):
        await api.call("answerCallbackQuery", {
            "callback_query_id": callback.get("id"), "text": "غير مصرح.", "show_alert": True,
        })
        return
    user_key = private_user_key(sender_id)
    data = str(callback.get("data") or "")
    answer = lambda text: api.call("answerCallbackQuery", {"callback_query_id": callback.get("id"), "text": text})

    if data.startswith("apv:"):
        if role != "owner":
            await answer("الموافقات متاحة للمالك فقط.")
            return
        parts = data.split(":")
        if len(parts) != 3 or parts[2] not in {"y", "n"}:
            await answer("طلب موافقة غير صالح.")
            return
        await answer("جاري تسجيل القرار…")
        await _decide_owner_approval(api, chat_id, parts[1], parts[2] == "y")
        return

    if data.startswith("file:"):
        stored = (state.get("file_lists") or {}).get(user_key) or []
        try:
            index = int(data.split(":", 1)[1])
        except ValueError:
            index = -1
        folder = user_media_scope(user_key)
        target = Path(stored[index]) if 0 <= index < len(stored) else None
        try:
            resolved = target.resolve(strict=True) if target else None
            if resolved is None or folder is None or resolved.is_symlink():
                raise ValueError("stale")
            resolved.relative_to(folder)
        except (OSError, ValueError):
            await answer("الملف مش متاح، اطلب /files من جديد.")
            return
        await answer("جاري الإرسال…")
        try:
            await api.send_media(chat_id, resolved)
        except (OSError, httpx.HTTPError, RuntimeError, ValueError):
            await api.send(chat_id, "تعذر إرسال الملف. جرّب تاني.")
        return

    if not data.startswith("pick:"):
        await answer("اختيار غير معروف.")
        return
    choice = data.split(":", 1)[1]
    if choice == "menu":
        preferred = (state.get("preferred_agents") or {}).get(user_key)
        await api.call("editMessageText", {
            "chat_id": chat_id,
            "message_id": message.get("message_id"),
            "text": BOT_MENU.menu_text(BOT_MENU_PROFILE, role, preferred),
            "reply_markup": BOT_MENU.menu_keyboard(BOT_MENU_PROFILE, role),
            "disable_web_page_preview": True,
        })
        await answer("القائمة")
        return
    allowed = set(BOT_MENU.allowed_agents(BOT_MENU_PROFILE, role))
    if choice not in allowed or choice not in BOT_MENU.MENU:
        await answer("الوكيل غير متاح لهذا الحساب.")
        return
    state.setdefault("preferred_agents", {})[user_key] = choice
    save_state(state)
    await api.call("editMessageText", {
        "chat_id": chat_id,
        "message_id": message.get("message_id"),
        "text": BOT_MENU.agent_card(choice),
        "disable_web_page_preview": True,
    })
    await answer(f"تم اختيار {BOT_MENU.MENU[choice].title}")


async def main() -> None:
    if not DIVA_API_TOKEN:
        raise RuntimeError(
            "BIXOHEROAI_DIVA_API_TOKEN is required for the orchestrator connection."
        )
    if OWNER_ID <= 0 or any(value <= 0 for value in SECONDARY_IDS):
        raise RuntimeError("DIVA Telegram IDs must be positive numeric IDs.")
    if OWNER_ID in SECONDARY_IDS:
        SECONDARY_IDS.discard(OWNER_ID)

    state = load_state()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass

    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0)) as client:
        api = TelegramAPI(client)
        try:
            await api.call("getMe")
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            log.error("Telegram getMe startup check failed (%s).", type(exc).__name__)
            return
        try:
            health = await client.get(f"{ORCHESTRATOR_URL}/health", timeout=5.0)
            health.raise_for_status()
        except httpx.HTTPError as exc:
            log.error(
                "Orchestrator health startup check failed (%s).", type(exc).__name__
            )
            return

        log.info("DIVA Telegram adapter online; private allowlist enabled.")
        log.info("Orchestrator health check passed.")
        while not stop.is_set():
            try:
                updates = await api.call(
                    "getUpdates",
                    {
                        "offset": int(state.get("offset", 0)),
                        "timeout": POLL_TIMEOUT_SECONDS,
                        "allowed_updates": ["message", "callback_query"],
                    },
                )
                for update in updates:
                    update_id = int(update["update_id"])
                    message = update.get("message")
                    if isinstance(message, dict):
                        await handle_message(api, message, state)
                    callback = update.get("callback_query")
                    if isinstance(callback, dict):
                        await handle_callback(api, callback, state)
                    state["offset"] = update_id + 1
                    save_state(state)
            except (httpx.HTTPError, RuntimeError, ValueError, KeyError) as exc:
                log.error(
                    "Polling cycle failed (%s); retrying shortly.", type(exc).__name__
                )
                try:
                    await asyncio.wait_for(stop.wait(), timeout=5.0)
                except TimeoutError:
                    pass

    log.info("DIVA Telegram adapter stopped.")


if __name__ == "__main__":
    asyncio.run(main())
