"""كشف انحراف تشغيل الخدمات: systemd مقابل العمليات اليدوية على نفس المنفذ.

الخلفية (ADR-034): خدمة `bixoheroai-fino.service` بقيت `inactive/enabled` بينما
الواجهة تُخدم بعملية `uvicorn` يدوية خارج systemd، فقراءة systemd وحدها تُبلغ
«كل شيء سليم» بينما الخدمة بلا `Restart=` ولا journal ولا استمرارية بعد الإقلاع.

الوحدة قراءة فقط: تقرأ حالة الوحدات من systemd ومنافذ الاستماع من `ss`، ولا
تشغّل أو توقف أو تقتل أي شيء.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
from typing import Any, Iterable

logger = logging.getLogger("bixo.service_drift")

#: خريطة احتياطية لخدمات معروفة، تُستخدم عندما يتعذّر استخراج المنفذ من الوحدة.
KNOWN_SERVICE_PORTS: dict[str, int] = {
    "bixoheroai-agent-orchestrator.service": 8034,
    "bixoheroai-fino.service": 8001,
    "bixo-flowplan.service": 3100,
}

_LISTEN_RE = re.compile(r"LISTEN.*?:(\d+)\b(.*)")
_PID_RE = re.compile(r'pid=(\d+),fd=\d+')


def _systemctl(*args: str, timeout: int = 8) -> tuple[int, str]:
    try:
        done = subprocess.run(
            ["systemctl", "--user", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as exc:  # pragma: no cover - بيئة بلا systemd
        logger.warning("systemctl %s failed: %s", args, type(exc).__name__)
        return 1, ""
    return done.returncode, done.stdout


def unit_state(unit: str) -> dict[str, str]:
    """حالة الوحدة الأساسية (قراءة)."""
    code, out = _systemctl(
        "show", unit, "-p", "ActiveState", "-p", "SubState", "-p", "UnitFileState",
        "-p", "MainPID", "-p", "ExecStart",
    )
    if code != 0:
        return {}
    state: dict[str, str] = {}
    for line in out.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            state[key.strip()] = value.strip()
    return state


def unit_port(unit: str, state: dict[str, str] | None = None) -> int | None:
    """يستخرج منفذ الاستماع من ExecStart، ثم من الخريطة الاحتياطية."""
    state = state if state is not None else unit_state(unit)
    exec_start = state.get("ExecStart") or ""
    # systemctl show embeds start_time=[...HH:MM:SS...] in ExecStart.
    # Never parse an arbitrary colon: that previously mistook the minute
    # component of FlowPlan's start timestamp for its network port.
    match = re.search(r"--port(?:=|\s+)(\d{2,5})\b", exec_start)
    if match:
        return int(match.group(1))
    match = re.search(r"(?:127\.0\.0\.1|0\.0\.0\.0|localhost):(\d{2,5})\b", exec_start)
    if match:
        return int(match.group(1))
    return KNOWN_SERVICE_PORTS.get(unit)


def listeners() -> dict[int, dict[str, Any]]:
    """منافذ الاستماع على المضيف مع PID المالك (قراءة من ss)."""
    found: dict[int, dict[str, Any]] = {}
    try:
        done = subprocess.run(
            ["ss", "-ltnpH"], capture_output=True, text=True, timeout=8
        )
    except (OSError, subprocess.SubprocessError) as exc:  # pragma: no cover
        logger.warning("ss failed: %s", type(exc).__name__)
        return found
    for line in done.stdout.splitlines():
        match = _LISTEN_RE.search(line)
        if not match:
            continue
        port = int(match.group(1))
        pid_match = _PID_RE.search(line)
        pid = int(pid_match.group(1)) if pid_match else 0
        found.setdefault(port, {"port": port, "pid": pid, "raw": line.strip()})
    return found


def _process_cmdline(pid: int) -> str:
    try:
        raw = open(f"/proc/{pid}/cmdline", "rb").read()
    except OSError:
        return ""
    return " ".join(part.decode("utf-8", "replace") for part in raw.split(b"\0") if part).strip()


def _unit_pids(unit: str) -> set[int]:
    """أعضاء cgroup الوحدة (كل العمليات التي أدارها systemd لها)."""
    code, out = _systemctl("show", unit, "-p", "ControlGroup")
    pids: set[int] = set()
    if code != 0:
        return pids
    cgroup = (out.split("=", 1)[1].strip() if "=" in out else "")
    if not cgroup:
        return pids
    path = f"/sys/fs/cgroup{cgroup}"
    try:
        raw = open(f"{path}/cgroup.procs", encoding="utf-8").read()
    except OSError:
        return pids
    for line in raw.split():
        if line.isdigit():
            pids.add(int(line))
    return pids


def detect_drift(units: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """يُرجع انحرافات التشغيل: خدمة تعمل يدويًا، أو وحدة نشطة بلا منفذ، إلخ."""
    units = list(units) if units is not None else sorted(KNOWN_SERVICE_PORTS)
    open_ports = listeners()
    findings: list[dict[str, Any]] = []
    for unit in units:
        state = unit_state(unit)
        if not state:
            continue
        active = state.get("ActiveState", "")
        sub = state.get("SubState", "")
        port = unit_port(unit, state)
        main_pid = int(state.get("MainPID") or 0)
        listening = open_ports.get(port) if port else None
        owned = _unit_pids(unit) if active != "inactive" else set()

        if listening and not owned:
            pid = int(listening.get("pid") or 0)
            findings.append({
                "unit": unit,
                "kind": "unmanaged_process",
                "port": port,
                "unit_active": active,
                "unit_sub": sub,
                "unit_enabled": state.get("UnitFileState", ""),
                "pid": pid,
                "cmd": _process_cmdline(pid) if pid else "",
                "risk": "عملية خارج systemd: بلا Restart ولا journal ولا استمرارية بعد الإقلاع.",
            })
        elif (
            listening
            and owned
            and main_pid
            and int(listening.get("pid") or 0) not in owned
            and int(listening.get("pid") or 0) != 0
        ):
            findings.append({
                "unit": unit,
                "kind": "port_owned_by_foreign_process",
                "port": port,
                "unit_active": active,
                "unit_sub": sub,
                "unit_enabled": state.get("UnitFileState", ""),
                "pid": int(listening.get("pid") or 0),
                "cmd": _process_cmdline(int(listening.get("pid") or 0)),
                "risk": "منفذ الخدمة محجوز بعملية ليست من cgroup الوحدة.",
            })
        elif active == "active" and port and not listening and open_ports:
            findings.append({
                "unit": unit,
                "kind": "active_without_port",
                "port": port,
                "unit_active": active,
                "unit_sub": sub,
                "unit_enabled": state.get("UnitFileState", ""),
                "pid": main_pid,
                "cmd": _process_cmdline(main_pid) if main_pid else "",
                "risk": "الوحدة نشطة لكنها لا تستمع على منفذها المتوقع.",
            })
        elif active == "inactive" and not listening and port and open_ports:
            findings.append({
                "unit": unit,
                "kind": "declared_enabled_but_down",
                "port": port,
                "unit_active": active,
                "unit_sub": sub,
                "unit_enabled": state.get("UnitFileState", ""),
                "pid": 0,
                "cmd": "",
                "risk": "وحدة مفعّلة للعمل عند الإقلاع لكنها متوقفة الآن بلا بديل.",
            })
    return findings


def drift_summary(units: Iterable[str] | None = None) -> str:
    """ملخص نصي (JSON) لانحرافات التشغيل — للعرض في الأدوات والسجلات."""
    findings = detect_drift(units)
    return json.dumps(
        {
            "status": "drift" if findings else "clean",
            "count": len(findings),
            "findings": findings,
        },
        ensure_ascii=False,
    )


def register_service_drift_tools(agent) -> tuple[str, ...]:
    """أداة قراءة لكشف الخدمات التي تُدار خارج systemd."""
    agent.tool_plain(
        name="audit_service_drift",
        description=(
            "اكشف انحراف التشغيل: خدمة تُخدم بعملية يدوية خارج systemd، أو منفذ محجوز "
            "بعملية غريبة، أو وحدة نشطة بلا منفذ، أو وحدة مفعّلة ومتوقفة. قراءة فقط."
        ),
        timeout=30,
        retries=0,
    )(drift_summary)
    return ("audit_service_drift",)
