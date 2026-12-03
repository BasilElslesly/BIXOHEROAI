"""Three-level control panel for the owner's Telegram inboxes.

Level 1  the six sections            (الوكلاء · المشاريع · المهام · الذاكرة · الموافقات · حالة النظام)
Level 2  the items inside a section  (agents / projects / tasks / memory / approvals)
Level 3  the execution card          (responsibilities, status, commands, run action)

Every screen is a pure ``(html, keyboard)`` pair over :class:`DashboardData`, so the
whole navigation is unit-testable without Telegram.

Design guarantees required by the owner:
- back button returns to the *previous* screen, home returns to level 1;
- lists paginate (``PAGE_SIZE`` items per page) and show their page number;
- refreshing a status re-renders only the active card instead of rebuilding menus;
- navigation never touches conversation state, so the conversation context survives;
- running and failed operations stay visible with the failure/rejection reason;
- approve/reject buttons carry both the operation id and its version, so a stale
  card cannot decide a newer request.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

try:  # package import (tests, orchestrator) vs script import (systemd adapter)
    from apps.assistant import bot_menu
except ImportError:  # pragma: no cover - exercised by the running service
    import bot_menu

PAGE_SIZE = 4
MEMORY_GROUP_LABELS = {
    "user": "بيانات المستخدم",
    "projects": "المشروعات",
    "conversations": "المحادثات",
    "agents": "معرفة الوكلاء",
    "experiments": "التجارب",
    "decisions": "القرارات",
}
STATUS_LABELS = {
    "running": "⏳ قيد التنفيذ",
    "completed": "✅ مكتملة",
    "failed": "❌ فاشلة",
    "blocked": "⛔ متوقفة",
}

# The six sections of level 1, in the owner's order.
SECTIONS: tuple[tuple[str, str, str], ...] = (
    ("agents", "👥", "الوكلاء", "استدعاء وتوجيه"),
    ("projects", "📁", "المشاريع", "متابعة وإدارة"),
    ("tasks", "🗂", "المهام", "قيد التنفيذ والمراجعة"),
    ("memory", "🧠", "الذاكرة", "بحث واسترجاع"),
    ("approvals", "🔐", "الموافقات", "قرارات المالك"),
    ("system", "⚙️", "حالة النظام", "الصحة والأخطاء"),
)


@dataclass
class DashboardData:
    """Everything a screen may render. Never holds secrets."""

    profile: str = "bixo"
    health: dict[str, Any] = field(default_factory=dict)
    approvals: list[dict[str, Any]] = field(default_factory=list)
    operations: list[dict[str, Any]] = field(default_factory=list)
    projects: list[dict[str, Any]] = field(default_factory=list)
    memory: list[dict[str, Any]] = field(default_factory=list)
    context: dict[str, Any] = field(default_factory=dict)
    preferred_agent: str | None = None
    pending_task: str = ""
    pending_agent: str = ""

    def op(self, op_id: str) -> dict[str, Any] | None:
        for row in self.operations:
            if row.get("op_id") == op_id:
                return row
        return None


def esc(text: Any) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def button(label: str, data: str) -> dict[str, str]:
    assert len(data.encode()) <= 64, f"callback too long: {data}"
    return {"text": label, "callback_data": data}


def agent_label(agent_id: str) -> str:
    entry = bot_menu.MENU.get(agent_id)
    if entry is None:
        return agent_id
    return entry.title.split(" — ")[0]


def agent_role(agent_id: str) -> str:
    entry = bot_menu.MENU.get(agent_id)
    if entry is None:
        return ""
    return entry.title.split(" — ", 1)[1] if " — " in entry.title else entry.owns[:40]


def agent_available(agent_id: str, data: DashboardData) -> bool:
    if (data.health.get("estop") or {}).get("enabled"):
        return False
    return True


# --------------------------------------------------------------------------- level 1
def home_text(data: DashboardData) -> str:
    running = len([op for op in data.operations if op.get("status") == "running"])
    failed = len([op for op in data.operations if op.get("status") in {"failed", "blocked"}])
    status = data.health.get("status", "غير معروف")
    lines = [
        "🧠 <b>BASILLIO – المشرف العام</b>",
        "توزيع المهام وإدارة الوكلاء ومتابعة التنفيذ",
        f"الحالة: <b>{esc(status)}</b> · متاح" if not data.health.get("estop", {}).get("enabled")
        else f"الحالة: <b>{esc(status)}</b> · ⛔ إيقاف شامل",
        "",
        f"الموافقات المعلقة: <b>{len(data.approvals)}</b> · "
        f"قيد التنفيذ: <b>{running}</b> · فاشلة: <b>{failed}</b>",
        "",
        "<b>اختر القسم</b>",
    ]
    for key, emoji, title, subtitle in SECTIONS:
        count = _section_count(data, key)
        suffix = f" ({count})" if count else ""
        lines.append(f"{emoji} <b>{esc(title)}</b>{suffix} — {esc(subtitle)}")
    lines += ["", "<b>الوكلاء المتاحون</b>"]
    for agent_id in bot_menu.menu_agents(data.profile):
        entry = bot_menu.MENU.get(agent_id)
        if entry is None:
            continue
        state = "متاح" if agent_available(agent_id, data) else "موقوف"
        lines.append(f"{entry.emoji} <b>{esc(agent_label(agent_id))}</b> · {esc(agent_role(agent_id))}\n   {state}")
    return "\n".join(lines)


def home_keyboard(data: DashboardData) -> dict:
    rows: list[list[dict[str, str]]] = []
    pair: list[dict[str, str]] = []
    for key, emoji, title, _ in SECTIONS:
        count = _section_count(data, key)
        label = f"{emoji} {title}" + (f" ({count})" if count else "")
        pair.append(button(label, f"ui:s:{key}"))
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    rows.append([button("🔄 تحديث", "ui:rf"), button("🧾 السياق", "ui:cx")])
    return {"inline_keyboard": rows}


def _section_count(data: DashboardData, key: str) -> int:
    if key == "agents":
        return len(bot_menu.menu_agents(data.profile))
    if key == "projects":
        return len(data.projects)
    if key == "tasks":
        return len([op for op in data.operations if op.get("status") in {"running", "failed", "blocked"}])
    if key == "memory":
        return len(data.memory)
    if key == "approvals":
        return len(data.approvals)
    return 0


# --------------------------------------------------------------------------- level 2
def section_items(data: DashboardData, section: str) -> list[tuple[str, str, str]]:
    """Return ``(callback_suffix, label, subtitle)`` triples for a section."""
    if section == "agents":
        items = []
        for agent_id in bot_menu.menu_agents(data.profile):
            entry = bot_menu.MENU.get(agent_id)
            if entry is None:
                continue
            state = "متاح" if agent_available(agent_id, data) else "موقوف"
            items.append((agent_id, f"{entry.emoji} {agent_label(agent_id)}", f"{agent_role(agent_id)} · {state}"))
        return items
    if section == "projects":
        return [
            (
                str(project.get("slug") or project.get("id") or index),
                str(project.get("title") or project.get("slug") or "مشروع"),
                " · ".join(
                    part
                    for part in (
                        str(project.get("status") or ""),
                        f"تقدّم {project.get('progress')}%" if project.get("progress") is not None else "",
                        str(project.get("stack") or ""),
                        f"{project.get('files_count')} ملف" if project.get("files_count") is not None else "",
                        f"{project.get('tests_count')} اختبار" if project.get("tests_count") else "بلا اختبارات",
                    )
                    if part
                ),
            )
            for index, project in enumerate(data.projects)
        ]
    if section == "tasks":
        return [
            (op["op_id"], f"{STATUS_LABELS.get(op.get('status'), op.get('status'))} · {agent_label(op.get('agent', ''))}",
             str(op.get("task") or "")[:60])
            for op in data.operations
            if op.get("status") in {"running", "failed", "blocked"}
        ]
    if section == "memory":
        return [
            (
                str(item.get("id", index)),
                f"[{MEMORY_GROUP_LABELS.get(item.get('group', ''), item.get('type', 'memory'))}]",
                " · ".join(
                    part
                    for part in (
                        f"صلة {item.get('relevance')}" if item.get("relevance") is not None else "",
                        str(item.get("source") or ""),
                        str(item.get("created_at") or "")[:10],
                        str(item.get("preview") or item.get("content") or "")[:70],
                    )
                    if part
                ),
            )
            for index, item in enumerate(data.memory)
        ]
    if section == "approvals":
        return [
            (str(item.get("code")), f"{item.get('domain')}", str(item.get("summary") or "")[:60])
            for item in data.approvals
        ]
    return []


def section_text(data: DashboardData, section: str, page: int = 0) -> str:
    meta = next((row for row in SECTIONS if row[0] == section), ("", "📁", "قسم", ""))
    _, emoji, title, subtitle = meta
    items = section_items(data, section)
    total_pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    chunk = items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]

    lines = [f"{emoji} <b>{esc(title)}</b> — {esc(subtitle)}", ""]
    if not items:
        empty = {
            "projects": "لا توجد مشاريع مسجّلة بعد.",
            "tasks": "لا توجد مهام قيد التنفيذ أو فاشلة.",
            "memory": "لا توجد عناصر ذاكرة مسترجعة.",
            "approvals": "لا توجد موافقات معلقة. ✅",
        }.get(section, "لا توجد عناصر.")
        lines.append(empty)
    else:
        lines.append(f"الصفحة {page + 1} من {total_pages} · العناصر {len(items)}")
        lines.append("")
        for _, label, subtitle_text in chunk:
            lines.append(f"• <b>{esc(label)}</b>\n   {esc(subtitle_text)}")
    if section == "tasks":
        failed = [op for op in data.operations if op.get("status") in {"failed", "blocked"}]
        if failed:
            lines += ["", "<b>أسباب الفشل</b>"]
            for op in failed[:3]:
                lines.append(f"• {esc(op.get('title') or op.get('agent'))}: {esc(op.get('reason') or 'بلا سبب مسجّل')}")
    return "\n".join(lines)


def section_keyboard(data: DashboardData, section: str, page: int = 0) -> dict:
    items = section_items(data, section)
    total_pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    rows: list[list[dict[str, str]]] = []
    for suffix, label, _ in items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]:
        if section == "agents":
            rows.append([button(label, f"ui:a:{suffix}")])
        elif section == "tasks":
            rows.append([button(label, f"ui:op:{suffix}")])
        elif section == "approvals":
            item = next((row for row in data.approvals if row.get("code") == suffix), {})
            version = int(item.get("version", 0))
            rows.append([
                button(f"✅ {suffix}", f"ui:ap:{suffix}:{version}:y"),
                button(f"❌ {suffix}", f"ui:ap:{suffix}:{version}:n"),
            ])
        else:
            rows.append([button(label, f"ui:x:{section}:{suffix}")])
    nav: list[dict[str, str]] = []
    if page > 0:
        nav.append(button("◀️ السابق", f"ui:pg:{section}:{page - 1}"))
    if page + 1 < total_pages:
        nav.append(button("التالي ▶️", f"ui:pg:{section}:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([button("⬅️ رجوع", "ui:bk"), button("🏠 الرئيسية", "ui:h")])
    return {"inline_keyboard": rows}


# --------------------------------------------------------------------------- level 3
def agent_text(data: DashboardData, agent_id: str) -> str:
    entry = bot_menu.MENU.get(agent_id)
    if entry is None:
        return "الوكيل غير معروف."
    state = "متاح" if agent_available(agent_id, data) else "موقوف"
    ops = [op for op in data.operations if op.get("agent") == agent_id][:3]
    lines = [
        f"<b>{entry.emoji} {esc(entry.title)}</b>",
        f"الحالة: <b>{state}</b>" + (" · ✅ مختار حاليًا" if data.preferred_agent == agent_id else ""),
        "",
        "<b>المسؤوليات</b>",
        esc(entry.owns),
        "",
        "<b>القدرات</b>",
        "• استلام مهمة وتوجيهها",
        "• تشغيل مهمة ومتابعة نتيجتها",
        "• إظهار حالة التنفيذ وأي فشل",
        "",
        "<b>الأوامر المتاحة</b>",
        "• إرسال مهمة — تكتب المهمة ثم تؤكد التوجيه",
        "• اختيار كافتراضي — توجيه الطلبات القادمة إليه",
        "• جرّب المثال — تشغيل مثال جاهز فورًا",
        "",
        "<b>مثال جاهز</b>",
        f"<code>{esc(entry.example)}</code>",
    ]
    if ops:
        lines += ["", "<b>آخر عمليات هذا الوكيل</b>"]
        for op in ops:
            lines.append(f"• {STATUS_LABELS.get(op.get('status'), '—')} — {esc(str(op.get('task'))[:50])}")
    return "\n".join(lines)


def agent_keyboard(data: DashboardData, agent_id: str) -> dict:
    rows = [
        [button("✏️ إرسال مهمة", f"ui:t:{agent_id}")],
        [button("✅ اختيار كافتراضي", f"ui:pk:{agent_id}"), button("▶️ جرّب المثال", f"ui:ty:{agent_id}")],
        [button("⬅️ رجوع", "ui:bk"), button("🏠 الرئيسية", "ui:h")],
    ]
    return {"inline_keyboard": rows}


def confirm_text(data: DashboardData) -> str:
    target = data.pending_agent or data.preferred_agent or "basillio"
    candidates = [a for a in bot_menu.menu_agents(data.profile) if a != target][:3]
    lines = [
        "🧭 <b>تأكيد التوجيه</b>",
        "",
        f"<b>المهمة</b>\n<code>{esc(data.pending_task[:600] or '—')}</code>",
        "",
        f"<b>الوكيل المقترح:</b> {esc(agent_label(target))}",
        "",
        "<b>وكلاء بدلاء</b>",
    ]
    lines += [f"• {esc(agent_label(agent))} — {esc(agent_role(agent))}" for agent in candidates] or ["• لا بدائل"]
    lines += ["", "أكّد التوجيه للبدء، أو ارجع لتغيير الوكيل."]
    return "\n".join(lines)


def confirm_keyboard(data: DashboardData) -> dict:
    target = data.pending_agent or data.preferred_agent or "basillio"
    rows = [[button("✅ تأكيد وبدء التنفيذ", f"ui:go:{target}")]]
    alternatives = [a for a in bot_menu.menu_agents(data.profile) if a != target][:2]
    if alternatives:
        rows.append([button(f"↪️ توجيه إلى {agent_label(a)}", f"ui:go:{a}") for a in alternatives])
    rows.append([button("⬅️ رجوع", "ui:bk"), button("🏠 الرئيسية", "ui:h")])
    return {"inline_keyboard": rows}


def operation_text(data: DashboardData, op_id: str) -> str:
    op = data.op(op_id)
    if op is None:
        return "العملية غير موجودة أو انتهت."
    lines = [
        f"📄 <b>عملية {esc(op_id)}</b>",
        f"• الوكيل: <b>{esc(agent_label(str(op.get('agent'))))}</b>",
        f"• الحالة: <b>{STATUS_LABELS.get(op.get('status'), esc(op.get('status')))}</b>",
        f"• العمر: {esc(op.get('age_seconds', 0))} ثانية",
        "",
        f"<b>المهمة</b>\n<code>{esc(str(op.get('task'))[:600])}</code>",
    ]
    if op.get("reason"):
        lines += ["", f"<b>سبب التوقف/الفشل</b>\n{esc(op['reason'])}"]
    if op.get("answer"):
        lines += ["", f"<b>النتيجة</b>\n{esc(str(op.get('answer'))[:1500])}"]
    if op.get("status") == "running":
        lines += ["", "التنفيذ ما زال جاريًا — اضغط تحديث."]
    return "\n".join(lines)


def operation_keyboard(data: DashboardData, op_id: str) -> dict:
    return {
        "inline_keyboard": [
            [button("🔄 تحديث الحالة", f"ui:op:{op_id}")],
            [button("🔁 إعادة المحاولة", f"ui:re:{op_id}")],
            [button("⬅️ رجوع", "ui:bk"), button("🏠 الرئيسية", "ui:h")],
        ]
    }


def memory_item_text(data: DashboardData, index: str) -> str:
    try:
        item = data.memory[int(index)]
    except (ValueError, IndexError):
        return "عنصر الذاكرة غير موجود."
    return (
        f"🧠 <b>عنصر ذاكرة</b>\n"
        f"• النوع: <code>{esc(item.get('type', '—'))}</code>\n"
        f"• المصدر: <code>{esc(item.get('source', '—'))}</code>\n\n"
        f"<code>{esc(str(item.get('preview') or item.get('content') or '')[:1200])}</code>"
    )


def project_text(data: DashboardData, index: str) -> str:
    try:
        item = data.projects[int(index)]
    except (ValueError, IndexError):
        return "المشروع غير موجود."
    return (
        f"📁 <b>{esc(item.get('title') or 'مشروع')}</b>\n\n"
        f"{esc(str(item.get('summary') or item.get('content') or '')[:1500])}"
    )


def context_text(data: DashboardData) -> str:
    convo = data.context.get("conversation", {}) or {}
    memory = data.context.get("memory", {}) or {}
    lines = [
        "🧾 <b>سياق المحادثة الحالية</b>",
        f"• ملخّص: {convo.get('summary_chars', 0)} حرف · أدوار مُلخّصة: {convo.get('folded_turns', 0)}",
        f"• أدوار حرفية: {convo.get('recent_turns_verbatim', 0)} من {convo.get('turns_received', 0)}",
        f"• ذاكرة مسترجعة: {memory.get('blocks_total', 0)} كتلة",
        "",
        f"<b>المشروع الحالي:</b> {esc((data.projects[0].get('title') if data.projects else '—'))}",
        f"<b>الوكيل القادم:</b> {esc(agent_label(data.preferred_agent or 'basillio'))}",
    ]
    if data.pending_task:
        lines += ["", f"<b>مهمة معلّقة:</b> <code>{esc(data.pending_task[:200])}</code>"]
    return "\n".join(lines)


def context_keyboard(data: DashboardData) -> dict:
    return {
        "inline_keyboard": [
            [button("🧹 مسح سياق المحادثة", "ui:cx:clear")],
            [button("⬅️ رجوع", "ui:bk"), button("🏠 الرئيسية", "ui:h")],
        ]
    }


def system_text(data: DashboardData) -> str:
    mcp = (data.health.get("mcp") or {})
    guard = (data.health.get("content_guard") or {})
    estop = (data.health.get("estop") or {})
    return "\n".join([
        "⚙️ <b>حالة النظام</b>",
        f"• الحالة: <b>{esc(data.health.get('status', '—'))}</b>",
        f"• المصادقة: <code>{esc(data.health.get('auth', '—'))}</code>",
        f"• التخزين: <code>{esc(data.health.get('persistence', '—'))}</code>",
        f"• حارس المحتوى: <code>{esc(guard.get('status', '—'))}</code> ({esc(guard.get('guarded_agents', 0))})",
        f"• MCP: {esc(mcp.get('configured', 0))} خادم · {esc(mcp.get('status', '—'))}",
        f"• إيقاف شامل: {'نعم ⛔' if estop.get('enabled') else 'لا ✅'}"
        + (f" — {esc(estop.get('reason'))}" if estop.get('reason') else ""),
        f"• عمليات فاشلة: <b>{len([op for op in data.operations if op.get('status') in {'failed', 'blocked'}])}</b>",
    ])


def system_keyboard(data: DashboardData) -> dict:
    return {
        "inline_keyboard": [
            [button("🗂 المهام", "ui:s:tasks"), button("🔐 الموافقات", "ui:s:approvals")],
            [button("⬅️ رجوع", "ui:bk"), button("🏠 الرئيسية", "ui:h")],
        ]
    }


# --------------------------------------------------------------------------- dispatch
def render(data: DashboardData, screen: str, param: str | None = None, page: int = 0) -> tuple[str, dict]:
    if screen == "sys" or (screen == "s" and param == "system"):
        return system_text(data), system_keyboard(data)
    if screen == "s" and param:
        return section_text(data, param, page), section_keyboard(data, param, page)
    if screen == "a" and param:
        return agent_text(data, param), agent_keyboard(data, param)
    if screen == "op" and param:
        return operation_text(data, param), operation_keyboard(data, param)
    if screen == "cf":
        return confirm_text(data), confirm_keyboard(data)
    if screen == "cx":
        return context_text(data), context_keyboard(data)
    return home_text(data), home_keyboard(data)


def parse_callback(data: str) -> tuple[list[str], int] | None:
    """``ui:pg:tasks:2`` -> (["pg", "tasks", "2"], page=2)."""
    if not data.startswith("ui:"):
        return None
    parts = data.split(":")[1:]
    if not parts or not parts[0]:
        return None
    page = 0
    if parts[0] == "pg" and len(parts) >= 3:
        try:
            page = int(parts[2])
        except ValueError:
            page = 0
        return ["pg", parts[1]], page
    return parts, page
