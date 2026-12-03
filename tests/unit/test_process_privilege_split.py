"""اختبارات فصل صلاحيات العمليات: مراقبة مشتركة وتحكم محصور بـBIXO.

المرجع: قرار المالك 2026-11-22 — NIRO قراءة فقط، BIXO مسؤول عن التحكم،
بلا تكرار ملكية، مع إخفاء الأسرار، وبحدود تحكم واختبارات مستقلة.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app import process_control, process_monitor, process_registry  # noqa: E402
from app.process_control import (  # noqa: E402
    ProcessControlDenied,
    build_control_tools,
    register_process_control_tools,
    require_control,
)
from app.process_monitor import (  # noqa: E402
    register_process_monitor_tools,
    redact_process_secrets,
)
from app.process_tools import (  # noqa: E402
    CONTROL_DOMAINS,
    CONTROL_TOOL_NAMES,
    MONITOR_DOMAINS,
    MONITOR_TOOL_NAMES,
    register_process_tools_for_domain,
    tools_for_domain,
)


class FakeAgent:
    def __init__(self) -> None:
        self.tools: dict[str, object] = {}

    def tool_plain(self, *, name, description, timeout=30, retries=0):
        def decorator(fn):
            self.tools[name] = fn
            return fn

        return decorator


def _record(**overrides):
    base = dict(
        id="proc123", name="pytest", project="demo", argv=["python", "-m", "pytest"],
        status="running", pid=4321, started_at="", owner="bixo", tags=[], note="",
        log_path="/tmp/x.log", exit_code=None, finished_at="", backend="local",
    )
    base.update(overrides)
    return process_registry.ProcessRecord(**base)


# 1) NIRO يستعرض العمليات ويقرأ مخرجاتها بنجاح
def test_niro_monitor_registers_and_reads(monkeypatch):
    monkeypatch.setattr(process_monitor, "summary", lambda: {
        "total": 1, "running": [{"name": "p", "id": "proc123", "project": "demo", "pid": 4321}],
        "by_status": {"running": 1},
    })
    monkeypatch.setattr(process_monitor, "refresh", lambda record: record)
    monkeypatch.setattr(process_monitor, "_load", lambda pid: _record(id=pid))
    monkeypatch.setattr(process_monitor, "read_output", lambda pid, lines=60: "tests passed")

    agent = FakeAgent()
    registered = register_process_monitor_tools(agent)
    assert registered == MONITOR_TOOL_NAMES
    assert set(agent.tools) == set(MONITOR_TOOL_NAMES)
    listing = agent.tools["list_background_processes"]()
    assert "العمليات الخلفية" in listing and "proc123" in listing
    assert "tests passed" in agent.tools["read_process_output"]("proc123")


# 2) NIRO يفشل عند محاولة التشغيل أو الإيقاف
def test_niro_cannot_get_control_tools_at_all():
    agent = FakeAgent()
    with pytest.raises(ProcessControlDenied):
        register_process_control_tools(agent, agent_id="niro")
    with pytest.raises(ProcessControlDenied):
        build_control_tools("niro")
    assert agent.tools == {}, "لا تُسجَّل أي أداة تحكم عند الرفض"
    with pytest.raises(ProcessControlDenied):
        require_control("niro")
    assert require_control("bixo") == "bixo"


def test_niro_toolset_has_no_control_names():
    agent = FakeAgent()
    registered = register_process_tools_for_domain(agent, "niro", agent_id="bixo")
    assert set(registered) == set(MONITOR_TOOL_NAMES)
    assert not set(agent.tools) & set(CONTROL_TOOL_NAMES)


# 3) BIXO يشغّل عملية اختبار ويقرأ مخرجاتها وينهيها
def test_bixo_can_start_wait_read_and_terminate(monkeypatch):
    started = _record(id="proc999", owner="bixo")
    monkeypatch.setattr(process_control, "start_background", lambda *a, **k: started)
    monkeypatch.setattr(process_control, "_load", lambda pid: started)
    monkeypatch.setattr(process_control, "refresh", lambda record: record)
    monkeypatch.setattr(process_control, "read_output", lambda pid, lines=40: "1 passed")
    monkeypatch.setattr(process_control, "wait_process", lambda pid, timeout=60: _record(
        id="proc999", status="exited", exit_code=0, owner="bixo"))
    terminated = []
    monkeypatch.setattr(process_control, "terminate_scoped",
                        lambda pid, requester, force=False: terminated.append((pid, requester, force)) or started)

    agent = FakeAgent()
    registered = register_process_control_tools(agent, agent_id="bixo")
    assert set(registered) == set(CONTROL_TOOL_NAMES)

    out = agent.tools["start_background_process"]("demo", "python -m pytest")
    assert "proc999" in out
    waited = agent.tools["wait_for_process"]("proc999", timeout=5)
    assert "1 passed" in waited and "رمز خروج 0" in waited
    assert "أُوقفت العملية" in agent.tools["terminate_background_process"]("proc999")
    assert terminated == [("proc999", "bixo", False)]


# 4) BIXO لا ينهي عملية عشوائية أو عملية وكيل آخر
def test_bixo_cannot_terminate_a_process_it_did_not_start(monkeypatch, tmp_path):
    monkeypatch.setattr(process_registry, "PROCESS_ROOT", tmp_path)
    record = _record(id="foreign1", owner="niro", pid=0, status="running")
    process_registry._save(record)  # noqa: SLF001 - إعداد سجل اختبار
    with pytest.raises(process_registry.ProcessRegistryError):
        process_registry.terminate_scoped("foreign1", requester="bixo")
    with pytest.raises(process_registry.ProcessRegistryError):
        process_registry.terminate_scoped("does-not-exist", requester="bixo")


def test_sensitive_termination_needs_owner_approval(monkeypatch):
    record = _record(id="prod1", owner="bixo", tags=["production"])
    monkeypatch.setattr(process_control, "_load", lambda pid: record)
    monkeypatch.setattr(process_control, "refresh", lambda r: r)
    called = []
    monkeypatch.setattr(process_control, "terminate_scoped",
                        lambda *a, **k: called.append(1) or record)
    tools = build_control_tools("bixo")
    refusal = tools["terminate_background_process"]("prod1")
    assert refusal.startswith("owner_approval_required")
    assert called == []
    forced = tools["terminate_background_process"]("prod1", force=True)
    assert forced.startswith("owner_approval_required")
    assert called == []
    assert tools["terminate_background_process"]("prod1", approve_sensitive=True).startswith("أُوقفت العملية")
    assert called == [1]


# 5) حماية المخرجات: الأسرار لا تظهر
def test_process_output_masks_passwords_and_tokens(monkeypatch):
    raw = "API_TOKEN=abc123secret\npassword: hunter2\n--token=zzz999\nBearer eyJhbGciOiJIUzI1NiJ9.x"
    monkeypatch.setattr(process_monitor, "refresh", lambda r: r)
    monkeypatch.setattr(process_monitor, "_load", lambda pid: _record(id=pid))
    monkeypatch.setattr(process_monitor, "read_output", lambda pid, lines=60: raw)
    shown = process_monitor.read_process_output("proc123")
    for secret in ("abc123secret", "hunter2", "zzz999", "eyJhbGciOiJIUzI1NiJ9"):
        assert secret not in shown, secret
    assert "[BIXO_REDACTED]" in shown


def test_redact_process_secrets_is_idempotent():
    once = redact_process_secrets("password: hunter2")
    assert redact_process_secrets(once) == once


# 6) لا تكرار ملكية: أداة القراءة الواحدة تُسجَّل كما هي لكل وكيل
def test_monitor_tools_are_shared_not_duplicated():
    bixo_agent, niro_agent = FakeAgent(), FakeAgent()
    register_process_monitor_tools(bixo_agent)
    register_process_monitor_tools(niro_agent)
    assert bixo_agent.tools["list_background_processes"] is niro_agent.tools["list_background_processes"]
    assert bixo_agent.tools["read_process_output"] is niro_agent.tools["read_process_output"]


# 7) بقية الوكلاء بلا أدوات عمليات، ولا تغيير في ملكية أدوات أخرى
@pytest.mark.parametrize("domain", ["research", "vira", "trading", "accounting",
                                    "marketing", "content_design", "sira", "xira"])
def test_other_domains_get_no_process_tools(domain):
    agent = FakeAgent()
    assert tools_for_domain(domain) == (False, False)
    assert register_process_tools_for_domain(agent, domain) == ()
    assert agent.tools == {}


def test_domain_map_matches_the_owner_decision():
    assert CONTROL_DOMAINS == {"coding", "software_maintenance"}
    assert MONITOR_DOMAINS == {"coding", "software_maintenance", "general", "automation", "niro"}
    assert tools_for_domain("general") == (True, False), "general لم يعد يحصل على التحكم"


# 8) ESTOP يمنع البدء ولا يمنع المراقبة
def test_estop_blocks_start_but_not_monitoring(monkeypatch, tmp_path):
    monkeypatch.setattr(process_registry, "PROCESS_ROOT", tmp_path)
    monkeypatch.setattr(process_registry, "_estop_enabled", lambda: True)  # noqa: SLF001
    with pytest.raises(process_registry.ProcessRegistryError):
        process_registry.start_background("demo", "python -m pytest")
    monkeypatch.setattr(process_monitor, "summary", lambda: {"total": 0, "running": [], "by_status": {}})
    assert "العمليات الخلفية" in process_monitor.list_background_processes()
