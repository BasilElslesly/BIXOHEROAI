"""قائمة مهام الجلسة (GEAR-13).

الغرض: أن يحتفظ الوكيل بخطة العمل داخل الجلسة الجارية الواحدة أثناء مهمة
طويلة، فلا يفقد خطوته بين أداة وأداة. هذه القائمة تختلف عن لوحة المهام
الدائمة: هي مساردة مع الجلسة ولا تُكتب في قاعدة البيانات أبدًا، لأنها
مسودة عمل مؤقتة تخص دورة تنفيذ واحدة.

قرارات التصميم:
* الدوال على القائمة (إضافة/تحديث/حذف/عرض/خلاصة) خالصة قدر الإمكان: بلا
  قراءة ولا كتابة ولا شبكة، حتى يسهل اختبارها في معزل.
* الحالة تُحفظ في الذاكرة مع فهرس معرّف الجلسة، لأن القوائم تخص الجلسات
  المتوازية ولا يجوز أن تتسرب من جلسة إلى أخرى.
"""

from __future__ import annotations

import hashlib
import threading
from contextvars import ContextVar, Token
from dataclasses import dataclass, replace
from datetime import UTC, datetime

# الحد الأقصى لعدد عناصر قائمة الجلسة: يمنع النمو اللامحدود داخل نافذة سياق
# الوكيل ويبقي العرض مختصرًا.
MAX_ITEMS = 50

# حدود طول النص والملاحظة حتى لا يبتلع عنصر واحد نافذة السياق.
MAX_TEXT_CHARS = 300
MAX_NOTE_CHARS = 1000

STATUS_PENDING = "pending"
STATUS_IN_PROGRESS = "in_progress"
STATUS_DONE = "done"
STATUS_BLOCKED = "blocked"
STATUS_CANCELLED = "cancelled"

# الحالات المسموحة، بالترتيب الذي تُعرض به في الخلاصة.
VALID_STATUSES: tuple[str, ...] = (
    STATUS_PENDING,
    STATUS_IN_PROGRESS,
    STATUS_DONE,
    STATUS_BLOCKED,
    STATUS_CANCELLED,
)

# الحالات النشطة: عنصر ما زال عليه عمل.
ACTIVE_STATUSES: tuple[str, ...] = (STATUS_PENDING, STATUS_IN_PROGRESS)

# الحالات التي تُغلق العنصر: أُنجز أو أُلغي.
CLOSED_STATUSES: tuple[str, ...] = (STATUS_DONE, STATUS_CANCELLED)

# رموز العرض لكل حالة.
STATUS_MARKS: dict[str, str] = {
    STATUS_DONE: "✅",
    STATUS_IN_PROGRESS: "⟳",
    STATUS_PENDING: "⏳",
    STATUS_BLOCKED: "⛔",
    STATUS_CANCELLED: "⏹",
}

# أسماء الحالات بالعربية للعرض.
STATUS_LABELS: dict[str, str] = {
    STATUS_PENDING: "منتظر",
    STATUS_IN_PROGRESS: "جارٍ",
    STATUS_DONE: "منجز",
    STATUS_BLOCKED: "متعثر",
    STATUS_CANCELLED: "ملغى",
}


@dataclass(frozen=True)
class TodoItem:
    """عنصر واحد في قائمة مهام الجلسة."""

    id: str
    text: str
    status: str = STATUS_PENDING
    created_at: datetime | None = None
    updated_at: datetime | None = None
    note: str = ""


def _now() -> datetime:
    """الوقت الحالي بتوقيت UTC."""
    return datetime.now(UTC)


def _stamp(moment: datetime | None) -> datetime:
    """يعيد الوقت المطلوب أو الوقت الحالي إن لم يُحدَّد."""
    return moment if moment is not None else _now()


def _make_id(items: list[TodoItem], text: str) -> str:
    """معرّف قصير ومستقر للعنصر: مشتق من النص فلا يتغير عند التحديث.

    الاشتقاق حتمي: نفس النص ونفس القائمة يعطيان نفس المعرّف، ويضاف لاحقة
    رقمية عند التعارض مع عنصر موجود.
    """
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:4]
    existing = {item.id for item in items}
    candidate = f"t{digest}"
    suffix = 1
    while candidate in existing:
        suffix += 1
        candidate = f"t{digest}{suffix}"
    return candidate


def _validate_text(text: str) -> str:
    """يتحقق من نص العنصر ويرجع النسخة النظيفة."""
    clean = str(text or "").strip()
    if not clean:
        raise ValueError("نص العنصر مطلوب، لا يمكن إضافة عنصر بلا نص.")
    if len(clean) > MAX_TEXT_CHARS:
        raise ValueError(
            f"نص العنصر طويل جدًا ({len(clean)} حرفًا)، الحد المسموح {MAX_TEXT_CHARS} حرفًا."
        )
    return clean


def _validate_note(note: str) -> str:
    """يتحقق من الملاحظة ويرجع النسخة النظيفة."""
    clean = str(note or "").strip()
    if len(clean) > MAX_NOTE_CHARS:
        raise ValueError(
            f"الملاحظة طويلة جدًا ({len(clean)} حرفًا)، الحد المسموح {MAX_NOTE_CHARS} حرفًا."
        )
    return clean


def _validate_status(status: str) -> str:
    """يتحقق من أن الحالة معروفة."""
    clean = str(status or "").strip().lower()
    if clean not in VALID_STATUSES:
        allowed = "، ".join(STATUS_LABELS[value] for value in VALID_STATUSES)
        raise ValueError(
            f"حالة غير معروفة: «{status}». الحالات المسموحة: {allowed}."
        )
    return clean


def add_item(
    items: list[TodoItem],
    text: str,
    note: str = "",
    *,
    now: datetime | None = None,
) -> tuple[list[TodoItem], TodoItem]:
    """يضيف عنصرًا جديدًا إلى قائمة المهام ويعيد القائمة الجديدة والعنصر.

    يرفع ValueError إذا كان النص فارغًا أو تجاوزت القائمة الحد الأقصى.
    """
    if len(items) >= MAX_ITEMS:
        raise ValueError(
            f"قائمة المهام وصلت إلى الحد الأقصى ({MAX_ITEMS} عنصرًا). "
            "أنجز عناصر أو ألغِها قبل الإضافة."
        )
    clean_text = _validate_text(text)
    clean_note = _validate_note(note)
    moment = _stamp(now)
    item = TodoItem(
        id=_make_id(list(items), clean_text),
        text=clean_text,
        status=STATUS_PENDING,
        created_at=moment,
        updated_at=moment,
        note=clean_note,
    )
    return [*list(items), item], item


def update_item(
    items: list[TodoItem],
    item_id: str,
    status: str | None = None,
    text: str | None = None,
    note: str | None = None,
    *,
    now: datetime | None = None,
) -> list[TodoItem]:
    """يعدّل عنصرًا قائمًا ويعيد القائمة الجديدة.

    يرفع ValueError إذا كان المعرّف غير موجود أو الحالة غير معروفة.
    الحقول غير المرسلة تبقى كما هي.
    """
    key = str(item_id or "").strip()
    if not key:
        raise ValueError("معرّف العنصر مطلوب.")

    target_index = None
    for index, item in enumerate(items):
        if item.id == key:
            target_index = index
            break
    if target_index is None:
        raise ValueError(f"لا يوجد عنصر بالمعرّف «{key}» في قائمة مهام الجلسة.")

    current = items[target_index]
    changes: dict[str, object] = {}
    if status is not None:
        changes["status"] = _validate_status(status)
    if text is not None:
        changes["text"] = _validate_text(text)
    if note is not None:
        changes["note"] = _validate_note(note)
    changes["updated_at"] = _stamp(now)

    updated = replace(current, **changes)
    new_items = list(items)
    new_items[target_index] = updated
    return new_items


def remove_item(
    items: list[TodoItem],
    item_id: str,
    *,
    now: datetime | None = None,
) -> list[TodoItem]:
    """يلغي عنصرًا (حذف ناعم) بتغيير حالته إلى «ملغى» مع بقاء السجل.

    يرفع ValueError إذا كان المعرّف غير موجود.
    """
    key = str(item_id or "").strip()
    return update_item(items, key, status=STATUS_CANCELLED, now=now)


def next_item(items: list[TodoItem]) -> TodoItem | None:
    """العنصر التالي المقترح: أول عنصر نشط بترتيب الإنشاء."""
    if not items:
        return None
    ordered = sorted(items, key=lambda item: item.created_at or datetime.min.replace(tzinfo=UTC))
    for item in ordered:
        if item.status in ACTIVE_STATUSES:
            return item
    return None


def summary(items: list[TodoItem]) -> dict:
    """خلاصة القائمة: عدد كل حالة والنسبة المئوية للمنجز والإجمالي."""
    counts: dict[str, int] = {status: 0 for status in VALID_STATUSES}
    for item in items:
        if item.status in counts:
            counts[item.status] += 1
    total = len(items)
    active = sum(1 for item in items if item.status in ACTIVE_STATUSES)
    done_percent = round(100 * counts[STATUS_DONE] / total, 1) if total else 0.0
    return {
        "total": total,
        "counts": counts,
        "active": active,
        "done_percent": done_percent,
        "complete": is_complete(items),
        "max_items": MAX_ITEMS,
    }


def render(items: list[TodoItem]) -> str:
    """عرض عربي مختصر لقائمة المهام."""
    if not items:
        return "قائمة مهام الجلسة فارغة حاليًا."

    lines = ["قائمة مهام الجلسة:"]
    ordered = sorted(items, key=lambda item: item.created_at or datetime.min.replace(tzinfo=UTC))
    for index, item in enumerate(ordered, start=1):
        mark = STATUS_MARKS.get(item.status, "•")
        label = STATUS_LABELS.get(item.status, item.status)
        line = f"{index}. {mark} [{item.id}] {item.text} — {label}"
        if item.note:
            line += f" (ملاحظة: {item.note})"
        lines.append(line)

    report = summary(items)
    counts = report["counts"]
    lines.append(
        "الإجمالي: {total} | منجز: {done} | جارٍ: {doing} | منتظر: {pending} | "
        "متعثر: {blocked} | ملغى: {cancelled} | نسبة الإنجاز: {percent}%".format(
            total=report["total"],
            done=counts[STATUS_DONE],
            doing=counts[STATUS_IN_PROGRESS],
            pending=counts[STATUS_PENDING],
            blocked=counts[STATUS_BLOCKED],
            cancelled=counts[STATUS_CANCELLED],
            percent=report["done_percent"],
        )
    )
    return "\n".join(lines)


def is_complete(items: list[TodoItem]) -> bool:
    """هل انتهت القائمة؟ كل العناصر منجزة أو ملغاة ولا عنصر نشط."""
    for item in items:
        if item.status in ACTIVE_STATUSES:
            return False
        if item.status not in CLOSED_STATUSES:
            return False
    return True


# ---------------------------------------------------------------------------
# سياق الجلسة
# ---------------------------------------------------------------------------
# القائمة تخص الجلسة الواحدة: تُحفظ في الذاكرة مع فهرس جلسة، ويُربط
# معرّف الجلسة بمتغير سياق (ContextVar) حتى تنفصل الجلسات المتوازية.

_UNBOUND = ""

_registry: dict[str, list[TodoItem]] = {}
_registry_lock = threading.Lock()

_current_thread: ContextVar[str] = ContextVar(
    "bixo_session_todo_thread", default=_UNBOUND
)


def _key() -> str:
    """معرّف الجلسة المرتبط حالياً، أو قيمة فارغة إن لم تكن هناك جلسة."""
    return _current_thread.get()


def bind_session_todos(thread_id: str) -> Token:
    """يربط قائمة مهام الجلسة الحالية بمعرّف الجلسة ويعيد رمز الربط.

    الربط لا يمسح قائمة موجودة لنفس الجلسة؛ وجلسة جديدة يبدأ بقائمة
    فارغة تلقائيًا.
    """
    key = str(thread_id or "").strip()
    if not key:
        raise ValueError("معرّف الجلسة مطلوب لربط قائمة المهام.")
    with _registry_lock:
        _registry.setdefault(key, [])
    return _current_thread.set(key)


def reset_session_todos(token: Token) -> None:
    """يلغي الربط السابق ويعيد سياق الجلسة كما كان."""
    try:
        _current_thread.reset(token)
    except ValueError:
        _current_thread.set(_UNBOUND)


def current_todos() -> list[TodoItem]:
    """قائمة مهام الجلسة الحالية (نسخة آمنة)."""
    with _registry_lock:
        return list(_registry.get(_key(), []))


def set_current_todos(items: list[TodoItem]) -> list[TodoItem]:
    """يستبدل قائمة مهام الجلسة الحالية ويعيد القائمة المخزنة."""
    with _registry_lock:
        _registry[_key()] = list(items)
        return list(_registry[_key()])


def clear_session_todos(thread_id: str) -> None:
    """يمسح قائمة مهام جلسة بعينها من الذاكرة."""
    key = str(thread_id or "").strip()
    if not key:
        return
    with _registry_lock:
        _registry.pop(key, None)
