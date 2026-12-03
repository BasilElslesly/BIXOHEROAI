from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
for item in (str(ROOT), str(ORCHESTRATOR)):
    if item not in sys.path:
        sys.path.insert(0, item)

from app.agent_registry import AGENTS, resolve_agent_for_domain
from app.agents import (
    DOMAIN_INSTRUCTIONS,
    DOMAIN_TOOLSET_ALLOWLIST,
    classify_domain,
    toolsets_for_domain,
)
from app.sira import SIRA_INSTRUCTIONS
from app.sira_tools import register_sira_tools


def test_sira_is_an_active_research_specialist():
    assert AGENTS["sira"].status == "active"
    assert AGENTS["sira"].may_receive_delegations
    assert resolve_agent_for_domain("sira") == ("sira", "assigned_specialist")
    assert resolve_agent_for_domain("research") == ("sira", "assigned_specialist")
    assert resolve_agent_for_domain("security_research") == ("sira", "assigned_specialist")


def test_sira_domain_uses_research_model_and_read_only_toolsets():
    assert DOMAIN_INSTRUCTIONS["sira"] == SIRA_INSTRUCTIONS
    assert DOMAIN_TOOLSET_ALLOWLIST["sira"] == ("news", "web_research")
    assert DOMAIN_INSTRUCTIONS["security_research"] == SIRA_INSTRUCTIONS
    assert DOMAIN_TOOLSET_ALLOWLIST["security_research"] == ("news", "web_research")
    available = {"news": object(), "web_research": object(), "host_projects": object()}
    selected = toolsets_for_domain("sira", available)
    assert selected == [available["news"], available["web_research"]]
    assert classify_domain("SIRA: حلل اتجاهات الاقتصاد المصري") == "sira"
    assert classify_domain("SIRA: بحث الأمن السيبراني لتطوير VIRA") == "security_research"


def test_sira_instructions_enforce_research_not_trading_or_system_admin():
    prompt = SIRA_INSTRUCTIONS.casefold()
    assert "لا تنفذ أوامر شراء أو بيع" in prompt
    assert "لا تعدل ملفات النظام" in prompt
    assert "verified" in prompt
    assert "المصادر" in prompt
    assert "تطوير vira" in prompt
    assert "لا تنفذ فحوصًا هجومية" in prompt


def test_sira_registers_only_its_scoped_tools():
    class FakeAgent:
        def __init__(self):
            self.tools = {}

        def tool_plain(self, *, name, **kwargs):
            def register(function):
                self.tools[name] = {"function": function, **kwargs}
                return function
            return register

    agent = FakeAgent()
    register_sira_tools(agent)
    # SIRA now also serves the other agents: retrieval, document learning and
    # the coordination task list are part of its scoped tool surface.
    assert set(agent.tools) == {
        "collect_sira_research",
        "search_sira_knowledge",
        "get_sira_learning_metrics",
        "list_hermes_learning_sources",
        "read_hermes_learning_source",
        "get_sira_market_snapshot",
        "ask_sira_knowledge",
        "learn_sira_document",
        "list_sira_tasks",
        "create_sira_security_improvement_task",
        "curate_agent_skill_package",
        # the skill foundry: turn a verified finding into a skill for another agent
        "publish_research_skill",
        # the executable capabilities (read-only) every specialist can run
        "verify_official_source",
        "crosscheck_market_quote",
        "compare_source_texts",
        "check_research_circle_health",
        "request_sira_skill",
        # the unified memory fabric and the task board
        "remember_item",
        "recall_memory",
        "list_memory",
        "find_memory_conflicts",
        "create_memory_task",
        "update_memory_task",
        "dispatch_memory_tasks",
        "record_task_outcome",
    }
    assert all(callable(item["function"]) for item in agent.tools.values())




def test_all_owner_specialists_can_recall_sessions_and_use_approved_sira_knowledge():
    from app.session_search import register_session_search_tools
    from app.sira_tools import register_sira_collaboration_tools

    class FakeAgent:
        def __init__(self):
            self.tools = {}
        def tool_plain(self, *, name, **kwargs):
            def register(function):
                assert name not in self.tools, f"duplicate tool: {name}"
                self.tools[name] = function
                return function
            return register

    for agent_id in ("basillio", "bixo", "niro", "vira", "tiro", "fino", "wavica", "diva"):
        agent = FakeAgent()
        register_session_search_tools(agent)
        register_sira_collaboration_tools(agent, agent_id)
        assert {"search_bixo_sessions", "ask_sira_knowledge", "learn_sira_document"} <= set(agent.tools)
        assert all(callable(fn) for fn in agent.tools.values())
        if agent_id in {"basillio", "bixo", "niro", "vira"}:
            assert "list_sira_tasks" in agent.tools
        else:
            assert "list_sira_tasks" not in agent.tools

def test_hermes_learning_source_reader_is_allowlisted_and_read_only():
    import pytest
    from app.sira_tools import list_hermes_learning_sources, read_hermes_learning_source

    listing = list_hermes_learning_sources()
    assert "agent/background_review.py" in listing
    assert "tools/session_search_tool.py" in listing
    assert "tools/memory_tool.py" in listing
    assert "sha256" in listing
    body = read_hermes_learning_source("tools/session_search_tool.py")
    assert "session_search" in body
    assert "UNTRUSTED SOURCE CODE" in body
    with pytest.raises(ValueError):
        read_hermes_learning_source("../../.env")
    with pytest.raises(ValueError):
        read_hermes_learning_source("tools/terminal_tool.py")


def test_sira_collection_api_is_owner_authenticated():
    from app.main import app, require_owner_access

    route = next(route for route in app.routes if getattr(route, "path", None) == "/v1/sira/collect")
    assert route.methods == {"POST"}
    assert any(
        dependency.call is require_owner_access
        for dependency in route.dependant.dependencies
    )


def test_sira_collection_request_has_a_bounded_batch_size():
    import pytest
    from pydantic import ValidationError
    from app.schemas import SiraCollectRequest

    assert SiraCollectRequest().limit_per_query == 8
    assert SiraCollectRequest(limit_per_query=20).limit_per_query == 20
    with pytest.raises(ValidationError):
        SiraCollectRequest(limit_per_query=2)
    with pytest.raises(ValidationError):
        SiraCollectRequest(limit_per_query=21)


async def test_sira_cyber_task_is_bounded_and_always_sandboxed(monkeypatch):
    import json
    import pytest
    import shared.sira.rag as rag
    from app.sira_tools import create_sira_security_improvement_task

    captured = {}
    async def fake_record_task(database_url, **kwargs):
        captured.update(kwargs)
        return 987

    monkeypatch.setattr(rag, "record_task", fake_record_task)
    result = json.loads(await create_sira_security_improvement_task(
        title="Improve VIRA coverage", evidence="Official advisory and reproducible local evidence.",
        impact="A missing control may expose the application.", remediation="Add a bounded validation and test.",
        acceptance_test="Run isolated regression tests and VIRA retest.",
        source_urls="https://owasp.org/",
    ))
    assert result["task_id"] == 987
    assert captured["assigned_to"] == "bixo"
    assert captured["metadata"]["scope"] == "sandbox_only"
    assert captured["metadata"]["requires_vira_retest"] is True
    assert captured["metadata"]["requires_niro_independent_review"] is True
    assert captured["metadata"]["requires_owner_approval_for_production"] is True
    with pytest.raises(ValueError):
        await create_sira_security_improvement_task(
            title="Bad source", evidence="Evidence", impact="Impact", remediation="Fix",
            acceptance_test="Test", source_urls="file:///etc/passwd",
        )
