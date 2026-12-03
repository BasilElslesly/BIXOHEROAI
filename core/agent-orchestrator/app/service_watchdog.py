"""مراقب انحراف الخدمات: ينبّه المالك مرة واحدة عند ظهور عملية خارج systemd.

السبب (ADR-034): وكيل قتل عملية systemd وبدأ بديلًا يدويًا، فبقي المنفذ يعمل
والوحدة `inactive/enabled` بلا أن يعرف أحد. المراقبة الدورية تغلق هذه الفجوة:
الكشف قراءة فقط، والتنبيه dedup حتى لا يتحول إلى إزعاج.

لا تشغّل هذه الوحدة أو توقف أو تقتل أي شيء؛ تقرأ وتُبلّغ فقط.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any, Awaitable, Callable

from app.service_drift import detect_drift

logger = logging.getLogger("bixo.service_watchdog")

STATE_DIR = Path(os.getenv("BIXO_SERVICE_DRIFT_DIR", "/home/basil/BIXOHEROAI/var/service_drift"))
DEFAULT_INTERVAL_SECONDS = 900.0


def _state_file() -> Path:
    return STATE_DIR / "last.json"


def fingerprint(findings: list[dict[str, Any]]) -> str:
    """بصمة مستقرة لمجموعة الانحرافات (بدون PID/الوقت) لمنع تكرار التنبيه."""
    parts = sorted(
        f"{item.get('unit')}|{item.get('kind')}|{item.get('port')}" for item in findings
    )
    return "||".join(parts)


def _previous() -> str:
    try:
        return json.loads(_state_file().read_text(encoding="utf-8")).get("fingerprint", "")
    except (OSError, ValueError):
        return ""


def _save(current: str, findings: list[dict[str, Any]]) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        _state_file().write_text(
            json.dumps({"fingerprint": current, "count": len(findings), "findings": findings},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        logger.warning("drift state write failed: %s", type(exc).__name__)


def render_alert(findings: list[dict[str, Any]]) -> str:
    lines = ["⚠️ انحراف تشغيل خدمات BIXO (قراءة فقط):"]
    for item in findings[:6]:
        lines.append(
            f"• `{item.get('unit')}` — {item.get('kind')} "
            f"(port={item.get('port')}, pid={item.get('pid')})"
        )
    if len(findings) > 6:
        lines.append(f"• … و{len(findings) - 6} أخرى")
    lines.append("الخدمة تعمل خارج systemd أو منفذها محجوز؛ راجع `/v1/system/system-service-drift`.")
    return "\n".join(lines)


async def run_drift_watch(
    *,
    detector: Callable[[], list[dict[str, Any]]] | None = None,
    notify: Callable[[str], Awaitable[bool]] | None = None,
) -> dict[str, Any]:
    """فحص واحد: يكتشف، يقارن بالبصمة السابقة، ويُنبّه عند التغير فقط."""
    findings = (detector or detect_drift)()
    current = fingerprint(findings)
    previous = _previous()
    changed = current != previous
    notified = False
    if changed:
        _save(current, findings)
        if findings and notify is not None:
            try:
                notified = bool(await notify(render_alert(findings)))
            except Exception:  # noqa: BLE001 - التنبيه لا يُسقط المراقبة
                logger.exception("drift notification failed")
                notified = False
    logger.info(
        "drift watch: findings=%d changed=%s notified=%s", len(findings), changed, notified
    )
    return {
        "status": "drift" if findings else "clean",
        "count": len(findings),
        "changed": changed,
        "notified": notified,
        "findings": findings,
    }


async def drift_watch_loop(interval: float | None = None) -> None:
    """حلقة مراقبة دائمة (تُلغى عند إيقاف الخدمة)."""
    seconds = interval or float(os.getenv("BIXO_SERVICE_DRIFT_INTERVAL", DEFAULT_INTERVAL_SECONDS))
    # مهلة بداية: الخدمة نفسها لم تربط منفذها بعد، فلا نُطلق إنذارًا كاذبًا.
    await asyncio.sleep(float(os.getenv("BIXO_SERVICE_DRIFT_STARTUP_DELAY", "45")))
    while True:
        try:
            await run_drift_watch()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - المراقبة لا تُسقط الخدمة
            logger.exception("drift watch iteration failed")
        await asyncio.sleep(max(60.0, seconds))


def watchdog_enabled() -> bool:
    return os.getenv("BIXO_SERVICE_DRIFT_WATCH", "1").strip().lower() not in {"0", "false", "off", "no"}
