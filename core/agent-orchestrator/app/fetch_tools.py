"""Owner-gated resource fetching for BIXO.

BIXO may discover a file it needs (source file, dataset, document) and request
it, but a download only executes after an explicit, auditable owner approval
(``/approve-download <id>`` via Telegram or the orchestrator API). Approved
downloads land under ``library/downloads/`` as inert data files: they are never
executed, never overwrite existing files, and every step is logged to a private
audit JSONL.
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app import identity

logger = logging.getLogger(__name__)

WORKSPACE = Path("/home/basil/BIXOHEROAI")
DOWNLOAD_ROOT = WORKSPACE / "library" / "downloads"
AUDIT_FILE = WORKSPACE / "data" / "audit" / "fetch.jsonl"

DEFAULT_ALLOWED_HOSTS = (
    "raw.githubusercontent.com",
    "api.github.com",
    "github.com",
    "pypi.org",
    "files.pythonhosted.org",
    "arxiv.org",
    "docs.python.org",
    "en.wikipedia.org",
    "ar.wikipedia.org",
)
ALLOWED_SUFFIXES = {".py", ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".pdf"}
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 30.0
MAX_URL_LENGTH = 800


def allowed_hosts() -> tuple[str, ...]:
    raw = os.getenv("BIXOHEROAI_FETCH_ALLOWED_HOSTS", "")
    hosts = tuple(h.strip().casefold() for h in raw.split(",") if h.strip())
    return hosts or DEFAULT_ALLOWED_HOSTS


def validate_fetch_url(url: str) -> str:
    if not url or len(url) > MAX_URL_LENGTH:
        raise ValueError("الرابط فارغ أو أطول من الحد المسموح.")
    parts = urlsplit(url.strip())
    if parts.scheme != "https":
        raise ValueError("مسموح فقط بروابط HTTPS.")
    host = (parts.hostname or "").casefold()
    if not host or host not in allowed_hosts():
        raise ValueError("المضيف غير موجود في قائمة المضيفين المسموحين.")
    if parts.username or parts.password:
        raise ValueError("روابط بكلمة مرور مرفوضة.")
    return url.strip()


def _safe_filename(url: str) -> str:
    name = os.path.basename(urlsplit(url).path) or "download.bin"
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name)[:120]
    if not name or name in {".", ".."}:
        raise ValueError("اسم الملف من الرابط غير صالح.")
    if Path(name).suffix.casefold() not in ALLOWED_SUFFIXES:
        raise ValueError("نوع الملف غير مسموح تنزيله. المسموح: " + ", ".join(sorted(ALLOWED_SUFFIXES)))
    return name


def _audit(record: dict) -> None:
    try:
        AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(AUDIT_FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        logger.warning("Could not write fetch audit record.")


def _download(url: str, destination: Path) -> str:
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("الملف موجود بالفعل في مكتبة التنزيلات.")
    tmp = destination.with_name(destination.name + ".part")
    written = 0
    with (
        httpx.Client(timeout=DOWNLOAD_TIMEOUT_SECONDS, follow_redirects=False) as client,
        client.stream("GET", url) as response,
    ):
        response.raise_for_status()
        content_type = response.headers.get("content-type", "")
        if "text/html" in content_type:
            raise ValueError("الرابط أعاد صفحة HTML وليس ملفًا.")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            for chunk in response.iter_bytes(chunk_size=65536):
                written += len(chunk)
                if written > MAX_DOWNLOAD_BYTES:
                    stream.close()
                    tmp.unlink(missing_ok=True)
                    raise ValueError("حجم الملف أكبر من الحد المسموح (20MB).")
                stream.write(chunk)
    tmp.replace(destination)
    return f"{destination.relative_to(WORKSPACE)} ({written} bytes)"


async def request_or_download_bixo_resource(url: str) -> str:
    """Two-phase fetch: record a request, then download after owner approval."""
    try:
        url = validate_fetch_url(url)
        filename = _safe_filename(url)
    except ValueError as exc:
        return f"رابط مرفوض: {exc}"

    database_url = os.getenv(
        "BIXOHEROAI_DATABASE_URL", "postgresql:///bixoheroai_orchestrator?user=basil"
    )
    _audit({"event": "fetch_attempt", "url": url})

    try:
        state = await identity.fetch_request_state(database_url, url)
    except Exception:
        logger.exception("Fetch state lookup failed.")
        return "تعذر التحقق من قاعدة الموافقات. لم يتم تنزيل أي شيء."

    if state and state["approved"] and not state["downloaded"]:
        destination = DOWNLOAD_ROOT / urlsplit(url).hostname.casefold() / filename
        try:
            saved = _download(url, destination)
        except FileExistsError:
            return "الملف موجود بالفعل في مكتبة التنزيلات؛ لم يتم استبداله."
        except (httpx.HTTPError, ValueError, OSError) as exc:
            _audit({"event": "fetch_failed", "url": url, "error": type(exc).__name__})
            return f"فشل التنزيل بعد موافقة المالك ({type(exc).__name__}). لم يتم حفظ أي ملف."
        try:
            await identity.mark_fetch_downloaded(database_url, state["id"], str(destination))
        except Exception:
            logger.exception("Could not mark fetch request downloaded.")
        _audit({"event": "fetch_downloaded", "url": url, "saved": str(destination)})
        return (
            "تم تنزيل الملف بعد موافقة المالك وحفظه كبيانات غير منفذة: "
            f"{saved}. الملف لا يعمل تلقائيًا؛ أي تشغيل له يحتاج فحصًا وموافقة صريحة."
        )

    if state and state["approved"] and state["downloaded"]:
        return f"الملف اتسابقًا بعد موافقة المالك في: {state['saved_path']}."
    if state and not state["approved"]:
        return (
            f"الطلب رقم {state['id']} لسه معلق. بانتظار قرار المالك: "
            "/approve-download بالموكب أو رفضه."
        )

    try:
        request_id = await identity.create_fetch_request(database_url, url)
    except Exception:
        logger.exception("Could not record fetch request.")
        return "تعذر تسجيل طلب التنزيل. لم يتم تنزيل أي شيء."
    _audit({"event": "fetch_requested", "id": request_id, "url": url})
    return (
        f"سجلت طلب تنزيل رقم {request_id} للرابط: {url}\n"
        "التنزيل محتاج موافقة صريحة من المالك: ابعت /approve-download "
        f"{request_id} في تليجرام BIXO (أو /downloads لعرض الطلبات المعلقة). "
        "لم يتم تنزيل أي شيء قبل الموافقة."
    )


def register_fetch_tools(agent) -> None:
    """Attach the owner-gated download tool to BIXO owner agents."""
    agent.tool_plain(
        name="request_bixo_download",
        description=(
            "اطلب تنزيل ملف (كود، بيانات، مستند) من مضيف مسموح لمساعدة تنفيذ المهام. "
            "التنزيل يحتاج موافقة صريحة من المالك قبل التنفيذ؛ تسجل الطلب وتنتظر. "
            "الملفات تُحفظ تحت library/downloads ولا تُشغل تلقائيًا. المضيفين المسموحين "
            "افتراضيًا: GitHub raw/api, PyPI, arXiv, docs.python.org, ويكيبيديا."
        ),
        timeout=40,
    )(request_or_download_bixo_resource)
