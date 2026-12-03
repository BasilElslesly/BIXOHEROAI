"""Button menus for the BIXO / DIVA / trading-accounting Telegram adapters.

The owner asked for a visual list instead of memorising slash commands, split by
bot so each inbox shows only its own team:

- BIXO  (المشرف + البرمجة): BASILLIO, SIRA, BIXO, NIRO, VIRA
- DIVA  (المحتوى والنمو): DIVA, WAVICA, SIRA
- TINO  (احتياطي: التداول والمحاسبة): TIRO, FINO

Design rules:
- the menu only *routes* a request; it never grants a tool or widens permissions;
- the owner always sees the full set regardless of profile (profile limits apply to
  secondary users only, and today no secondary user reaches these menus);
- every card explains what the agent owns and gives one copy-paste example, so the
  owner never has to guess the right wording.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class MenuEntry:
    agent_id: str
    emoji: str
    title: str
    owns: str
    example: str


MENU: dict[str, MenuEntry] = {
    "basillio": MenuEntry(
        "basillio", "🧭", "باسيليو — مدير النظام",
        "الإشراف والتنسيق، توزيع المهام، حالة النظام، الموافقات، التقارير",
        "اعرض لي حالة النظام والمهام المعلقة",
    ),
    "sira": MenuEntry(
        "sira", "🔍", "سيرا — البحث والمصادر",
        "البحث والتحقق من المصادر، التحليل، تقارير المعرفة والتحقق اليومي",
        "ابحث عن آخر تطورات أسعار الذهب وقارنها بمصدرين موثوقين",
    ),
    "bixo": MenuEntry(
        "bixo", "💻", "بيكسو — البرمجة",
        "كتابة الكود وإصلاحه، الاختبارات، الأتمتة الهندسية، صيانة المشاريع",
        "اكتب ملف فيه دالة add مع اختبارين pytest وشغل الاختبارات",
    ),
    "niro": MenuEntry(
        "niro", "🧪", "نيرو — المراجعة والتحليل الفني",
        "مراجعة الكود والتغييرات، التحليل التقني، مراجعة قرارات التنفيذ (قراءة فقط)",
        "راجع آخر تغييرات الكود وقولي إيه المخاطر قبل النشر",
    ),
    "vira": MenuEntry(
        "vira", "🛡️", "فيرا — الأمن والصلاحيات",
        "مراجعة أمنية للكود، الثغرات، الصلاحيات، فحص ما قبل النشر (قراءة فقط)",
        "راجع صلاحيات الخدمات وحدد أي خطر أمني",
    ),
    "diva": MenuEntry(
        "diva", "🎨", "ديفا — إنتاج المحتوى",
        "الصور والفيديو والصوت والتصميم والسيناريوهات والمحتوى الإبداعي",
        "صمم لي صورة إعلانية للمنتج الجديد",
    ),
    "wavica": MenuEntry(
        "wavica", "📣", "وافيكا — التسويق وإدارة الصفحات",
        "التسويق، إدارة صفحات التواصل، الحملات، المبيعات والمتاجر",
        "جهّز خطة أسبوع لمحتوى صفحة المتجر ومواعيد النشر",
    ),
    "tiro": MenuEntry(
        "tiro", "📈", "تيرو — التداول والاستثمار",
        "الأسهم والبورصة، تحليل المؤشرات، محافظ الاستثمار (قراءة وتحليل)",
        "حلّل سهم فوري على البورصة المصرية وقولي أهم مستويات الدعم والمقاومة",
    ),
    "fino": MenuEntry(
        "fino", "🧾", "فينو — المحاسبة",
        "المحاسبة والقيود والفواتير والميزانيات والمخزون",
        "اعمل ملخص مصروفات الشهر وقيد الفواتير",
    ),
}

PROFILES: dict[str, tuple[str, ...]] = {
    # BASILLIO is the system manager, so he is present in every inbox: any bot can
    # report status, list approvals or hand work to the right specialist.
    "bixo": ("basillio", "sira", "bixo", "niro", "vira"),
    "diva": ("basillio", "diva", "wavica", "sira"),
    "tino": ("basillio", "tiro", "fino"),
}

PROFILE_TITLES = {
    "bixo": "🧠 بيكسو — فريق العمل الكامل",
    "diva": "🎨 ديفا — المحتوى والتسويق",
    "tino": "📊 بوت التداول والمحاسبة",
}

ALL_AGENTS = tuple(MENU)


def profile_from_env(default: str = "bixo") -> str:
    return os.getenv("BIXO_TELEGRAM_PROFILE", default)


def allowed_agents(profile: str, role: str = "owner") -> tuple[str, ...]:
    """Permissions: the owner is never limited by a bot profile."""
    if role == "owner":
        return ALL_AGENTS
    return PROFILES.get(profile, PROFILES["bixo"])


def menu_agents(profile: str) -> tuple[str, ...]:
    """What a given inbox displays. The split is deliberate UX, not a permission wall:
    the owner can still type any request in any bot and it will be routed correctly."""
    return PROFILES.get(profile, PROFILES["bixo"])


def entries(profile: str, role: str = "owner") -> list[MenuEntry]:
    return [MENU[agent] for agent in menu_agents(profile) if agent in MENU]


def menu_text(profile: str, role: str = "owner", preferred: str | None = None) -> str:
    title = PROFILE_TITLES.get(profile, PROFILE_TITLES["bixo"])
    lines = [title, "اختر من الأزرار تحت، أو ابعت طلبك بالعربي عادي.", ""]
    for entry in entries(profile, role):
        marker = " ✅" if preferred == entry.agent_id else ""
        lines.append(f"{entry.emoji} {entry.title}{marker}\n   • {entry.owns}")
    lines.append("")
    lines.append("أوامر سريعة: /menu القائمة · /code تنفيذ برمجي · /approvals الموافقات · /new محادثة جديدة")
    return "\n".join(lines)


def menu_keyboard(profile: str, role: str = "owner") -> dict:
    """Two columns, one button per agent, callback data ``pick:<agent>``."""
    rows: list[list[dict[str, str]]] = []
    row: list[dict[str, str]] = []
    for entry in entries(profile, role):
        row.append({"text": f"{entry.emoji} {entry.title.split(' — ')[0]}", "callback_data": f"pick:{entry.agent_id}"})
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([{"text": "🏠 القائمة", "callback_data": "pick:menu"}])
    return {"inline_keyboard": rows}


def agent_card(agent_id: str) -> str:
    entry = MENU.get(agent_id)
    if entry is None:
        return "الوكيل غير معروف."
    return (
        f"{entry.emoji} {entry.title}\n"
        f"• مسؤول عن: {entry.owns}\n"
        f"• مثال جاهز: {entry.example}\n\n"
        "ابعت طلبك دلوقتي وهو هيتوجه له مباشرة."
    )
