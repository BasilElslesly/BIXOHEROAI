"""التحكم في العمليات الخلفية: صلاحية محصورة بـBIXO بحدود مكتوبة.

فصل الصلاحيات (قرار المالك 2026-11-22):
- المراقبة (`process_monitor`) قراءة للجميع المسموح لهم، والتحكم هنا فقط.
- المنح يُقيَّد باسم الوكيل في وقت التسجيل **ويتحقق مرة ثانية في وقت النداء**،
  فأي تسريب دالة تحكم إلى وكيل آخر يرفض التنفيذ بدل أن ينجح صامتًا.
- حدود التحكم: لا إيقاف بالـpid، ولا عملية بدأها وكيل آخر، ولا عملية خارج
  سجل العمليات. كل محاولة مرفوضة تُسجَّل في سجل تدقيق العمليات.
- العمليات الحساسة (tag حساس/إنتاج/نشر، أو تشغيل يتجاوز 6 ساعات) لا تُنهى
  إلا بموافقة المالك؛ و`force=True` (SIGKILL) يحتاج تأكيدًا صريحًا منفصلًا.
"""
from __future__ import annotations

import logging

from app.process_monitor import redact_process_secrets
from app.process_registry import (
    ProcessRegistryError,
    read_output,
    refresh,
    start_background,
    terminate_scoped,
    wait_process,
    _load,
)

logger = logging.getLogger("bixo.processes.control")

CONTROL_AGENTS: frozenset[str] = frozenset({"bixo"})
CONTROL_TOOL_NAMES = (
    "start_background_process",
    "wait_for_process",
    "terminate_background_process",
)

#: الوسوم التي تجعل الإنهاء يحتاج موافقة المالك.
SENSITIVE_TAGS = frozenset({"sensitive", "production", "deploy", "migration"})

#: تشغيل يتجاوز هذه المدة يُعدّ حساسًا عند الإنهاء.
MAX_UNATTENDED_SECONDS = 6 * 60 * 60

DEFAULT_TIMEOUT = 30
MAX_TIMEOUT_HINT = 620


class ProcessControlDenied(PermissionError):
    """محاولة استخدام صلاحية تحكم من وكيل غير مخوَّل."""


def _normalize(agent_id: str) -> str:
    return str(agent_id or "").strip().lower()


def require_control(agent_id: str) -> str:
    """يتحقق أن الوكيل يملك صلاحية التحكم، وإلا يرفع استثناءً صريحًا."""
    who = _normalize(agent_id)
    if who not in CONTROL_AGENTS:
        raise ProcessControlDenied(
            f"صلاحية التحكم في العمليات محصورة بـ{', '.join(sorted(CONTROL_AGENTS))}؛ الطالب: {who or '<empty>'}."
        )
    return who


def _elapsed_seconds(record) -> float:
    from datetime import datetime

    started = str(getattr(record, "started_at", "") or "")
    if not started:
        return 0.0
    try:
        return max(0.0, (datetime.now().astimezone() - datetime.fromisoformat(started)).total_seconds())
    except ValueError:
        return 0.0


def _termination_needs_approval(record) -> tuple[bool, str]:
    tags = {str(tag).strip().lower() for tag in (getattr(record, "tags", None) or [])}
    hit = sorted(tags & SENSITIVE_TAGS)
    if hit:
        return True, f"الوسم الحساس: {', '.join(hit)}"
    if _elapsed_seconds(record) > MAX_UNATTENDED_SECONDS:
        return True, "العملية تعمل منذ أكثر من 6 ساعات"
    return False, ""


def build_control_tools(agent_id: str) -> dict[str, object]:
    """يبني أدوات التحكم لوكيل مخوَّل فقط؛ يفشل التسجيل فورًا لغيره."""
    who = require_control(agent_id)

    def start_background_process(project: str, command: str, name: str = "", note: str = "") -> str:
        """يشغّل أمرًا مسموحًا في الخلفية داخل مشروع ويعيد معرّفه."""
        require_control(who)
        try:
            record = start_background(project, command, name=name, note=note, owner=who)
        except ProcessRegistryError as exc:
            return f"تعذر تنفيذ الطلب: {exc}"
        except Exception as exc:  # noqa: BLE001 - لا نُسقط الدورة بسبب خطأ تشغيل
            logger.warning("background start failed: %s", type(exc).__name__)
            return "تعذر تنفيذ الطلب: خطأ غير متوقع أثناء بدء العملية."
        return (
            f"بدأت العملية «{record.name}» في الخلفية بمعرّف {record.id} (pid {record.pid}).\n"
            f"الأمر: {' '.join(record.argv)}\n"
            "تابعها بـ read_process_output أو wait_for_process."
        )

    def wait_for_process(process_id: str, timeout: int = 60) -> str:
        """ينتظر انتهاء عملية بدأها BIXO ثم يعرض حالتها ومخرجاتها."""
        require_control(who)
        try:
            record = wait_process(process_id, timeout=timeout)
        except ProcessRegistryError as exc:
            return f"تعذر تنفيذ الطلب: {exc}"
        except Exception as exc:  # noqa: BLE001
            logger.warning("wait failed: %s", type(exc).__name__)
            return "تعذر تنفيذ الطلب: تعذر انتظار العملية."
        still_running = record.status == "running" and record.alive
        head = (
            f"العملية {record.name} ({record.id}) ما زالت تعمل بعد انتهاء مدة الانتظار."
            if still_running
            else f"العملية {record.name} ({record.id}) انتهت"
            + (f" برمز خروج {record.exit_code}." if record.exit_code is not None else ".")
        )
        return head + "\n\nآخر المخرجات:\n" + redact_process_secrets(read_output(record.id, lines=40))

    def terminate_background_process(process_id: str, force: bool = False, approve_sensitive: bool = False) -> str:
        """يوقف عملية بدأها BIXO؛ السجل يبقى للتدقيق ولا يُحذف."""
        require_control(who)
        try:
            record = refresh(_load(process_id))
        except ProcessRegistryError as exc:
            return f"تعذر تنفيذ الطلب: {exc}"
        needs_approval, reason = _termination_needs_approval(record)
        if (needs_approval or force) and not approve_sensitive:
            label = reason or ("SIGKILL يحتاج تأكيدًا صريحًا" if force else "إجراء حساس")
            return (
                f"owner_approval_required: {label}. لم يتغيّر شيء. "
                "أعد النداء بـapprove_sensitive=True بعد موافقة المالك."
            )
        try:
            stopped = terminate_scoped(process_id, requester=who, force=force)
        except ProcessRegistryError as exc:
            return f"تعذر تنفيذ الطلب: {exc}"
        except Exception as exc:  # noqa: BLE001
            logger.warning("terminate failed: %s", type(exc).__name__)
            return "تعذر تنفيذ الطلب: تعذر إيقاف العملية."
        return f"أُوقفت العملية {stopped.name} ({stopped.id}). السجل باقٍ للتدقيق."

    return {
        "start_background_process": start_background_process,
        "wait_for_process": wait_for_process,
        "terminate_background_process": terminate_background_process,
    }


def register_process_control_tools(agent, agent_id: str) -> tuple[str, ...]:
    """يسجّل أدوات التحكم على وكيل مخوَّل (BIXO)؛ يرفض غيره قبل التسجيل."""
    tools = build_control_tools(agent_id)
    agent.tool_plain(
        name="start_background_process",
        description=(
            "شغّل أمرًا مسموحًا داخل مشروع في الخلفية وأعد معرّفه. للمهام الطويلة "
            "(تثبيت حزم، اختبارات كبيرة). لـBIXO فقط."
        ),
        timeout=DEFAULT_TIMEOUT,
        retries=0,
    )(tools["start_background_process"])
    agent.tool_plain(
        name="wait_for_process",
        description="انتظر انتهاء عملية خلفية بدأها BIXO حتى مهلة محددة ثم اعرض حالتها ومخرجاتها.",
        timeout=MAX_TIMEOUT_HINT,
        retries=0,
    )(tools["wait_for_process"])
    agent.tool_plain(
        name="terminate_background_process",
        description=(
            "أوقف عملية خلفية بدأها BIXO؛ العمليات الحساسة أو SIGKILL تحتاج approve_sensitive=True "
            "بعد موافقة المالك. السجل يبقى للتدقيق."
        ),
        timeout=DEFAULT_TIMEOUT,
        retries=0,
    )(tools["terminate_background_process"])
    return CONTROL_TOOL_NAMES
