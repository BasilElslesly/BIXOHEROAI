"""NIRO يجب أن يملك أدوات الحوكمة على مسار التشغيل نفسه، بلا تحكم تنفيذي."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app.niro import NIRO_INSTRUCTIONS, register_niro_governance_tools  # noqa: E402


class FakeAgent:
    def __init__(self):
        self.tools = {}

    def tool_plain(self, *, name, description, timeout=30, retries=0):
        def deco(fn):
            self.tools[name] = fn
            return fn

        return deco


def test_governance_tools_registered_on_the_niro_surface():
    agent = FakeAgent()
    names = set(register_niro_governance_tools(agent))
    assert {
        "list_bixo_services",
        "list_background_processes",
        "read_process_output",
        "list_change_requests",
        "submit_change_request",
        "verify_change_result",
        "request_sira_research",
    } <= names
    assert names == set(agent.tools)
    assert not names & {"start_background_process", "terminate_background_process", "wait_for_process"}


def test_growth_instructions_hand_engineering_governance_to_vira():
    # أدوات تغيير الكود لم تعد ضمن سطح NIRO بعد إعادة التوزيع (2026-11-30).
    for forbidden in ("submit_change_request", "verify_change_result"):
        assert forbidden not in NIRO_INSTRUCTIONS
    assert "VIRA" in NIRO_INSTRUCTIONS
    assert "You do not edit source" in NIRO_INSTRUCTIONS
