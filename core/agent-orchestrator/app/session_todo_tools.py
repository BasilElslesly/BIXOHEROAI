"""أدوات قائمة مهام الجلسة (GEAR-13) التي يستعملها الوكيل أثناء التنفيذ.

الأدوات هنا خفيفة على الذاكرة فقط: لا قاعدة بيانات، ولا شبكة، ولا ملفات.
كل أداة ترجع نصًا عربيًا جاهزًا للعرض في رد الوكيل حتى لا يضطر إلى
تفكيك بيانات خام، والنتائج متاحة أيضًا للأداة عبر نفس الدوال.

تسجيل الأدوات يتم دالًا عبر `register_session_todo_tools` بالنمط نفسه
المعتمد في بقية المشروع: `agent.tool_plain(...)`.
"""

from __future__ import annotations

import logging

from app import session_todo

logger = logging.getLogger(__name__)

# مهلة الأدوات بالثواني: العمليات كلها في الذاكرة.
TOOL_TIMEOUT_SECONDS = 10


def todo_add(text: str, note: str = "") -> str:
    """يضيف عنصرًا إلى قائمة مهام الجلسة ويعرض القائمة بعد الإضافة."""
    try:
        items = session_todo.current_todos()
        new_items, item = session_todo.add_item(items, text, note)
    except ValueError as exc:
        return f"تعذّرت الإضافة: {exc}"

    session_todo.set_current_todos(new_items)
    return (
        f"أُضيف العنصر [{item.id}] إلى قائمة مهام الجلسة.\n"
        + session_todo.render(new_items)
    )


def todo_update(item_id: str, status: str, text: str = "", note: str = "") -> str:
    """يعدّل حالة عنصر أو نصه أو ملاحظته في قائمة مهام الجلسة."""
    if not str(status or "").strip():
        return "تعذّر التحديث: حالة العنصر مطلوبة."

    changes: dict[str, str] = {}
    if str(text or "").strip():
        changes["text"] = str(text)
    if str(note or "").strip():
        changes["note"] = str(note)

    try:
        items = session_todo.current_todos()
        new_items = session_todo.update_item(items, item_id, status=status, **changes)
    except ValueError as exc:
        return f"تعذّر التحديث: {exc}"

    session_todo.set_current_todos(new_items)
    return (
        f"حُدّث العنصر [{str(item_id).strip()}] إلى الحالة «{str(status).strip()}».\n"
        + session_todo.render(new_items)
    )


def todo_list() -> str:
    """يعرض قائمة مهام الجلسة الحالية مع خلاصة العدد والنسب."""
    items = session_todo.current_todos()
    return session_todo.render(items)


def todo_next() -> str:
    """يعرض العنصر التالي المقترح في قائمة مهام الجلسة."""
    items = session_todo.current_todos()
    item = session_todo.next_item(items)
    if item is None:
        if not items:
            return "لا توجد قائمة مهام في الجلسة الحالية، والعنصر التالي غير موجود."
        return "لا يوجد عنصر نشط في قائمة مهام الجلسة؛ كل العناصر منجزة أو ملغاة."
    mark = session_todo.STATUS_MARKS.get(item.status, "•")
    label = session_todo.STATUS_LABELS.get(item.status, item.status)
    line = f"العنصر التالي المقترح: {mark} [{item.id}] {item.text} — {label}"
    if item.note:
        line += f" (ملاحظة: {item.note})"
    return line


def todo_clear() -> str:
    """يمسح قائمة مهام الجلسة الحالية فقط."""
    session_todo.set_current_todos([])
    return "أُفرغت قائمة مهام الجلسة الحالية."


def register_session_todo_tools(agent) -> None:
    """يسجّل أدوات قائمة مهام الجلسة على الوكيل المعطى."""
    agent.tool_plain(
        name="todo_add",
        description=(
            "أضف عنصرًا إلى قائمة مهام الجلسة. استخدمها عند بداية مهمة طويلة "
            "لتسجيل الخطوات بالترتيب، ثم حدّث حالتها أثناء التنفيذ."
        ),
        timeout=TOOL_TIMEOUT_SECONDS,
        retries=0,
    )(todo_add)
    agent.tool_plain(
        name="todo_update",
        description=(
            "عدّل عنصرًا في قائمة مهام الجلسة بالمعرّف. الحالات المسموحة: "
            "pending أو in_progress أو done أو blocked أو cancelled."
        ),
        timeout=TOOL_TIMEOUT_SECONDS,
        retries=0,
    )(todo_update)
    agent.tool_plain(
        name="todo_list",
        description="اعرض قائمة مهام الجلسة الحالية مع خلاصة عدد كل حالة ونسبة الإنجاز.",
        timeout=TOOL_TIMEOUT_SECONDS,
        retries=0,
    )(todo_list)
    agent.tool_plain(
        name="todo_next",
        description="اعرض العنصر التالي المقترح في قائمة مهام الجلسة.",
        timeout=TOOL_TIMEOUT_SECONDS,
        retries=0,
    )(todo_next)
    agent.tool_plain(
        name="todo_clear",
        description="أفرغ قائمة مهام الجلسة الحالية فقط.",
        timeout=TOOL_TIMEOUT_SECONDS,
        retries=0,
    )(todo_clear)
