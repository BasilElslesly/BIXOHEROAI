"""مراقبة خدمات BIXO على المضيف: قراءة حالة systemd فقط، بلا تشغيل أو إيقاف.

سبب الوجود: مهمة NIRO «مراجعة شاملة للنظام» و«تحليل صحة الخدمات» كانت بلا أداة
فعلية تقرأ حالة الخدمات. هذه الأداة تقرأ فقط (`systemctl --user show`)، ولا
تعرض أي متغيرات بيئة أو أسرار، ولا تستدعي start/stop/restart.
"""
from __future__ import annotations

import json
import re
import subprocess

SERVICE_PREFIX = "bixo"
#: الوحدات التي تُراقب: كل وحدات BIXO على المستخدم الحالي.
_UNIT_RE = re.compile(r"^[A-Za-z0-9@._-]{3,80}\.service$")


def _systemctl(*args: str, timeout: int = 8) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            ["systemctl", "--user", *args],
            capture_output=True, text=True, timeout=timeout, check=False,
        )
        return proc.returncode, proc.stdout
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def list_bixo_units() -> list[str]:
    """أسماء وحدات BIXO على المستخدم (قراءة قائمة فقط)."""
    code, out = _systemctl("list-units", "--type=service", "--all", "--no-legend", f"{SERVICE_PREFIX}*")
    if code != 0:
        return []
    units: list[str] = []
    for line in out.splitlines():
        parts = line.split()
        if parts and _UNIT_RE.match(parts[0]):
            units.append(parts[0])
    return sorted(units)


def _show(unit: str) -> dict[str, str]:
    code, out = _systemctl(
        "show", unit,
        "--property=Id,ActiveState,SubState,UnitFileState,Result,NRestarts,ExecMainStartTimestamp",
    )
    if code != 0:
        return {}
    props: dict[str, str] = {}
    for line in out.splitlines():
        key, _, value = line.partition("=")
        if key in {
            "Id", "ActiveState", "SubState", "UnitFileState", "Result",
            "NRestarts", "ExecMainStartTimestamp",
        }:
            props[key] = value
    return props


def service_health_summary() -> str:
    """ملخص قراءة: لكل خدمة حالتها ونتيجتها وعدد إعادات التشغيل."""
    units = list_bixo_units()
    if not units:
        return json.dumps({"status": "unavailable", "reason": "no bixo units readable"}, ensure_ascii=False)
    rows = []
    unhealthy = 0
    for unit in units:
        props = _show(unit)
        if not props:
            rows.append({"unit": unit, "active": "unknown"})
            unhealthy += 1
            continue
        active = props.get("ActiveState", "unknown")
        result = props.get("Result", "")
        row = {
            "unit": unit,
            "active": active,
            "sub": props.get("SubState", ""),
            "enabled": props.get("UnitFileState", ""),
            "result": result,
            "restarts": int(props.get("NRestarts") or 0),
            "since": props.get("ExecMainStartTimestamp", ""),
        }
        if active not in {"active", "inactive"} or result not in {"", "success"}:
            unhealthy += 1
        rows.append(row)
    # انحراف التشغيل: خدمة تُخدم بعملية يدوية خارج systemd تُعالَج كحالة غير سليمة،
    # لأن systemd وحدها تُبلغ «سليم» بينما الخدمة بلا Restart ولا journal (ADR-034).
    try:
        from app.service_drift import detect_drift

        drift = detect_drift([row["unit"] for row in rows if row.get("unit")])
    except Exception:  # noqa: BLE001 - المراقبة لا تُسقط القراءة الأساسية
        drift = []
    drift_units = {item["unit"] for item in drift}
    for row in rows:
        if row.get("unit") in drift_units:
            row["drift"] = next(item["kind"] for item in drift if item["unit"] == row.get("unit"))
    unhealthy += sum(1 for item in drift if item.get("kind") == "unmanaged_process")

    return json.dumps(
        {
            "status": "ok",
            "total": len(rows),
            "unhealthy": unhealthy,
            "active": sum(1 for row in rows if row.get("active") == "active"),
            "drift_count": len(drift),
            "drift": drift,
            "services": rows,
            "note": (
                "قراءة فقط من systemctl --user + ss؛ لا تشغيل ولا إيقاف ولا بيانات بيئة. "
                "drift تعني أن الخدمة تُدار خارج systemd خلافًا لوحدتها."
            ),
        },
        ensure_ascii=False,
        indent=1,
    )


def register_service_monitor_tools(agent) -> tuple[str, ...]:
    """يسجّل أداة مراقبة الخدمات (قراءة) على وكيل التحليل."""
    agent.tool_plain(
        name="list_bixo_services",
        description=(
            "اعرض حالة خدمات BIXO على المضيف (systemctl --user): نشطة/متوقفة، "
            "نتيجة آخر تشغيل، وعدد إعادات التشغيل. قراءة فقط بلا تشغيل أو إيقاف."
        ),
        timeout=30,
        retries=0,
    )(service_health_summary)
    from app.service_drift import register_service_drift_tools

    return ("list_bixo_services", *register_service_drift_tools(agent))
