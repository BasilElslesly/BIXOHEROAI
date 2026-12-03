"""توزيع أدوات العمليات: مراقبة مشتركة وتحكم محصور بـBIXO.

طبقتان لا تسجيلان متعارضان لنفس الأداة:
- `process_monitor`: تنفيذ واحد لأدوات القراءة (`list`, `read`) يُسجَّل كما هو
  لكل وكيل مخوَّل بالمراقبة، فلا توجد نسخة ثانية من نفس الأداة.
- `process_control`: تنفيذ واحد لأدوات التحكم (`start`, `wait`, `terminate`)
  يُبنى بمنح باسم الوكيل، ولا يُبنى أصلًا لغير BIXO.

الخريطة (قرار المالك 2026-11-22):
    التحكم (BIXO فقط):  start · wait · terminate
    المراقبة (BIXO + NIRO): list · read
    بقية الوكلاء: لا شيء من أدوات العمليات

ملاحظة صريحة: نطاق `general` كان يحصل على التحكم ضمنيًا قبل هذا الفصل؛ الآن
لم يعد يحصل عليه لأن التحكم صار محصورًا بـBIXO، و`general` يوجَّه إلى BASILLIO.
"""
from __future__ import annotations

from app.process_control import (
    CONTROL_AGENTS,
    CONTROL_TOOL_NAMES,
    ProcessControlDenied,
    build_control_tools,
    register_process_control_tools,
    require_control,
)
from app.process_monitor import (
    MONITOR_TOOL_NAMES,
    list_background_processes,
    read_process_output,
    register_process_monitor_tools,
)

__all__ = [
    "CONTROL_AGENTS",
    "CONTROL_DOMAINS",
    "CONTROL_TOOL_NAMES",
    "MONITOR_DOMAINS",
    "MONITOR_TOOL_NAMES",
    "ProcessControlDenied",
    "build_control_tools",
    "list_background_processes",
    "read_process_output",
    "register_process_control_tools",
    "register_process_monitor_tools",
    "register_process_tools",
    "register_process_tools_for_domain",
    "require_control",
    "start_background_process",
    "terminate_background_process",
    "tools_for_domain",
    "wait_for_process",
]

#: نطاقات تحصل على المراقبة (قراءة) فقط.
MONITOR_DOMAINS: frozenset[str] = frozenset({
    "coding",
    "software_maintenance",
    "general",
    "automation",
    "niro",
})

#: نطاقات تحصل على التحكم — كلها مملوكة لـBIXO.
CONTROL_DOMAINS: frozenset[str] = frozenset({"coding", "software_maintenance"})


def tools_for_domain(domain: str) -> tuple[bool, bool]:
    """يرجع (مراقبة؟, تحكم؟) لنطاق واحد. النطاق المجهول: لا شيء."""
    key = str(domain or "").strip().lower()
    if key in CONTROL_DOMAINS:
        return True, True
    if key in MONITOR_DOMAINS:
        return True, False
    return False, False


def register_process_tools_for_domain(agent, domain: str, agent_id: str = "bixo") -> tuple[str, ...]:
    """يسجّل ما يستحقه النطاق فقط: قراءة للجميع المسموح، وتحكم لـBIXO وحده."""
    monitor, control = tools_for_domain(domain)
    registered: list[str] = []
    if monitor:
        registered.extend(register_process_monitor_tools(agent))
    if control:
        registered.extend(register_process_control_tools(agent, agent_id=agent_id))
    return tuple(registered)


#: توافق قديم: دوال تحكم على مستوى الوحدة، بمنح BIXO فقط.
_BIXO_CONTROL = build_control_tools("bixo")
start_background_process = _BIXO_CONTROL["start_background_process"]
wait_for_process = _BIXO_CONTROL["wait_for_process"]
terminate_background_process = _BIXO_CONTROL["terminate_background_process"]


def register_process_tools(agent, agent_id: str = "bixo") -> None:
    """توافق قديم: BIXO يحصل على المراقبة والتحكم معًا."""
    register_process_monitor_tools(agent)
    register_process_control_tools(agent, agent_id=agent_id)
