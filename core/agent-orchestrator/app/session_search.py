"""Session search tool for the BIXO orchestrator.

Capability adapted from the Hermes agent (NousResearch/hermes-agent,
`tools/session_search_tool.py`, MIT) and rebuilt on BIXO's own boundaries:

* it is read-only — it indexes and reads conversation history, never writes it;
* it only indexes content the owner already produced in this workspace;
* credential-shaped strings are masked before anything is stored in the local
  index cache;
* the local index lives in the owner's home cache, never in the repository.

Four shapes, inferred from the arguments exactly like the Hermes tool:

* DISCOVERY  ``query``                  -> ranked sessions that match
* SCROLL     ``session_id`` + anchor   -> window of messages around an anchor
* READ       ``session_id``             -> head and tail of one session
* BROWSE     no arguments               -> recent sessions
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from shared.session_search.engine import SearchLimits, search_sessions  # noqa: E402

logger = logging.getLogger(__name__)

DEFAULT_DATABASE_URL = "postgresql:///bixoheroai_orchestrator?user=basil"


def _database_url() -> str:
    try:
        from app.config import Settings

        return Settings().database_url or DEFAULT_DATABASE_URL
    except Exception:
        return DEFAULT_DATABASE_URL


def _ok(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _error(message: str) -> str:
    return json.dumps({"success": False, "error": message}, ensure_ascii=False)


async def search_bixo_sessions(
    query: str = "",
    session_id: str = "",
    around_message_id: int | None = None,
    limit: int | None = None,
    sort: str = "",
    detail: str = "adaptive",
    after: str = "",
    before: str = "",
    exclude_session_ids: list[str] | None = None,
    window: int = 5,
) -> str:
    """Search or read past conversations of this workspace.

    Four shapes, chosen by the arguments: pass ``query`` for discovery (ranked
    matching sessions, the top hit fully hydrated); pass ``session_id`` plus
    ``around_message_id`` to scroll inside one session; pass ``session_id``
    alone to read its head and tail; pass nothing to browse recent sessions.

    Results are real stored messages, not model guesses. Use it for questions
    about past conversations ("what did we do about X", "where did we leave Y").
    When the owner gives a live source (a URL, a file, a running service),
    inspect that first and never report "not found" from history alone.
    """
    try:
        payload = search_sessions(
            query=(query or "").strip(),
            session_id=(session_id or "").strip() or None,
            around_message_id=around_message_id,
            limit=limit,
            sort=(sort or "").strip() or None,
            detail=(detail or "adaptive").strip() or "adaptive",
            after=(after or "").strip() or None,
            before=(before or "").strip() or None,
            exclude_session_ids=exclude_session_ids,
            window=window,
            include_memory=True,
            refresh=True,
            database_url=_database_url(),
            limits=SearchLimits(),
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("session search failed")
        return _error(f"session search failed: {exc}")
    return _ok(payload)


def register_session_search_tools(agent) -> None:
    """Attach the read-only session search tool."""
    agent.tool_plain(
        name="search_bixo_sessions",
        description=(
            "ابحث في محادثات ومسودات الجلسات السابقة، أو اقرأ جلسة بعينها. "
            "الأشكال الأربعة: استعلام فقط للاكتشاف، و session_id مع around_message_id للتنقل داخل جلسة، "
            "و session_id وحده لقراءة أول وآخر رسائل الجلسة، وبدون معاملات لعرض أحدث الجلسات. "
            "النتائج رسائل حقيقية محفوظة وليست تخمينًا. استخدمها لأسئلة الماضي مثل «عملنا إيه في كذا» أو «فين وقفنا عند كذا». "
            "لا تُعلن «غير موجود» اعتمادًا على السجل وحده إذا كان المالك أعطى مصدرًا مباشرًا."
        ),
        timeout=90,
        retries=0,
    )(search_bixo_sessions)


OWNER_MEMORY_FOLDERS = {
    "profile": ["المالك باسل", "الهوية الشخصية", "الخبرة", "المهنة", "الأهداف"],
    "business": ["التجارة", "الجملة", "المكتبة", "المتجر", "العملاء", "المبيعات"],
    "products": ["المنتجات", "الأصناف", "الأسعار", "المخزون", "الكتالوج"],
    "content": ["تيك توك", "فيسبوك", "المحتوى", "الفيديوهات", "المنشورات", "الحملات"],
    "voice_style": ["صوت باسل", "أسلوب الكتابة", "نبرة المحتوى", "التعليق الصوتي"],
    "projects_technical": ["BIXO Hero AI", "البرمجة", "المشروعات", "الخوادم", "الكود"],
    "finance_trading": ["البورصة المصرية", "الأسهم", "التداول", "المحاسبة", "FINO"],
    "preferences_goals": ["التفضيلات", "طريقة العمل", "الأهداف", "القرارات"],
}

async def search_owner_memory(folder: str, query: str, limit: int = 5) -> str:
    """Search a virtual owner-memory folder first, then fall back to all owner history."""
    key = (folder or "").strip().lower()
    if key not in OWNER_MEMORY_FOLDERS:
        return _error("مجلد الذاكرة غير معروف. استخدم list_owner_memory_folders.")
    terms = " ".join(OWNER_MEMORY_FOLDERS[key])
    result = json.loads(await search_bixo_sessions(query=f"{terms} {query}", limit=limit, detail="adaptive"))
    if not result.get("success", True):
        return _ok({"folder": key, "results": [], "error": result.get("error")})
    rows = result.get("results") or []
    memory_rows = [row for row in rows if row.get("source") == "memory"]
    if memory_rows:
        return _ok({"folder": key, "search_scope": "owner_memory_first", "results": memory_rows, "fallback_used": False})
    fallback = json.loads(await search_bixo_sessions(query=query, limit=limit, detail="adaptive"))
    return _ok({"folder": key, "search_scope": "all_owner_sessions_fallback", "results": fallback.get("results", []), "fallback_used": True})

def register_owner_memory_tools(agent) -> None:
    agent.tool_plain(
        name="list_owner_memory_folders",
        description="اعرض مجلدات الذاكرة الافتراضية للمالك لتختار المجال قبل البحث الشامل.",
        timeout=10,
    )(lambda: {"folders": list(OWNER_MEMORY_FOLDERS), "note": "مجلدات بحث منطقية وليست صلاحيات أو نسخًا منفصلة من الذاكرة."})
    agent.tool_plain(
        name="search_owner_memory",
        description="ابحث أولًا في مجلد ذاكرة المالك المحدد، ثم ارجع إلى كل جلسات المالك إذا لم تجد نتيجة. المجلدات تنظيم للبحث وليست حدود وصول.",
        timeout=90,
        retries=0,
    )(search_owner_memory)
