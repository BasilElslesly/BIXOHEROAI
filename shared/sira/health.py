"""فحص صحة خدمات BIXO Hero AI لإدراجه في تقرير SIRA.

الفحص قراءة فقط: HTTP GET على نقاط الصحة و`systemctl --user is-active` للوحدات.
لا يكتب ولا يغيّر أي حالة، ويعيد حالة «تعذر الفحص» بدل الادعاء بأن الخدمة سليمة.
"""

from __future__ import annotations

import json
import subprocess
import urllib.request
from typing import Any

HTTP_CHECKS: tuple[tuple[str, str], ...] = (
    ("منسّق الوكلاء (8034)", "http://127.0.0.1:8034/health"),
)

# (الاسم المعروض، الوحدة الحالية، الاسم القديم، الحالات المقبولة)
# خدمة التقرير ناتج once via a timer, so "inactive" between runs is normal.
SERVICE_UNITS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("بوت BIXO", "bixoheroai-telegram.service", "bixoheroai-telegram.service", ("active",)),
    ("بوت DIVA", "bixoheroai-diva-telegram.service", "basilai-diva-telegram.service", ("active",)),
    ("خدمة تقرير SIRA", "bixoheroai-sira-report.service", "bixo-morning-report.service", ("active", "inactive")),
)


def check_http_service(name: str, url: str, *, timeout: int = 4) -> tuple[str, str]:
    """يفحص نقطة صحة عبر GET فقط."""
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "SIRA-Health/1.0"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        status = payload.get("status") if isinstance(payload, dict) else None
        return name, (f"سليم ({status})" if status else "مستجيب بدون status")
    except Exception as exc:  # noqa: BLE001 - الفحص غير حاجب ولا يجب أن يوقف التقرير
        return name, f"غير متاح ({type(exc).__name__})"


def check_systemd_units(
    units: tuple[tuple[str, str, str, tuple[str, ...]], ...] = SERVICE_UNITS,
) -> list[tuple[str, str]]:
    """حالة كل خدمة مستخدم من systemd، دون تغيير أي شيء."""
    rows: list[tuple[str, str]] = []
    for label, unit, legacy_unit, _acceptable in units:
        state = "unknown"
        for candidate in dict.fromkeys((unit, legacy_unit)):
            try:
                result = subprocess.run(
                    ["systemctl", "--user", "is-active", candidate],
                    capture_output=True,
                    text=True,
                    timeout=8,
                    check=False,
                )
                lines = [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
                current = lines[0] if lines else "unknown"
            except Exception as exc:  # noqa: BLE001
                current = f"تعذر الفحص ({type(exc).__name__})"
            state = current
            if current in {"active", "failed"}:
                break
        rows.append((label, state))
    return rows


def _acceptable_states(label: str) -> tuple[str, ...]:
    for name, _unit, _legacy, acceptable in SERVICE_UNITS:
        if name == label:
            return acceptable
    return ("active",)


def check_all() -> list[tuple[str, str]]:
    """كل فحوص الصحة مجتمعة."""
    rows = [check_http_service(name, url) for name, url in HTTP_CHECKS]
    rows.extend(check_systemd_units())
    return rows


def format_services_lines(rows: list[tuple[str, str]] | None = None) -> list[str]:
    """صياغة قسم حالة الخدمات بالعربية، مع تنبيه صريح عند وجود خلل."""
    rows = rows if rows is not None else check_all()
    if not rows:
        return ["لم يتم فحص خدمات النظام في هذه الجولة."]
    lines = [f"- {name}: {state}" for name, state in rows]
    failed = [
        name
        for name, state in rows
        if "سليم" not in state and state not in _acceptable_states(name)
    ]
    if failed:
        lines.append("- ملاحظة: الخدمات التالية بحاجة مراجعة: " + "، ".join(failed) + ".")
    return lines


def health_summary() -> dict[str, Any]:
    """ملخص مختصر للحالة للاستخدام في الترويسة أو القياس."""
    rows = check_all()
    return {
        "rows": [{"name": name, "state": state} for name, state in rows],
        "healthy": all(state == "active" or "سليم" in state for _, state in rows),
    }
