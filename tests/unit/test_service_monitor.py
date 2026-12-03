"""اختبارات مراقبة خدمات المضيف: قراءة فقط، بلا تشغيل أو إيقاف."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app import service_monitor as sm  # noqa: E402


def _fake_systemctl(monkeypatch, units, props):
    calls: list[tuple[str, ...]] = []

    def fake(*args, timeout=8):
        calls.append(args)
        if args and args[0] == "list-units":
            return 0, "\n".join(f"{u} loaded active running desc" for u in units)
        if args and args[0] == "show":
            unit = args[1]
            body = "\n".join(f"{k}={v}" for k, v in props.get(unit, {}).items())
            return 0, body
        return 1, ""

    monkeypatch.setattr(sm, "_systemctl", fake)
    return calls


def _no_drift(monkeypatch):
    from app import service_drift as sd

    monkeypatch.setattr(sd, "detect_drift", lambda units=None: [])


def test_summary_reads_health_without_control_commands(monkeypatch):
    _no_drift(monkeypatch)
    units = ["bixo-test.service", "bixo-dead.service"]
    props = {
        "bixo-test.service": {"Id": "bixo-test.service", "ActiveState": "active", "SubState": "running",
                              "UnitFileState": "enabled", "Result": "success", "NRestarts": "0"},
        "bixo-dead.service": {"Id": "bixo-dead.service", "ActiveState": "failed", "SubState": "failed",
                              "UnitFileState": "enabled", "Result": "exit-code", "NRestarts": "3"},
    }
    calls = _fake_systemctl(monkeypatch, units, props)
    data = json.loads(sm.service_health_summary())
    assert data["status"] == "ok" and data["total"] == 2 and data["active"] == 1
    assert data["unhealthy"] == 1
    verbs = {call[0] for call in calls}
    assert verbs == {"list-units", "show"}
    assert not verbs & {"start", "stop", "restart", "enable", "disable", "kill"}
    assert "المسموح" not in data["note"] and "قراءة فقط" in data["note"]


def test_no_units_is_reported_not_invented(monkeypatch):
    _no_drift(monkeypatch)
    _fake_systemctl(monkeypatch, [], {})
    data = json.loads(sm.service_health_summary())
    assert data["status"] == "unavailable"


def test_registration_exposes_a_single_read_tool():
    class A:
        def __init__(self):
            self.tools = {}

        def tool_plain(self, *, name, description, timeout=30, retries=0):
            def deco(fn):
                self.tools[name] = fn
                return fn

            return deco

    agent = A()
    assert sm.register_service_monitor_tools(agent) == ("list_bixo_services", "audit_service_drift")
    assert set(agent.tools) == {"list_bixo_services", "audit_service_drift"}
