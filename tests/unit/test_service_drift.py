"""كشف انحراف الخدمات عن systemd — بلا أي تحكم أو لمس للعمليات.

ADR-034: وكيل قتل عملية systemd مباشرة بـ`kill` ثم شغّل بديلًا يدويًا، فبقيت
الوحدة `inactive/enabled` بينما المنفذ يعمل. هذه الاختبارات تثبت أن الكشف يلتقط
هذه الحالات من قراءة systemd + ss + cgroup، دون تشغيل أو إيقاف أي شيء.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app import service_drift as sd  # noqa: E402

FIN0 = "bixoheroai-fino.service"


def _unit(inactive: bool, exec_start: str = "/venv/bin/python -m uvicorn app.main:app --port 8001") -> dict[str, str]:
    return {
        "ActiveState": "inactive" if inactive else "active",
        "SubState": "dead" if inactive else "running",
        "UnitFileState": "enabled",
        "MainPID": "0" if inactive else "4242",
        "ExecStart": exec_start,
    }


def test_port_is_read_from_exec_start_then_known_map():
    assert sd.unit_port(FIN0, _unit(True)) == 8001
    assert sd.unit_port("bixo-flowplan.service", {"ExecStart": "/bin/app"}) == 3100
    assert sd.unit_port("unknown.service", {"ExecStart": "/bin/app"}) is None


def test_manual_process_on_inactive_unit_is_detected(monkeypatch):
    monkeypatch.setattr(sd, "unit_state", lambda unit: _unit(inactive=True))
    monkeypatch.setattr(sd, "listeners", lambda: {8001: {"port": 8001, "pid": 1404624, "raw": ""}})
    monkeypatch.setattr(sd, "_process_cmdline", lambda pid: "uvicorn app.main:app --port 8001")
    monkeypatch.setattr(sd, "_unit_pids", lambda unit: set())

    findings = sd.detect_drift([FIN0])
    assert len(findings) == 1
    item = findings[0]
    assert item["kind"] == "unmanaged_process"
    assert item["pid"] == 1404624
    assert item["port"] == 8001
    assert "خارج systemd" in item["risk"]


def test_unit_managed_process_is_not_flagged(monkeypatch):
    monkeypatch.setattr(sd, "unit_state", lambda unit: _unit(inactive=False))
    monkeypatch.setattr(sd, "listeners", lambda: {8001: {"port": 8001, "pid": 4242, "raw": ""}})
    monkeypatch.setattr(sd, "_process_cmdline", lambda pid: "uvicorn")
    monkeypatch.setattr(sd, "_unit_pids", lambda unit: {4242, 4243})

    assert sd.detect_drift([FIN0]) == []


def test_foreign_pid_on_service_port_is_flagged(monkeypatch):
    monkeypatch.setattr(sd, "unit_state", lambda unit: _unit(inactive=False))
    monkeypatch.setattr(sd, "listeners", lambda: {8001: {"port": 8001, "pid": 999, "raw": ""}})
    monkeypatch.setattr(sd, "_process_cmdline", lambda pid: "python other.py")
    monkeypatch.setattr(sd, "_unit_pids", lambda unit: {4242})

    findings = sd.detect_drift([FIN0])
    assert [f["kind"] for f in findings] == ["port_owned_by_foreign_process"]


def test_active_unit_without_its_port_is_flagged(monkeypatch):
    monkeypatch.setattr(sd, "unit_state", lambda unit: _unit(inactive=False))
    monkeypatch.setattr(sd, "listeners", lambda: {9999: {"port": 9999, "pid": 5, "raw": ""}})
    monkeypatch.setattr(sd, "_process_cmdline", lambda pid: "uvicorn")
    monkeypatch.setattr(sd, "_unit_pids", lambda unit: {4242})

    findings = sd.detect_drift([FIN0])
    assert [f["kind"] for f in findings] == ["active_without_port"]


def test_enabled_but_down_service_is_flagged(monkeypatch):
    monkeypatch.setattr(sd, "unit_state", lambda unit: _unit(inactive=True))
    monkeypatch.setattr(sd, "listeners", lambda: {9999: {"port": 9999, "pid": 5, "raw": ""}})
    monkeypatch.setattr(sd, "_process_cmdline", lambda pid: "")
    monkeypatch.setattr(sd, "_unit_pids", lambda unit: set())

    findings = sd.detect_drift([FIN0])
    assert [f["kind"] for f in findings] == ["declared_enabled_but_down"]


def test_summary_is_json_and_never_mutates(monkeypatch):
    monkeypatch.setattr(sd, "unit_state", lambda unit: _unit(inactive=True))
    monkeypatch.setattr(sd, "listeners", lambda: {8001: {"port": 8001, "pid": 77, "raw": ""}})
    monkeypatch.setattr(sd, "_process_cmdline", lambda pid: "uvicorn")
    monkeypatch.setattr(sd, "_unit_pids", lambda unit: set())

    import json

    payload = json.loads(sd.drift_summary([FIN0]))
    assert payload["status"] == "drift"
    assert payload["count"] == 1


def test_service_health_summary_exposes_drift(monkeypatch):
    from app import service_monitor as sm

    def fake_systemctl(*args, timeout=8):
        if args and args[0] == "list-units":
            return 0, f"{FIN0} loaded active running BIXO\n"
        return 0, "\n".join([
            "ActiveState=inactive", "SubState=dead", "UnitFileState=enabled",
            "Result=success", "NRestarts=0", "ExecMainStartTimestamp=x",
        ])

    monkeypatch.setattr(sm, "_systemctl", fake_systemctl)
    monkeypatch.setattr(sm, "list_bixo_units", lambda: [FIN0])
    monkeypatch.setattr(
        sd, "detect_drift",
        lambda units=None: [{
            "unit": FIN0, "kind": "unmanaged_process", "port": 8001, "pid": 77,
            "cmd": "uvicorn", "unit_active": "inactive", "unit_sub": "dead",
            "unit_enabled": "enabled", "risk": "خارج systemd",
        }],
    )

    import json

    data = json.loads(sm.service_health_summary())
    assert data["drift_count"] == 1
    assert data["unhealthy"] == 1
    assert data["services"][0]["drift"] == "unmanaged_process"
    assert data["drift"][0]["unit"] == FIN0


def test_drift_tool_is_read_only_single_tool():
    class A:
        def __init__(self):
            self.tools = {}

        def tool_plain(self, *, name, description, timeout=30, retries=0):
            def deco(fn):
                self.tools[name] = fn
                return fn

            return deco

    agent = A()
    assert sd.register_service_drift_tools(agent) == ("audit_service_drift",)
    assert set(agent.tools) == {"audit_service_drift"}
    assert agent.tools["audit_service_drift"].__name__ == "drift_summary"


def test_unknown_pid_is_not_accused_as_foreign(monkeypatch):
    """ss قد لا يُظهر PID (صلاحيات)؛ لا نتهم عملية مجهولة."""
    monkeypatch.setattr(sd, "unit_state", lambda unit: _unit(inactive=False))
    monkeypatch.setattr(sd, "listeners", lambda: {8001: {"port": 8001, "pid": 0, "raw": ""}})
    monkeypatch.setattr(sd, "_process_cmdline", lambda pid: "")
    monkeypatch.setattr(sd, "_unit_pids", lambda unit: {4242})

    assert sd.detect_drift([FIN0]) == []


def test_empty_listener_view_blocks_port_alarms(monkeypatch):
    """بداية التشغيل: ss لم يُظهر شيئًا ⇒ لا «نشط بلا منفذ» ولا «مفعّل ومتوقف»."""
    monkeypatch.setattr(sd, "unit_state", lambda unit: _unit(inactive=False))
    monkeypatch.setattr(sd, "listeners", lambda: {})
    monkeypatch.setattr(sd, "_process_cmdline", lambda pid: "uvicorn")
    monkeypatch.setattr(sd, "_unit_pids", lambda unit: {4242})

    assert sd.detect_drift([FIN0]) == []
