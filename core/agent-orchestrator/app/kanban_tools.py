"""أدوات لوحة المهام لـ BASILLIO.

BASILLIO هو مالك اللوحة: ينشئ البطاقات، يوزّعها على الوكلاء، يطلب المراجعة
عبر الفصل (مثل VIRA)، ويسجّل الأحكام. الأدوات هنا لا تمنح صلاحيات جديدة:
كل انتقال يمر على قواعد `app.kanban`، ورفض «لا يمكن» يختلف عن «يجب موافقة»
في نص الرسالة وفي حقل الحالة المرجعة.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from app import kanban as kanban_board
from app.kanban import KanbanError

logger = logging.getLogger(__name__)

DEFAULT_DATABASE_URL = "postgresql:///bixoheroai_orchestrator?user=basil"

# مهلة الأدوات بالثواني؛ العمليات كلها قراءة/كتابة على قاعدة محلية سريعة.
DEFAULT_TIMEOUT = 30


def _database_url() -> str:
    """رابط قاعدة البيانات من الإعدادات، مع رابط افتراضي معروف."""
    try:
        from app.config import Settings

        return Settings().database_url or DEFAULT_DATABASE_URL
    except Exception:  # noqa: BLE001 - الإعدادات اختيارية في هذا السياق
        return DEFAULT_DATABASE_URL


def _parse_due_at(value: str | None) -> datetime | None:
    """يحوّل نصًا لوقت استحقاق إلى تاريخ، أو None."""
    if value is None:
        return None
    clean = str(value).strip()
    if not clean:
        return None
    try:
        parsed = datetime.fromisoformat(clean.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _ok(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _error(message: str) -> str:
    return _ok({"status": "error", "kind": kanban_board.classify_error(message), "message": message})


async def _ensure_schema() -> None:
    """ينشئ جداول اللوحة قبل الاستخدام (idempotent)."""
    await kanban_board.ensure_schema(_database_url())


async def _card_payload(card: kanban_board.Card) -> dict[str, Any]:
    data = card.to_dict()
    data["stale"] = kanban_board.is_stale(card, datetime.now(UTC))
    return data


async def kanban_create(
    title: str,
    body: str = "",
    owner_agent: str = "",
    tags: list[str] | None = None,
    due_at: str = "",
) -> str:
    """أنشئ بطاقة مهمة جديدة على اللوحة."""
    try:
        await _ensure_schema()
        card = await kanban_board.create_card(
            _database_url(),
            title=title,
            body=body,
            owner_agent=owner_agent or None,
            created_by="basillio",
            tags=list(tags or []),
            due_at=_parse_due_at(due_at),
        )
    except KanbanError as exc:
        return _error(exc.message)
    except Exception as exc:  # noqa: BLE001 - الأداة لا ترمي للوكيل
        logger.warning("Kanban create failed: %s", type(exc).__name__)
        return _error("تعذر إنشاء البطاقة بسبب خطأ في قاعدة البيانات.")
    return _ok({"status": "created", "card": await _card_payload(card)})


async def kanban_list(column: str = "", owner: str = "") -> str:
    """اعرض بطاقات اللوحة مع تصفية اختيارية بالعمود أو المالك."""
    try:
        await _ensure_schema()
        cards = await kanban_board.list_cards(
            _database_url(),
            column=column or None,
            owner=owner or None,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Kanban list failed: %s", type(exc).__name__)
        return _error("تعذر قراءة اللوحة بسبب خطأ في قاعدة البيانات.")
    now = datetime.now(UTC)
    payload = []
    for card in cards:
        data = card.to_dict()
        data["stale"] = kanban_board.is_stale(card, now)
        payload.append(data)
    return _ok({"status": "ok", "cards": payload, "count": len(payload)})


async def kanban_show(card_id: int) -> str:
    """اعرض بطاقة واحدة مع تعليقاتها ومراجعها."""
    try:
        await _ensure_schema()
        card = await kanban_board.get_card(_database_url(), int(card_id))
        if card is None:
            return _error("البطاقة غير موجودة.")
        comments = await kanban_board.list_comments(_database_url(), int(card_id))
        refs = await kanban_board.list_refs(_database_url(), int(card_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Kanban show failed: %s", type(exc).__name__)
        return _error("تعذر قراءة البطاقة بسبب خطأ في قاعدة البيانات.")
    return _ok(
        {
            "status": "ok",
            "card": await _card_payload(card),
            "comments": comments,
            "refs": refs,
            "allowed_transitions": list(kanban_board.allowed_transitions(card.column)),
        }
    )


async def kanban_transition(
    card_id: int,
    target: str,
    reason: str = "",
    owner_approval_ref: str = "",
) -> str:
    """انقل بطاقة بين الأعمدة بعد التحقق من قواعد اللوحة."""
    try:
        await _ensure_schema()
        card = await kanban_board.transition_card(
            _database_url(),
            int(card_id),
            target,
            "basillio",
            note=reason,
            owner_approval_ref=owner_approval_ref or None,
        )
    except KanbanError as exc:
        return _error(exc.message)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Kanban transition failed: %s", type(exc).__name__)
        return _error("تعذر تحديث البطاقة بسبب خطأ في قاعدة البيانات.")
    return _ok({"status": "ok", "card": await _card_payload(card)})


async def kanban_comment(card_id: int, text: str) -> str:
    """أضف تعليقًا على بطاقة."""
    try:
        await _ensure_schema()
        comment_id = await kanban_board.add_comment(
            _database_url(), int(card_id), "basillio", text
        )
    except KanbanError as exc:
        return _error(exc.message)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Kanban comment failed: %s", type(exc).__name__)
        return _error("تعذر إضافة التعليق بسبب خطأ في قاعدة البيانات.")
    return _ok({"status": "ok", "comment_id": comment_id})


async def kanban_request_review(card_id: int, reviewer_agent: str = "basillio") -> str:
    """اطلب مراجعة بطاقة من مراجع محدد (مثل VIRA) وانقلها لعمود المراجعة."""
    try:
        await _ensure_schema()
        card = await kanban_board.request_review(
            _database_url(),
            int(card_id),
            reviewer_agent=reviewer_agent or "basillio",
            actor_agent="basillio",
        )
    except KanbanError as exc:
        return _error(exc.message)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Kanban request review failed: %s", type(exc).__name__)
        return _error("تعذر طلب المراجعة بسبب خطأ في قاعدة البيانات.")
    return _ok({"status": "ok", "card": await _card_payload(card)})


async def kanban_review(card_id: int, verdict: str, notes: str = "") -> str:
    """سجّل حكم المراجع على بطاقة: approved أو changes.

    الحكم يُسجَّل باسم المراجع المعيّن للبطاقة (مثل VIRA)؛ فإن لم يكن محددًا
    فالمحكم هو BASILLIO بصفته المراجع الافتراضي.
    """
    try:
        await _ensure_schema()
        current = await kanban_board.get_card(_database_url(), int(card_id))
        if current is None:
            return _error("البطاقة غير موجودة.")
        card = await kanban_board.submit_review_verdict(
            _database_url(),
            int(card_id),
            reviewer_agent=current.reviewer_agent or "basillio",
            verdict=verdict,
            notes=notes,
        )
    except KanbanError as exc:
        return _error(exc.message)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Kanban review failed: %s", type(exc).__name__)
        return _error("تعذر تسجيل حكم المراجعة بسبب خطأ في قاعدة البيانات.")
    return _ok({"status": "ok", "card": await _card_payload(card)})


async def kanban_heartbeat(card_id: int) -> str:
    """حدّث نبض البطاقة للدليل أن العمل ما زال حيًّا."""
    try:
        await _ensure_schema()
        card = await kanban_board.heartbeat(
            _database_url(), int(card_id), actor_agent="basillio"
        )
    except KanbanError as exc:
        return _error(exc.message)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Kanban heartbeat failed: %s", type(exc).__name__)
        return _error("تعذر تحديث النبض بسبب خطأ في قاعدة البيانات.")
    return _ok({"status": "ok", "card": await _card_payload(card)})


async def kanban_link(from_id: int, to_id: int, relation: str = "relates") -> str:
    """اربط بطاقتين: relates أو blocks أو duplicates."""
    try:
        await _ensure_schema()
        link = await kanban_board.link_cards(
            _database_url(), int(from_id), int(to_id), relation
        )
    except KanbanError as exc:
        return _error(exc.message)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Kanban link failed: %s", type(exc).__name__)
        return _error("تعذر ربط البطاقات بسبب خطأ في قاعدة البيانات.")
    return _ok({"status": "ok", "link": link})


def register_kanban_tools(agent) -> None:
    """يسجّل أدوات لوحة المهام على وكيل BASILLIO."""
    agent.tool_plain(
        name="kanban_create",
        description=(
            "أنشئ بطاقة مهمة على لوحة BASILLIO. "
            "المطلوب: العنوان، واختياري: الوصف والمالك (من وكلاء BIXO) "
            "والوسوم وموعد الاستحقاق."
        ),
        timeout=DEFAULT_TIMEOUT,
        retries=0,
    )(kanban_create)
    agent.tool_plain(
        name="kanban_list",
        description=(
            "اعرض بطاقات لوحة المهام. "
            "الاختياري: العمود (backlog أو doing أو review أو done أو blocked) "
            "واسم المالك."
        ),
        timeout=DEFAULT_TIMEOUT,
        retries=0,
    )(kanban_list)
    agent.tool_plain(
        name="kanban_show",
        description="اعرض بطاقة واحدة وتعليقاتها ومراجعها والانتقالات المسموحة منها.",
        timeout=DEFAULT_TIMEOUT,
        retries=0,
    )(kanban_show)
    agent.tool_plain(
        name="kanban_transition",
        description=(
            "انقل بطاقة بين أعمدة اللوحة. المسموح: backlog إلى doing أو blocked، "
            "doing إلى review أو blocked، review إلى done أو doing أو blocked، "
            "blocked إلى doing بعد رفع سبب الحظر. reason إلزامي عند الإلغاء أو رفع الحظر."
        ),
        timeout=DEFAULT_TIMEOUT,
        retries=0,
    )(kanban_transition)
    agent.tool_plain(
        name="kanban_comment",
        description="أضف تعليقًا على بطاقة مهمة (تعليق مسجّل في تاريخ البطاقة).",
        timeout=DEFAULT_TIMEOUT,
        retries=0,
    )(kanban_comment)
    agent.tool_plain(
        name="kanban_request_review",
        description=(
            "اطلب مراجعة بطاقة من مراجع محدد مثل VIRA وانقلها إلى عمود المراجعة. "
            "المراجع الافتراضي BASILLIO."
        ),
        timeout=DEFAULT_TIMEOUT,
        retries=0,
    )(kanban_request_review)
    agent.tool_plain(
        name="kanban_review",
        description=(
            "سجّل حكم المراجعة على بطاقة: approved يعني اعتمادًا وchanges يعني "
            "عودة العمل. لا يمكن إنهاء بطاقة إلا بحكم approved."
        ),
        timeout=DEFAULT_TIMEOUT,
        retries=0,
    )(kanban_review)
    agent.tool_plain(
        name="kanban_heartbeat",
        description="حدّث نبض البطاقة للدليل أن العمل ما زال حيًّا (يكشف البطاقات المتعثرة).",
        timeout=DEFAULT_TIMEOUT,
        retries=0,
    )(kanban_heartbeat)
    agent.tool_plain(
        name="kanban_link",
        description="اربط بطاقتين: relates أو blocks أو duplicates.",
        timeout=DEFAULT_TIMEOUT,
        retries=0,
    )(kanban_link)


__all__ = [
    "kanban_comment",
    "kanban_create",
    "kanban_heartbeat",
    "kanban_link",
    "kanban_list",
    "kanban_request_review",
    "kanban_review",
    "kanban_show",
    "kanban_transition",
    "register_kanban_tools",
]
