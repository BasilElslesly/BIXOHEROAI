"""BIXO/DIVA owner-family web chat with account-based authentication.

Authentication model:
- Accounts live in PostgreSQL (``bixo_accounts``): email + PBKDF2 password.
- The owner account is the one whose email matches the configured owner
  allowlist email AND whose Telegram account is linked through a one-time code
  confirmed by the owner Telegram bot. Before linking, the account is
  ``pending_owner`` and may only start the link and change its password.
- Family accounts are ``diva``: they chat with DIVA, never BIXO, never owner
  memory, never owner tools.
- Google OAuth is implemented but fails closed until owner-issued client
  credentials are configured via environment variables.
- No owner API token ever reaches the browser; the web process keeps it
  server-side and uses it only for loopback calls to the orchestrator.
- Temporary local-owner mode: POST /api/local-session can mint the same signed
  account cookie for a direct loopback browser when the configured owner
  account exists, is enabled, and is Telegram-linked. There is no password
  prompt and no new session store. This deliberately trusts any process on the
  owner's Linux account; it is not protection against local malware.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import mimetypes
import os
import secrets
import subprocess
import sys
import time
import uuid
from base64 import urlsafe_b64encode
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import psycopg
from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

ROOT = Path("/home/basil/BIXOHEROAI")
ORCHESTRATOR = ROOT / "core/agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

for env_file in (
    Path.home() / ".config/bixoheroai/gemini.env",
    Path.home() / ".config/bixoheroai/owner-api.env",
    Path.home() / ".config/bixoheroai/internal-api.env",
    Path.home() / ".config/bixoheroai/web-chat.env",
):
    load_dotenv(env_file, override=False)

os.environ.setdefault("BIXOHEROAI_DATABASE_URL", "postgresql:///bixoheroai_orchestrator?user=basil")
os.environ.setdefault("BIXOHEROAI_OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1")
os.environ.setdefault("BIXOHEROAI_MEMORY_EMBEDDING_TIMEOUT_SECONDS", "8")

from app import identity
from app.config import Settings
from app.memory import search_memories

try:
    from apps.assistant import document_text
except ImportError:  # script execution: this directory is on sys.path
    import document_text

settings = Settings()
OWNER_TOKEN = os.getenv("BIXOHEROAI_OWNER_API_TOKEN", "")
DIVA_TOKEN = os.getenv("BIXOHEROAI_WEB_DIVA_TOKEN", "")
DATABASE_URL = settings.database_url or "postgresql:///bixoheroai_orchestrator?user=basil"
HTML_FILE = Path(__file__).with_name("web_chat.html")
VAULT_FILE = Path(__file__).with_name("vault.html")
BROWSER_FILE = Path(__file__).with_name("browser.html")
CAPABILITIES_FILE = Path(__file__).with_name("capabilities.html")
ACCOUNTS_FILE = Path(__file__).with_name("accounts.html")
VAULT_KEY_FILE = Path.home() / ".config" / "bixoheroai" / "vault.key"
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
MAX_VIDEO_BYTES = 15 * 1024 * 1024
MAX_ATTACHMENT_CHARS = 20000
TEXT_ATTACHMENT_SUFFIXES = {
    ".txt", ".md", ".markdown", ".csv", ".json", ".jsonl", ".log", ".yaml", ".yml",
    ".xml", ".html", ".htm", ".css", ".js", ".ts", ".py", ".ini", ".conf", ".sql", ".toml",
}
IMAGE_ATTACHMENT_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
AUDIO_ATTACHMENT_SUFFIXES = {".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac"}
VIDEO_ATTACHMENT_SUFFIXES = {".mp4", ".mov", ".webm", ".m4v"}

COOKIE_NAME = "bixo_web_session"
DEFAULT_SESSION_TTL_SECONDS = 12 * 60 * 60
MAX_LOGIN_FAILURES = 5
LOCKOUT_SECONDS = 300
LEGACY_WEB_PASSWORD = os.getenv("BIXOHEROAI_WEB_PASSWORD", "")
OWNER_WEB_EMAIL = os.getenv("BIXOHEROAI_OWNER_WEB_EMAIL", "basil@bixo.local").strip().casefold()


def _mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    if not domain:
        return "***"
    shown = local[:2] if len(local) <= 2 else local[:3]
    return f"{shown}***@{domain}"


def _database_url() -> str:
    return DATABASE_URL


def _session_secret() -> str:
    return os.getenv("BIXOHEROAI_WEB_SESSION_SECRET", "")


def _session_ttl() -> int:
    raw = os.getenv("BIXOHEROAI_WEB_SESSION_TTL_SECONDS", "")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_SESSION_TTL_SECONDS
    return value if 300 <= value <= 7 * 24 * 60 * 60 else DEFAULT_SESSION_TTL_SECONDS


_login_failures: dict[str, tuple[int, float]] = {}


def _client_key(request: Request, email: str = "") -> str:
    host = request.client.host if request.client and request.client.host else "unknown"
    return f"{host}:{email.casefold()}"


def _lockout_remaining(key: str) -> float:
    count, last_failure = _login_failures.get(key, (0, 0.0))
    if count < MAX_LOGIN_FAILURES:
        return 0.0
    remaining = LOCKOUT_SECONDS - (time.time() - last_failure)
    if remaining <= 0:
        _login_failures.pop(key, None)
        return 0.0
    return remaining


def _register_failure(key: str) -> None:
    count, _ = _login_failures.get(key, (0, 0.0))
    _login_failures[key] = (count + 1, time.time())


async def _maybe_bootstrap_owner_account() -> None:
    """Seed the pending-owner account from the legacy shared web password once."""
    if not LEGACY_WEB_PASSWORD:
        return
    if await identity.accounts_count(_database_url()) > 0:
        return
    try:
        await identity.create_or_refresh_bootstrap_account(
            _database_url(), OWNER_WEB_EMAIL, LEGACY_WEB_PASSWORD
        )
    except (ValueError, RuntimeError, psycopg.Error):
        pass  # bootstrap is best-effort; explicit registration remains available


async def authenticate(email: str, password: str) -> identity.Account:
    try:
        return await identity.verify_login(_database_url(), email, password)
    except (ValueError, psycopg.errors.InvalidPassword) as exc:
        if isinstance(exc, ValueError):
            raise
        raise ValueError("البريد الإلكتروني أو كلمة المرور غير صحيحة.") from exc


def set_session_cookie(response: Response, account: identity.Account, secure: bool) -> None:
    token = identity.issue_session_token(account.id, _session_secret(), _session_ttl())
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=_session_ttl(),
        httponly=True,
        samesite="strict",
        secure=secure,
        path="/",
    )


async def account_from_request(request: Request) -> identity.Account | None:
    # Loopback is a network location, not an identity. Every request must present
    # a valid, unexpired server-signed session cookie.
    account_id = identity.parse_session_token(request.cookies.get(COOKIE_NAME), _session_secret())
    if not account_id:
        return None
    account = await identity.get_account_by_id(_database_url(), account_id)
    if not account or account.disabled:
        return None
    return account


def _is_direct_loopback_request(request: Request) -> bool:
    """True only for a browser/process talking directly over loopback.

    A local reverse proxy would make a remote visitor look like 127.0.0.1. Any
    forwarding header is therefore treated as a proxy and rejected. The
    Fetch-Metadata check also blocks cross-site subresource/CSRF attempts; a
    direct typed URL sends ``none`` and the page's own fetch sends ``same-origin``.
    """
    if any(request.headers.get(name) for name in ("forwarded", "x-forwarded-for", "x-real-ip")):
        return False
    client_host = request.client.host if request.client and request.client.host else ""
    try:
        if not ipaddress.ip_address(client_host).is_loopback:
            return False
    except ValueError:
        return False
    fetch_site = request.headers.get("sec-fetch-site", "").strip().casefold()
    return not fetch_site or fetch_site in {"same-origin", "none"}


def _session_payload(account: identity.Account | None) -> dict[str, object]:
    return {
        "authenticated": account is not None,
        "role": account.role if account else None,
        "email_masked": _mask_email(account.email) if account else None,
        "telegram_linked": bool(account and account.telegram_user_id),
        "diva_available": bool(DIVA_TOKEN),
    }


async def require_session(request: Request) -> identity.Account:
    account = await account_from_request(request)
    if not account:
        if not _session_secret():
            raise HTTPException(503, "Web session signing is not configured.")
        raise HTTPException(401, "Authentication required.")
    return account


async def require_owner_session(account: identity.Account = Depends(require_session)) -> identity.Account:
    if account.role != "owner":
        raise HTTPException(403, "هذه الصلاحية للمالك فقط بعد ربط تليجرام.")
    return account


async def _owner_check_for_command_center(request: Request) -> identity.Account | None:
    """Same cookie/session rules as the rest of the app; no second auth path."""
    return await account_from_request(request)


async def require_diva_session(account: identity.Account = Depends(require_session)) -> identity.Account:
    if account.role != "diva" or not account.diva_user:
        raise HTTPException(403, "هذا الدخول للواجهة العائلية فقط.")
    return account


def orchestrator_url() -> str:
    return os.getenv("BIXOHEROAI_WEB_ORCHESTRATOR_URL", "http://127.0.0.1:8034").rstrip("/")


def _diva_headers(account: identity.Account) -> dict[str, str]:
    if not DIVA_TOKEN:
        raise HTTPException(503, "DIVA web access is not configured (BIXOHEROAI_WEB_DIVA_TOKEN).")
    signature = hmac.new(DIVA_TOKEN.encode(), account.diva_user.encode(), hashlib.sha256).hexdigest()
    return {
        "X-BIXOHEROAI-DIVA-Token": DIVA_TOKEN,
        "X-BIXOHEROAI-DIVA-User": account.diva_user,
        "X-BIXOHEROAI-DIVA-Signature": signature,
    }


async def _lifespan(app: FastAPI):
    try:
        await identity.ensure_tables(_database_url())
    except Exception as exc:
        import logging

        logging.getLogger("bixoheroai.web").warning("Identity tables setup failed (%s).", type(exc).__name__)
    yield


app = FastAPI(title="BIXO Web Chat", version="0.3.0", docs_url=None, redoc_url=None, lifespan=_lifespan)
log = logging.getLogger("bixoheroai.web")

_LOCAL_WEB_HOSTS = {"127.0.0.1", "localhost", "::1"}
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@app.middleware("http")
async def enforce_local_host_and_same_origin(request: Request, call_next):
    """Keep the owner web surface local and reject cross-origin browser writes."""
    request_host = (request.url.hostname or "").strip("[]").casefold()
    request_port = request.url.port
    if request_host not in _LOCAL_WEB_HOSTS or request_port not in {None, 8035}:
        return JSONResponse({"detail": "Invalid local web host."}, status_code=400)

    if request.method.upper() in _UNSAFE_METHODS:
        origin = request.headers.get("origin")
        if origin:
            try:
                parsed = urlsplit(origin)
                origin_host = (parsed.hostname or "").strip("[]").casefold()
                origin_port = parsed.port
            except ValueError:
                return JSONResponse({"detail": "Invalid request origin."}, status_code=403)
            if (
                parsed.scheme != request.url.scheme
                or origin_host != request_host
                or origin_port != request_port
            ):
                return JSONResponse({"detail": "Cross-origin request rejected."}, status_code=403)
        else:
            fetch_site = request.headers.get("sec-fetch-site", "").casefold()
            if fetch_site and fetch_site not in {"same-origin", "none"}:
                return JSONResponse({"detail": "Cross-origin request rejected."}, status_code=403)
    return await call_next(request)

# Command Center: the owner's primary surface. It reuses this app's session auth.
try:
    import command_center
except ImportError:  # pragma: no cover
    command_center = None

try:
    import hud
except ImportError:  # pragma: no cover
    hud = None

if command_center is not None:
    command_center.configure(_owner_check_for_command_center)
    app.include_router(command_center.router)

if hud is not None and command_center is not None:
    # Same module instance and same owner gate as the Command Center.
    hud.configure(command_center)
    app.include_router(hud.router)


class ChatInput(BaseModel):
    message: str = Field(min_length=1, max_length=30000)
    thread_id: str = Field(min_length=1, max_length=100)
    include_memory: bool = False
    # What the person actually sees in the channel (without extracted attachment
    # text). Used only for the owner-facing transcript, never for the model input.
    display_message: str | None = Field(default=None, max_length=30000)
    # Idempotency key so a retried browser request cannot duplicate transcript rows.
    client_message_id: str | None = Field(default=None, max_length=100)


class MemorySearchInput(BaseModel):
    query: str = Field(min_length=1, max_length=2000)


class BrowserOpenInput(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


class LoginInput(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=512)


class RegisterInput(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=512)
    invite_code: str = Field(default="", max_length=128)


class PasswordChangeInput(BaseModel):
    current_password: str = Field(min_length=1, max_length=512)
    new_password: str = Field(min_length=8, max_length=512)


@app.get("/", response_class=HTMLResponse)
async def home():
    return HTML_FILE.read_text(encoding="utf-8")


@app.get("/accounts", response_class=HTMLResponse)
async def accounts_page(request: Request):
    account = await account_from_request(request)
    if not account or account.role != "owner":
        return RedirectResponse("/", status_code=303)
    response = HTMLResponse(ACCOUNTS_FILE.read_text(encoding="utf-8"))
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'; default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"
    return response


@app.get("/api/session")
async def session_state(request: Request):
    return _session_payload(await account_from_request(request))


@app.post("/api/local-session")
async def local_owner_session(request: Request, response: Response):
    """Open the owner session for a direct loopback browser without a password.

    This is a temporary, explicit local-trust decision by the owner. It does not
    weaken any other endpoint: those still require a valid signed cookie. The
    custom header forces a CORS preflight for any cross-origin caller, and the
    forwarded-header check refuses to trust a local reverse proxy.
    """
    if request.headers.get("x-bixo-local-session", "") != "1":
        raise HTTPException(403, "Local session header is required.")
    if not _is_direct_loopback_request(request):
        raise HTTPException(403, "Local owner session is available only on this machine.")

    current = await account_from_request(request)
    if current is not None:
        if current.role != "owner":
            raise HTTPException(403, "A local owner session cannot replace a non-owner session.")
        return _session_payload(current)

    if not _session_secret():
        raise HTTPException(503, "Web session signing is not configured.")
    if not OWNER_WEB_EMAIL:
        raise HTTPException(503, "Owner web email is not configured.")
    try:
        account = await identity.get_account_by_email(_database_url(), OWNER_WEB_EMAIL)
    except (ValueError, psycopg.Error) as exc:
        raise HTTPException(503, "Owner account lookup failed.") from exc
    if (
        not account
        or account.disabled
        or account.role != "owner"
        or not account.telegram_user_id
    ):
        raise HTTPException(503, "Owner local session is not initialized (owner account must be linked).")
    set_session_cookie(response, account, secure=request.url.scheme == "https")
    return _session_payload(account)


@app.post("/api/login")
async def login(data: LoginInput, request: Request, response: Response):
    if not _session_secret():
        raise HTTPException(503, "Web authentication is not configured.")
    key = _client_key(request, data.email)
    remaining = _lockout_remaining(key)
    if remaining > 0:
        raise HTTPException(
            429,
            "Too many failed attempts. Try again later.",
            headers={"Retry-After": str(int(remaining) + 1)},
        )
    await _maybe_bootstrap_owner_account()
    try:
        account = await authenticate(data.email, data.password)
    except ValueError:
        _register_failure(key)
        raise HTTPException(401, "البريد الإلكتروني أو كلمة المرور غير صحيحة.") from None
    except psycopg.Error as exc:
        raise HTTPException(503, "قاعدة بيانات الحسابات غير متاحة الآن.") from exc
    _login_failures.pop(key, None)
    set_session_cookie(response, account, secure=request.url.scheme == "https")
    return {"authenticated": True, "role": account.role}


@app.post("/api/register")
async def register(data: RegisterInput, request: Request, response: Response):
    """Invite-only family account creation; fails closed without an invite code."""
    expected_invite = os.getenv("BIXOHEROAI_WEB_INVITE_CODE", "")
    if not expected_invite or not hmac.compare_digest(data.invite_code, expected_invite):
        raise HTTPException(403, "التسجيل مغلق: كود دعوة صالح مطلوب.")
    key = _client_key(request, data.email)
    remaining = _lockout_remaining(key)
    if remaining > 0:
        raise HTTPException(429, "محاولات كثيرة. جرّب لاحقًا.")
    try:
        role = identity.resolve_initial_role(data.email, OWNER_WEB_EMAIL)
        account = await identity.create_account(_database_url(), data.email, data.password, role)
    except ValueError as exc:
        _register_failure(key)
        raise HTTPException(400, str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(503, "قاعدة بيانات الحسابات غير متاحة الآن.") from exc
    set_session_cookie(response, account, secure=request.url.scheme == "https")
    return {"authenticated": True, "role": account.role}


@app.post("/api/logout")
async def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"authenticated": False}


@app.post("/api/account/password")
async def change_password(data: PasswordChangeInput, account: identity.Account = Depends(require_session)):
    try:
        verified = await identity.verify_login(_database_url(), account.email, data.current_password)
        if verified.id != account.id:
            raise HTTPException(403, "كلمة المرور الحالية غير صحيحة.")
    except ValueError as exc:
        raise HTTPException(403, "كلمة المرور الحالية غير صحيحة.") from exc
    except psycopg.Error as exc:
        raise HTTPException(503, "قاعدة بيانات الحسابات غير متاحة الآن.") from exc
    try:
        await identity.update_account_password(_database_url(), account.id, data.new_password)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(503, "قاعدة بيانات الحسابات غير متاحة الآن.") from exc
    return {"status": "updated"}


@app.post("/api/identity/link/start")
async def start_telegram_link(account: identity.Account = Depends(require_session)):
    """Issue a one-time code; the owner confirms it from the Telegram bot."""
    if account.role not in {"owner", "pending_owner"}:
        raise HTTPException(403, "الربط متاح لحساب المالك فقط.")
    try:
        code = await identity.issue_link_code(_database_url(), account.id)
    except psycopg.Error as exc:
        raise HTTPException(503, "قاعدة بيانات الحسابات غير متاحة الآن.") from exc
    return {
        "code": code,
        "expires_minutes": identity.LINK_CODE_TTL_MINUTES,
        "instruction": "ابعت /link " + code + " في محادثة تليجرام BIXO لتأكيد الربط.",
    }


@app.get("/api/health")
async def health():
    return {
        "web": "ok",
        "orchestrator": await check_orchestrator(),
        "memory_database": await check_database(),
        "accounts_database": await check_accounts_database(),
        "diva_available": bool(DIVA_TOKEN),
    }


async def check_orchestrator():
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            response = await client.get(f"{orchestrator_url()}/health")
            return response.json()
    except Exception:
        return {"status": "unavailable"}


async def check_database():
    try:
        async with (
            await psycopg.AsyncConnection.connect(DATABASE_URL) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute("SELECT to_regclass('public.bixo_memories')")
            row = await cur.fetchone()
        return "connected" if row and row[0] else "table_missing"
    except Exception:
        return "unavailable"


async def check_accounts_database():
    try:
        count = await identity.accounts_count(DATABASE_URL)
        return "connected" if count >= 0 else "unavailable"
    except Exception:
        return "unavailable"


def _decode_attachment_text(payload: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1256"):
        try:
            return payload.decode(encoding)
        except UnicodeDecodeError:
            continue
    return payload.decode("utf-8", "replace")


def _pdf_attachment_text(payload: bytes) -> str:
    try:
        completed = subprocess.run(
            ["pdftotext", "-layout", "-", "-"],
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=25,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("تعذر تشغيل قارئ PDF.") from exc
    if completed.returncode != 0:
        raise ValueError("تعذر قراءة ملف PDF. تأكد أنه ملف PDF صالح.")
    text = completed.stdout.decode("utf-8", "replace").strip()
    if not text:
        raise ValueError("ملف PDF لا يحتوي نصًا قابلًا للقراءة (قد يكون صورًا ممسوحة).")
    return text


def _docx_attachment_text(payload: bytes) -> str:
    try:
        from docx import Document
    except ImportError as exc:
        raise ValueError("قارئ DOCX غير متاح على الخادم.") from exc
    try:
        document = Document(io.BytesIO(payload))
    except Exception as exc:
        raise ValueError("تعذر قراءة ملف DOCX.") from exc
    parts = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    text = "\n".join(parts).strip()
    if not text:
        raise ValueError("ملف DOCX لا يحتوي نصًا قابلًا للقراءة.")
    return text


async def _inspect_media_attachment(
    name: str, payload: bytes, mime: str, kind: str, question: str
) -> str:
    if not OWNER_TOKEN:
        raise HTTPException(503, "Owner API authentication is not configured.")
    try:
        async with httpx.AsyncClient(timeout=220) as client:
            response = await client.post(
                f"{orchestrator_url()}/v1/diva/media/inspect",
                headers={
                    "X-BIXOHEROAI-Owner-Token": OWNER_TOKEN,
                    "X-BIXOHEROAI-Agent": "bixo",
                },
                files={"file": (name, payload, mime)},
                data={"kind": kind, "question": question[:2000], "language": "ar"},
            )
    except Exception as exc:
        raise HTTPException(502, "تعذر إرسال المرفق إلى محرك الوسائط.") from exc
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except Exception:
            detail = ""
        suffix = f" ({str(detail)[:240]})" if detail else ""
        raise HTTPException(502, f"تعذر تحليل المرفق بواسطة محرك الوسائط{suffix}.")
    data = response.json()
    text = str(data.get("text") or "").strip()
    if not text:
        raise HTTPException(502, "محرك الوسائط لم يُرجع وصفًا للمرفق.")
    return text


@app.post("/api/attachments")
async def analyze_attachment(
    file: UploadFile = File(...),
    question: str = Form(""),
    _: identity.Account = Depends(require_owner_session),
):
    name = Path(file.filename or "attachment").name
    suffix = Path(name).suffix.lower()
    mime = (file.content_type or mimetypes.guess_type(name)[0] or "application/octet-stream").lower()
    limit = MAX_VIDEO_BYTES if suffix in VIDEO_ATTACHMENT_SUFFIXES else MAX_ATTACHMENT_BYTES
    payload = await file.read(limit + 1)
    if not payload:
        raise HTTPException(400, "الملف المرفوع فارغ.")
    if len(payload) > limit:
        raise HTTPException(413, f"حجم المرفق أكبر من الحد المسموح ({limit // (1024 * 1024)} ميجابايت).")

    truncated = False
    try:
        if suffix in TEXT_ATTACHMENT_SUFFIXES or (mime.startswith("text/") and suffix not in IMAGE_ATTACHMENT_SUFFIXES):
            kind = "text"
            text = _decode_attachment_text(payload)
        elif suffix in {".pdf", ".docx", ".xlsx"}:
            document = document_text.extract_document(
                name, payload, max_bytes=limit, max_chars=MAX_ATTACHMENT_CHARS
            )
            kind = document.kind
            text = document.text
            truncated = document.truncated
        elif suffix in IMAGE_ATTACHMENT_SUFFIXES:
            kind = "image"
            if mime not in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
                mime = mimetypes.guess_type(name)[0] or "image/png"
            text = await _inspect_media_attachment(name, payload, mime, "image", question)
        elif suffix in AUDIO_ATTACHMENT_SUFFIXES:
            kind = "audio"
            text = await _inspect_media_attachment(name, payload, mime, "audio", question)
        elif suffix in VIDEO_ATTACHMENT_SUFFIXES:
            kind = "video"
            text = await _inspect_media_attachment(name, payload, mime, "video", question)
        else:
            raise HTTPException(
                415,
                "نوع الملف غير مدعوم. الأنواع المتاحة: TXT، MD، CSV، PDF، DOCX، XLSX، صورة، صوت، فيديو.",
            )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    text = text.strip()[:MAX_ATTACHMENT_CHARS]
    if not text:
        raise HTTPException(422, "لم أستطع استخراج نص من المرفق.")
    if truncated:
        text += "\n\n[تنبيه: الملف أكبر من حد المعالجة؛ تم تمرير البداية فقط بالترتيب.]"
    return {"status": "ok", "name": name, "kind": kind, "text": text, "chars": len(text)}


# ---------------------------------------------------------------------------
# Owner vault: encrypted credentials, owner-session only, no plaintext at rest.
# The master key lives outside PostgreSQL in ~/.config/bixoheroai/vault.key.
# ---------------------------------------------------------------------------
VAULT_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS bixo_vault_entries (
        id UUID PRIMARY KEY,
        owner_id BIGINT NOT NULL REFERENCES bixo_accounts(id) ON DELETE CASCADE,
        label TEXT NOT NULL,
        site_url TEXT NOT NULL,
        username_enc TEXT NOT NULL,
        password_enc TEXT NOT NULL,
        notes_enc TEXT NOT NULL DEFAULT '',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS bixo_vault_entries_owner_idx ON bixo_vault_entries(owner_id, updated_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS bixo_vault_audit (
        id BIGSERIAL PRIMARY KEY,
        entry_id UUID,
        owner_id BIGINT NOT NULL,
        action TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
)


# Ordered, per-account transcript for the web channel. It is deliberately
# separate from the model checkpoint and from bixo_memories: the checkpoint is
# model context, while this table is the owner-visible sequence of messages.
WEB_EVENT_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS bixo_web_conversation_events (
        id BIGSERIAL PRIMARY KEY,
        account_id BIGINT NOT NULL REFERENCES bixo_accounts(id) ON DELETE CASCADE,
        thread_id UUID NOT NULL,
        client_message_id TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
        content TEXT NOT NULL,
        metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (account_id, thread_id, client_message_id, role)
    )
    """,
    (
        "CREATE INDEX IF NOT EXISTS bixo_web_events_thread_idx "
        "ON bixo_web_conversation_events(account_id, thread_id, id)"
    ),
)


async def _ensure_web_event_schema(conn: psycopg.AsyncConnection) -> None:
    for statement in WEB_EVENT_SCHEMA_STATEMENTS:
        await conn.execute(statement)


async def _vault_payload(request: Request) -> dict:
    """Parse vault input without letting validation errors echo secrets."""
    try:
        raw = await request.json()
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, "صيغة طلب الخزنة غير صالحة.") from exc
    if not isinstance(raw, dict):
        raise HTTPException(400, "صيغة طلب الخزنة غير صالحة.")

    def text_field(name: str, maximum: int, *, minimum: int = 1, strip: bool = True) -> str:
        value = raw.get(name, "")
        if not isinstance(value, str):
            raise HTTPException(400, "قيمة غير صالحة في الخزنة.")
        if strip:
            value = value.strip()
        if len(value) < minimum:
            raise HTTPException(400, "حقل مطلوب في الخزنة ناقص.")
        if len(value) > maximum:
            raise HTTPException(400, "قيمة في الخزنة أطول من المسموح.")
        return value

    return {
        "label": text_field("label", 120),
        "site_url": text_field("site_url", 500),
        "username": text_field("username", 320),
        "password": text_field("password", 4096, strip=False),
        "notes": text_field("notes", 2000, minimum=0),
    }


def _vault_cipher() -> Fernet:
    try:
        raw = VAULT_KEY_FILE.read_bytes().strip()
        return Fernet(raw)
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "مفتاح الخزنة غير مهيأ على الخادم.") from exc


def _vault_encrypt(value: str) -> str:
    return _vault_cipher().encrypt(value.encode("utf-8")).decode("ascii")


def _vault_decrypt(value: str) -> str:
    try:
        return _vault_cipher().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise HTTPException(503, "تعذر فك تشفير عنصر من الخزنة.") from exc


async def _google_owner_id():
    account = await identity.get_account_by_email(_database_url(), OWNER_WEB_EMAIL)
    if not account or account.role != "owner" or account.disabled:
        return None
    return account.id


# Google Workspace uses a separate OAuth flow from Google Sign-In.
# It shares only the existing owner-session gate and encrypted Vault primitives.
try:
    import google_workspace
except ImportError:  # pragma: no cover
    google_workspace = None

if google_workspace is not None:
    app.include_router(google_workspace.build_router(
        owner_dependency=require_owner_session,
        database_url=_database_url,
        encrypt=_vault_encrypt,
        decrypt=_vault_decrypt,
        owner_id_provider=lambda: _google_owner_id(),
    ))


def _vault_guard(request: Request) -> None:
    if request.headers.get("X-BIXO-Vault") != "1":
        raise HTTPException(403, "طلب خزنة غير صالح.")


def _browser_guard(request: Request) -> None:
    if request.headers.get("X-BIXO-Browser") != "1":
        raise HTTPException(403, "طلب متصفح غير صالح.")


def _browser_headers() -> dict[str, str]:
    if not OWNER_TOKEN:
        raise HTTPException(503, "وصول المتصفح غير مُهيأ (BIXOHEROAI_OWNER_API_TOKEN).")
    return {"X-BIXOHEROAI-Owner-Token": OWNER_TOKEN}


def _capabilities_guard(request: Request) -> None:
    if request.headers.get("X-BIXO-Capabilities") != "1":
        raise HTTPException(403, "طلب قدرات غير صالح.")


async def _capabilities_upstream(method: str, path: str, timeout: float = 30.0) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.request(
                method, orchestrator_url() + path, headers=_browser_headers()
            )
    except httpx.HTTPError as exc:
        log.warning("Capabilities upstream unavailable (%s).", type(exc).__name__)
        raise HTTPException(503, "خدمة القدرات غير متاحة حاليًا.") from exc
    if response.status_code >= 400:
        raise HTTPException(502, "خدمة القدرات رفضت الطلب.")
    return response


async def _browser_upstream(method: str, path: str, payload: dict | None = None, timeout: float = 90.0) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.request(
                method, orchestrator_url() + path, headers=_browser_headers(), json=payload
            )
    except httpx.HTTPError as exc:
        log.warning("Browser upstream unavailable (%s).", type(exc).__name__)
        raise HTTPException(503, "خدمة المتصفح غير متاحة حاليًا.") from exc
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", "تعذر تنفيذ طلب المتصفح.")
        except ValueError:
            detail = "تعذر تنفيذ طلب المتصفح."
        raise HTTPException(response.status_code, detail)
    return response


async def _ensure_vault_schema(conn: psycopg.AsyncConnection) -> None:
    for statement in VAULT_SCHEMA_STATEMENTS:
        await conn.execute(statement)


def _vault_public_row(row: tuple) -> dict:
    entry_id, label, site_url, username_enc, created_at, updated_at = row
    try:
        username = _vault_decrypt(username_enc)
    except HTTPException:
        username = "[تعذر فك التشفير]"
    return {
        "id": str(entry_id),
        "label": label,
        "site_url": site_url,
        "username": username,
        "created_at": created_at.isoformat(),
        "updated_at": updated_at.isoformat(),
    }


@app.get("/vault", response_class=HTMLResponse)
async def vault_page(request: Request):
    account = await account_from_request(request)
    if not account or account.role != "owner":
        return RedirectResponse("/", status_code=303)
    response = HTMLResponse(VAULT_FILE.read_text(encoding="utf-8"))
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'; default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"
    return response


@app.get("/browser", response_class=HTMLResponse)
async def browser_page(request: Request):
    account = await account_from_request(request)
    if not account or account.role != "owner":
        return RedirectResponse("/", status_code=303)
    response = HTMLResponse(BROWSER_FILE.read_text(encoding="utf-8"))
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "frame-ancestors 'none'; default-src 'self'; img-src 'self' data:; "
        "style-src 'unsafe-inline'; script-src 'unsafe-inline'"
    )
    return response


@app.get("/api/browser/status")
async def browser_status_proxy(_: identity.Account = Depends(require_owner_session)):
    response = await _browser_upstream("GET", "/v1/browser/status", timeout=15)
    return JSONResponse(response.json())


@app.post("/api/browser/open")
async def browser_open_proxy(
    request: Request,
    data: BrowserOpenInput,
    _: identity.Account = Depends(require_owner_session),
):
    _browser_guard(request)
    response = await _browser_upstream("POST", "/v1/browser/open", {"url": data.url})
    return JSONResponse(response.json())


@app.post("/api/browser/action")
async def browser_action_proxy(
    request: Request,
    _: identity.Account = Depends(require_owner_session),
):
    _browser_guard(request)
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(400, "طلب المتصفح غير صالح.") from exc
    if not isinstance(body, dict):
        raise HTTPException(400, "طلب المتصفح غير صالح.")
    allowed = {"action", "x", "y", "text", "key", "delta_y", "ref", "submit"}
    payload = {key: value for key, value in body.items() if key in allowed}
    if not payload.get("action"):
        raise HTTPException(400, "نوع الإجراء مطلوب.")
    response = await _browser_upstream("POST", "/v1/browser/action", payload)
    return JSONResponse(response.json())


@app.get("/api/browser/screenshot")
async def browser_screenshot_proxy(_: identity.Account = Depends(require_owner_session)):
    response = await _browser_upstream("GET", "/v1/browser/screenshot", timeout=30)
    return Response(
        content=response.content,
        media_type="image/png",
        headers={
            "Cache-Control": "no-store, max-age=0",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.post("/api/browser/close")
async def browser_close_proxy(
    request: Request, _: identity.Account = Depends(require_owner_session)
):
    _browser_guard(request)
    response = await _browser_upstream("POST", "/v1/browser/close", {})
    return JSONResponse(response.json())


@app.get("/capabilities")
async def capabilities_page(request: Request):
    account = await account_from_request(request)
    if not account or account.role != "owner":
        return RedirectResponse("/", status_code=303)
    response = HTMLResponse(CAPABILITIES_FILE.read_text(encoding="utf-8"))
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "frame-ancestors 'none'; default-src 'self'; img-src 'self' data:; "
        "style-src 'unsafe-inline'; script-src 'unsafe-inline'"
    )
    return response


@app.get("/api/capabilities")
async def capabilities_proxy(
    request: Request, _: identity.Account = Depends(require_owner_session)
):
    _capabilities_guard(request)
    response = await _capabilities_upstream("GET", "/v1/capabilities", timeout=45)
    return JSONResponse(response.json())


@app.post("/api/capabilities/probe")
async def capabilities_probe_proxy(
    request: Request, _: identity.Account = Depends(require_owner_session)
):
    _capabilities_guard(request)
    response = await _capabilities_upstream(
        "POST", "/v1/capabilities/plugins/probe", timeout=120
    )
    return JSONResponse(response.json())


@app.get("/api/vault/entries")
async def vault_list(
    response: Response,
    account: identity.Account = Depends(require_owner_session),
):
    async with (
        await psycopg.AsyncConnection.connect(DATABASE_URL) as conn,
        conn.cursor() as cur,
    ):
        await _ensure_vault_schema(conn)
        await cur.execute(
            "SELECT id,label,site_url,username_enc,created_at,updated_at "
            "FROM bixo_vault_entries WHERE owner_id=%s ORDER BY updated_at DESC",
            (account.id,),
        )
        rows = await cur.fetchall()
    response.headers["Cache-Control"] = "no-store"
    return {"status": "ok", "items": [_vault_public_row(row) for row in rows]}


@app.post("/api/vault/entries")
async def vault_create(
    request: Request,
    account: identity.Account = Depends(require_owner_session),
):
    _vault_guard(request)
    data = await _vault_payload(request)
    parsed = urlsplit(data["site_url"])
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(400, "رابط الموقع لازم يبدأ بـ http أو https.")
    label = data["label"]
    username = data["username"]
    entry_id = uuid.uuid4()
    async with (
        await psycopg.AsyncConnection.connect(DATABASE_URL) as conn,
        conn.cursor() as cur,
    ):
        await _ensure_vault_schema(conn)
        await cur.execute(
            "INSERT INTO bixo_vault_entries "
            "(id,owner_id,label,site_url,username_enc,password_enc,notes_enc) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (
                entry_id,
                account.id,
                label,
                parsed.geturl()[:500],
                _vault_encrypt(username),
                _vault_encrypt(data["password"]),
                _vault_encrypt(data["notes"]),
            ),
        )
        await cur.execute(
            "INSERT INTO bixo_vault_audit (entry_id,owner_id,action) VALUES (%s,%s,%s)",
            (entry_id, account.id, "create"),
        )
    response = JSONResponse({"status": "ok", "id": str(entry_id)})
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/vault/entries/{entry_id}/reveal")
async def vault_reveal(
    entry_id: str,
    request: Request,
    account: identity.Account = Depends(require_owner_session),
):
    _vault_guard(request)
    try:
        parsed_id = uuid.UUID(entry_id)
    except ValueError as exc:
        raise HTTPException(404, "عنصر الخزنة غير موجود.") from exc
    async with (
        await psycopg.AsyncConnection.connect(DATABASE_URL) as conn,
        conn.cursor() as cur,
    ):
        await _ensure_vault_schema(conn)
        await cur.execute(
            "SELECT username_enc,password_enc,notes_enc,site_url,label "
            "FROM bixo_vault_entries WHERE id=%s AND owner_id=%s",
            (parsed_id, account.id),
        )
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "عنصر الخزنة غير موجود.")
        await cur.execute(
            "INSERT INTO bixo_vault_audit (entry_id,owner_id,action) VALUES (%s,%s,%s)",
            (parsed_id, account.id, "reveal"),
        )
    username_enc, password_enc, notes_enc, site_url, label = row
    response = JSONResponse(
        {
            "status": "ok",
            "label": label,
            "site_url": site_url,
            "username": _vault_decrypt(username_enc),
            "password": _vault_decrypt(password_enc),
            "notes": _vault_decrypt(notes_enc),
        }
    )
    response.headers["Cache-Control"] = "no-store"
    return response


def _answer_text(result: object) -> str:
    if isinstance(result, dict):
        answer = result.get("answer")
        if not answer and isinstance(result.get("result"), dict):
            answer = result["result"].get("answer")
        if answer:
            return str(answer)
    return "تم تنفيذ الطلب."


def _event_metadata(result: object) -> dict:
    if not isinstance(result, dict):
        return {}
    return {
        "provider": str(result.get("provider") or "")[:120],
        "domain": str(result.get("domain") or "")[:80],
        "status": str(result.get("status") or "")[:80],
    }


async def _record_exchange(
    account_id: int,
    thread_id: str,
    client_message_id: str,
    user_text: str,
    assistant_text: str,
    metadata: dict,
) -> None:
    """Append one user/assistant pair; the transcript must never break chat."""
    user_text = user_text if user_text.strip() else "[رسالة فارغة]"
    assistant_text = assistant_text if assistant_text.strip() else "تم تنفيذ الطلب."
    payload = json.dumps(metadata, ensure_ascii=False)
    try:
        async with (
            await psycopg.AsyncConnection.connect(DATABASE_URL) as conn,
            conn.cursor() as cur,
        ):
            await _ensure_web_event_schema(conn)
            await cur.execute(
                "INSERT INTO bixo_web_conversation_events "
                "(account_id,thread_id,client_message_id,role,content,metadata) "
                "VALUES (%s,%s::uuid,%s,'user',%s,%s::jsonb),"
                "(%s,%s::uuid,%s,'assistant',%s,%s::jsonb) "
                "ON CONFLICT (account_id,thread_id,client_message_id,role) DO NOTHING",
                (
                    account_id,
                    thread_id,
                    client_message_id,
                    user_text,
                    payload,
                    account_id,
                    thread_id,
                    client_message_id,
                    assistant_text,
                    payload,
                ),
            )
    except Exception as exc:  # noqa: BLE001 - transcript is best-effort
        log.warning("conversation transcript write failed (%s)", type(exc).__name__)


async def _recent_transcript(account_id: int, thread_id: str, limit: int = 8) -> list[dict]:
    """Load the newest turns for model continuity, oldest first."""
    try:
        async with (
            await psycopg.AsyncConnection.connect(DATABASE_URL) as conn,
            conn.cursor() as cur,
        ):
            await _ensure_web_event_schema(conn)
            await cur.execute(
                "SELECT role,content FROM bixo_web_conversation_events "
                "WHERE account_id=%s AND thread_id=%s::uuid "
                "ORDER BY id DESC LIMIT %s",
                (account_id, thread_id, max(1, min(limit, 20))),
            )
            rows = await cur.fetchall()
    except Exception as exc:  # noqa: BLE001 - continuity is best-effort
        log.warning("conversation transcript read failed (%s)", type(exc).__name__)
        return []
    turns = []
    for role, content in reversed(rows):
        text = str(content or "").strip()
        if not text:
            continue
        turns.append(
            {"role": "owner" if role == "user" else "system", "text": text[:1900]}
        )
    return turns


@app.post("/api/chat")
async def chat(data: ChatInput, request: Request, account: identity.Account = Depends(require_session)):
    try:
        uuid.UUID(data.thread_id)
    except ValueError as exc:
        raise HTTPException(400, "Invalid conversation ID.") from exc
    client_message_id = (data.client_message_id or "").strip() or str(uuid.uuid4())
    display_text = data.display_message if data.display_message is not None else data.message
    history = await _recent_transcript(account.id, data.thread_id)

    if account.role == "owner":
        if not OWNER_TOKEN:
            raise HTTPException(503, "Owner API authentication is not configured.")
        headers = {"X-BIXOHEROAI-Owner-Token": OWNER_TOKEN}
        endpoint = "/v1/basillio/run"
        payload = {
            "message": data.message,
            "thread_id": data.thread_id,
            "include_memory": data.include_memory,
            "history": history,
        }
    elif account.role == "diva":
        headers = _diva_headers(account)
        endpoint = "/v1/agent/run"
        payload = {
            "message": data.message,
            "thread_id": data.thread_id,
            "include_memory": False,
            "history": history,
        }
    else:
        raise HTTPException(403, "حسابك بانتظار ربط تليجرام. اضغط زر ربط تليجرام أولًا.")

    # Long supervisor/delegation turns can legitimately exceed two minutes (browser,
    # coding, research). Keep a short connect budget so a restart fails fast, but a
    # generous read budget so a working turn is never reported as unreachable.
    timeout = httpx.Timeout(600.0, connect=5.0, write=30.0, pool=10.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = None
            for attempt in range(6):
                try:
                    response = await client.post(
                        f"{orchestrator_url()}{endpoint}", headers=headers, json=payload
                    )
                    break
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    # Only connection failures are safe to retry: the request never
                    # reached the orchestrator, so a retry cannot duplicate a turn.
                    if attempt < 5:
                        await asyncio.sleep(min(2 ** attempt, 10))
                        continue
                    raise HTTPException(
                        503,
                        "BIXO orchestrator is restarting or offline. Try again in a moment.",
                    ) from exc
                except httpx.ReadTimeout as exc:
                    raise HTTPException(
                        504,
                        "BIXO is still processing this request. Check the task status before retrying.",
                    ) from exc
                except httpx.HTTPError as exc:
                    raise HTTPException(502, "Could not reach BIXO orchestrator.") from exc
            if response is None:
                raise HTTPException(502, "Could not reach BIXO orchestrator.")
            try:
                response.raise_for_status()
                envelope = response.json()
            except httpx.HTTPStatusError as exc:
                detail = "BIXO rejected the request. Check orchestrator logs."
                try:
                    supplied = str((exc.response.json() or {}).get("detail") or "").strip()
                except ValueError:
                    supplied = ""
                if supplied:
                    detail = supplied[:300]
                raise HTTPException(exc.response.status_code, detail) from exc
            except ValueError as exc:
                raise HTTPException(502, "BIXO returned an invalid response.") from exc
            if account.role == "owner" and isinstance(envelope.get("result"), dict):
                result = {
                    **envelope["result"],
                    "supervisor": envelope.get("supervisor"),
                    "delegated_agent": envelope.get("delegated_agent"),
                    "delegation_status": envelope.get("delegation_status"),
                    "request_id": envelope.get("request_id"),
                }
            else:
                result = envelope
    except HTTPException as exc:
        await _record_exchange(
            account.id,
            data.thread_id,
            client_message_id,
            display_text,
            "⚠️ تعذر إكمال الطلب: " + str(exc.detail),
            {"error": True, "status": str(exc.status_code)},
        )
        raise

    await _record_exchange(
        account.id,
        data.thread_id,
        client_message_id,
        display_text,
        _answer_text(result),
        _event_metadata(result),
    )
    return result


@app.get("/api/conversations/latest")
async def conversation_latest(account: identity.Account = Depends(require_session)):
    try:
        async with (
            await psycopg.AsyncConnection.connect(DATABASE_URL) as conn,
            conn.cursor() as cur,
        ):
            await _ensure_web_event_schema(conn)
            await cur.execute(
                "SELECT thread_id FROM bixo_web_conversation_events "
                "WHERE account_id=%s ORDER BY id DESC LIMIT 1",
                (account.id,),
            )
            row = await cur.fetchone()
    except Exception as exc:
        raise HTTPException(503, "تعذر تحميل سجل المحادثة.") from exc
    return {"thread_id": str(row[0]) if row else None}


@app.get("/api/conversations/{thread_id}/events")
async def conversation_events(
    thread_id: str,
    response: Response,
    after_id: int = 0,
    limit: int = 500,
    account: identity.Account = Depends(require_session),
):
    try:
        uuid.UUID(thread_id)
    except ValueError as exc:
        raise HTTPException(400, "Invalid conversation ID.") from exc
    limit = max(1, min(limit, 1000))
    after_id = max(0, after_id)
    try:
        async with (
            await psycopg.AsyncConnection.connect(DATABASE_URL) as conn,
            conn.cursor() as cur,
        ):
            await _ensure_web_event_schema(conn)
            await cur.execute(
                "SELECT id,role,content,metadata,created_at "
                "FROM bixo_web_conversation_events "
                "WHERE account_id=%s AND thread_id=%s::uuid AND id>%s "
                "ORDER BY id ASC LIMIT %s",
                (account.id, thread_id, after_id, limit),
            )
            rows = await cur.fetchall()
    except Exception as exc:
        raise HTTPException(503, "تعذر تحميل سجل المحادثة.") from exc
    items = [
        {
            "id": row[0],
            "role": row[1],
            "content": row[2],
            "metadata": row[3] or {},
            "created_at": row[4].isoformat() if row[4] else None,
        }
        for row in rows
    ]
    response.headers["Cache-Control"] = "no-store"
    return {"status": "ok", "items": items, "has_more": len(items) == limit}


@app.get("/api/memory/status")
async def memory_status(message: str, _: None = Depends(require_owner_session)):
    if not message or len(message) > 2000:
        raise HTTPException(400, "Invalid message.")
    try:
        async with (
            await psycopg.AsyncConnection.connect(DATABASE_URL) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute(
                "SELECT id, created_at FROM bixo_memories "
                "WHERE user_id=%s AND memory_type='conversation' AND strpos(content, %s) > 0 "
                "ORDER BY id DESC LIMIT 1",
                ("basil", message),
            )
            row = await cur.fetchone()
        if row:
            return {
                "saved": True,
                "memory_id": row[0],
                "created_at": row[1].isoformat() if row[1] else None,
            }
        return {"saved": False}
    except Exception as exc:
        raise HTTPException(503, "Could not inspect the memory database.") from exc


@app.post("/api/memory/search")
async def memory_search(data: MemorySearchInput, _: None = Depends(require_owner_session)):
    try:
        rows = await search_memories(settings, "basil", data.query, limit=8)
        return {
            "count": len(rows),
            "items": [
                {
                    "id": row["id"],
                    "type": row["memory_type"],
                    "title": row["title"],
                    "content": row["content"][:900],
                    "similarity": round(float(row["similarity"]), 3),
                    "retrieval": row.get("retrieval", "vector"),
                }
                for row in rows
            ],
        }
    except Exception as exc:
        raise HTTPException(503, "Memory search failed.") from exc


# --------------------------------------------------------------------------
# Google OAuth: implemented, fails closed until the owner supplies credentials.
# --------------------------------------------------------------------------

def _google_configured() -> bool:
    return bool(os.getenv("BIXOHEROAI_WEB_GOOGLE_CLIENT_ID") and os.getenv("BIXOHEROAI_WEB_GOOGLE_CLIENT_SECRET"))


@app.get("/api/auth/google/start")
async def google_start(request: Request):
    if not _google_configured():
        raise HTTPException(503, "تسجيل الدخول بجوجل غير مضبوط بعد. استخدم البريد وكلمة المرور.")
    client_id = os.getenv("BIXOHEROAI_WEB_GOOGLE_CLIENT_ID", "")
    redirect_uri = os.getenv("BIXOHEROAI_WEB_GOOGLE_REDIRECT_URI") or f"{request.url.scheme}://{request.url.netloc}/api/auth/google/callback"
    state = secrets.token_urlsafe(16)
    params = (
        f"?response_type=code&client_id={client_id}"
        f"&redirect_uri={redirect_uri}"
        f"&scope=openid%20email%20profile&state={state}"
    )
    response = RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth" + params, status_code=302)
    response.set_cookie("bixo_oauth_state", state, max_age=600, httponly=True, samesite="strict", path="/")
    return response


@app.get("/api/auth/google/callback")
async def google_callback(request: Request):
    if not _google_configured():
        raise HTTPException(503, "تسجيل الدخول بجوجل غير مضبوط بعد. استخدم البريد وكلمة المرور.")
    code = request.query_params.get("code", "")
    state = request.query_params.get("state", "")
    expected_state = request.cookies.get("bixo_oauth_state", "")
    if not code or not state or not expected_state or not hmac.compare_digest(state, expected_state):
        raise HTTPException(400, "فشل التحقق من طلب جوجل. أعد المحاولة.")
    token_response = await httpx.AsyncClient().post(
        "https://oauth2.googleapis.com/token",
        data={
            "code": code,
            "client_id": os.getenv("BIXOHEROAI_WEB_GOOGLE_CLIENT_ID", ""),
            "client_secret": os.getenv("BIXOHEROAI_WEB_GOOGLE_CLIENT_SECRET", ""),
            "redirect_uri": os.getenv("BIXOHEROAI_WEB_GOOGLE_REDIRECT_URI")
            or f"{request.url.scheme}://{request.url.netloc}/api/auth/google/callback",
            "grant_type": "authorization_code",
        },
        timeout=15,
    )
    token_response.raise_for_status()
    id_token = token_response.json().get("id_token", "")
    if not id_token:
        raise HTTPException(502, "لم يصل توكن هوية من جوجل.")
    payload_b64 = id_token.split(".", 2)[1]
    payload_b64 += "=" * (-len(payload_b64) % 4)
    claims = json.loads(urlsafe_b64encode(payload_b64.encode()).decode())
    email = claims.get("email", "").casefold()
    if not email or not claims.get("email_verified"):
        raise HTTPException(400, "جوجل لم يؤكد البريد الإلكتروني.")
    account = await identity.get_account_by_email(_database_url(), email)
    if not account:
        raise HTTPException(403, "البريد غير مسجل في BIXO. اطلب دعوة من المالك أولًا.")
    response = Response(status_code=200, media_type="text/plain")
    set_session_cookie(response, account, secure=request.url.scheme == "https")
    return response
