"""مراقبة العمليات الخلفية: واجهة قراءة واحدة يشترك فيها BIXO وNIRO.

صلاحية المراقبة لا تعني صلاحية التحكم:
- هذا الملف يقرأ فقط (سرد + مخرجات) ولا يستورد أي دالة تحكم.
- المخرجات تُمرَّر على `redact_secrets` قبل عرضها، فتظهر كلمات المرور
  والتوكنات ومفاتيح API كـ`***` ولا تصل إلى سياق أي نموذج.
- نفس التنفيذ يُسجَّل لكل من BIXO وNIRO: أداة واحدة باسم واحد، لا تسجيلين
  متعارضين لنفس الأداة.
"""
from __future__ import annotations

import logging
import re

from app.content_guard import redact_secrets
from app.process_registry import (
    MAX_CONCURRENT,
    ProcessRegistryError,
    _load,
    read_output,
    refresh,
    summary,
)

logger = logging.getLogger("bixo.processes.monitor")

MONITOR_TOOL_NAMES = ("list_background_processes", "read_process_output")

#: أسرار بصيغة `password: ...` أو `--token=...` لا يغطيها مخفي content_guard.
_LABELLED_SECRET_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|"
    r"private[_-]?key|authorization|credential|credentials)\b"
    r"(\s*[:=]\s*)([\"']?)([^\s\"',;]{3,})\3"
)


def redact_process_secrets(text: str) -> str:
    """يخفي كلمات المرور والتوكنات والأسرار في مخرجات العمليات.

    طبقتان: إخفاء content_guard العام، ثم إخفاء القيم الموسومة بصيغة
    `password: ...` أو `--token=...` التي قد لا تُلتقط في الترس الأول.
    """
    masked = redact_secrets(text or "")
    return _LABELLED_SECRET_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[BIXO_REDACTED]", masked)


def _error(message: str) -> str:
    return f"تعذر تنفيذ الطلب: {message}"


def list_background_processes() -> str:
    """اعرض العمليات الخلفية وحالتها. قراءة فقط: لا تشغيل ولا إيقاف."""
    try:
        data = summary()
    except Exception as exc:  # noqa: BLE001 - المراقبة لا تُسقط الدورة
        logger.warning("process summary failed: %s", type(exc).__name__)
        return _error("تعذر قراءة سجل العمليات.")
    lines = [f"العمليات الخلفية: {data['total']} مسجَّلة، {len(data['running'])} تعمل الآن (الحد {MAX_CONCURRENT})."]
    if data["running"]:
        lines.append("\nتعمل الآن:")
        for item in data["running"]:
            lines.append(f"- {item['name']} ({item['id']}) | مشروع {item['project']} | pid {item['pid']}")
    by_status = data["by_status"]
    lines.append(
        "\nالعدد حسب الحالة: "
        + " | ".join(f"{status}={count}" for status, count in by_status.items() if count)
    )
    return "\n".join(lines)


def read_process_output(process_id: str, lines: int = 60) -> str:
    """اقرأ آخر أسطر من مخرجات عملية خلفية، بعد إخفاء أي أسرار. قراءة فقط."""
    try:
        record = refresh(_load(process_id))
        output = read_output(process_id, lines=lines)
    except ProcessRegistryError as exc:
        return _error(str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.warning("read output failed: %s", type(exc).__name__)
        return _error("تعذر قراءة مخرجات العملية.")
    state = "تعمل" if record.status == "running" and record.alive else "انتهت"
    return f"العملية {record.name} ({record.id}) — {state}.\n\n{redact_process_secrets(output)}"


def register_process_monitor_tools(agent) -> tuple[str, ...]:
    """يسجّل أدوات المراقبة (قراءة) على وكيل: BIXO أو NIRO."""
    agent.tool_plain(
        name="list_background_processes",
        description="اعرض العمليات الخلفية الجارية والمنتهية وحالتها وعددها. قراءة فقط.",
        timeout=30,
        retries=0,
    )(list_background_processes)
    agent.tool_plain(
        name="read_process_output",
        description=(
            "اقرأ آخر أسطر من مخرجات عملية خلفية بمعرّفها (الأسرار تُخفى تلقائيًا). "
            "قراءة فقط: لا تشغّل ولا توقف."
        ),
        timeout=30,
        retries=0,
    )(read_process_output)
    return MONITOR_TOOL_NAMES
