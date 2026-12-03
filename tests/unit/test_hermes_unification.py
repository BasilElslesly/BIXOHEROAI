import json
from types import SimpleNamespace

from app import control_plane
from app.basillio_runtime import register_basillio_tools
from app.context_manager import compact_prompt, MAX_MEMORY_CHARS, MAX_USER_CHARS
from app.content_guard import bind_tool_history_budget, reset_tool_history_budget, guard_tool_output_with_budget
from app.mcp_health import inspect_mcp_health
from app.run_ledger import classify_cost


class FakeAgent:
    def __init__(self): self.tools = {}
    def tool_plain(self, fn): self.tools[fn.__name__] = fn; return fn


class FakeFactory:
    _basillio_memory_context = "owner context"
    async def run(self, domain, task, memory_context, **kwargs):
        return SimpleNamespace(provider="test:free", answer=f"done:{domain}:{task}", requires_approval=False, approval_reason="")
    async def run_niro(self, task, memory_context):
        return SimpleNamespace(provider="local:qwen", answer=f"done:niro:{task}", requires_approval=False, approval_reason="")


def test_context_compaction_preserves_request_edges_and_bounds_memory():
    from app.context_shaping import PINNED_INVARIANTS

    message = "START" + ("x" * (MAX_USER_CHARS + 500)) + "END"
    memory = "MEMSTART" + ("m" * (MAX_MEMORY_CHARS + 500)) + "MEMEND"
    prompt, metrics = compact_prompt(message, memory)
    # The pinned BIXO rules are added on top of the two bounded channels.
    pinned_overhead = sum(len(rule) + 2 for rule in PINNED_INVARIANTS)
    assert len(prompt) < MAX_USER_CHARS + MAX_MEMORY_CHARS + pinned_overhead + 500
    assert "START" in prompt and "END" in prompt
    assert "MEMSTART" in prompt and "MEMEND" in prompt
    assert metrics["request_chars_sent"] <= MAX_USER_CHARS
    assert metrics["memory_chars_sent"] <= MAX_MEMORY_CHARS
    # Pinned invariants survive compaction untouched.
    for rule in PINNED_INVARIANTS:
        assert rule in prompt


def test_cost_classification_does_not_assume_unknown_provider_is_free():
    assert classify_cost("ollama:qwen3:4b")[0] == 0.0
    assert classify_cost("openrouter:nvidia/model:free")[0] == 0.0
    assert classify_cost("tokenharbor:deepseek-v4.1-flash:free")[0] == 0.0
    assert classify_cost("gemini-3.5-flash-lite")[0] is None


def test_mcp_health_reports_lazy_connection_and_missing_command(tmp_path):
    cfg = tmp_path / "mcp.json"
    cfg.write_text(json.dumps({"mcpServers": {"ok": {"command": "/usr/bin/python3", "cwd": str(tmp_path)}, "bad": {"command": "/missing/mcp", "cwd": str(tmp_path)}}}))
    report = inspect_mcp_health(str(cfg), {})
    assert report["mode"] == "lazy_per_domain"
    assert report["configured"] == 2
    assert report["servers"][0]["connection_state"] == "lazy_not_connected"
    assert report["servers"][0]["status"] == "ready"
    assert report["servers"][1]["status"] == "degraded"


def test_estop_persists_and_fails_closed_on_corrupt_state(tmp_path, monkeypatch):
    monkeypatch.setattr(control_plane, "STATE_PATH", tmp_path / "estop.json")
    assert control_plane.get_estop_state()["enabled"] is False
    state = control_plane.set_estop(True, "owner requested stop")
    assert state["enabled"] is True
    assert control_plane.get_estop_state()["reason"] == "owner requested stop"
    control_plane.STATE_PATH.write_text("{broken")
    assert control_plane.get_estop_state()["enabled"] is True


def test_basillio_registers_nine_specialists_and_delegation(monkeypatch, tmp_path):
    from app import approval_policy, graph
    # The approval policy now lives in app.approval_policy (app.graph re-exports
    # it). Both bindings are patched so either import path is covered.
    monkeypatch.setattr(graph, "must_require_approval", lambda *args: False)
    monkeypatch.setattr(approval_policy, "must_require_approval", lambda *args: False)
    monkeypatch.setattr(control_plane, "STATE_PATH", tmp_path / "estop.json")
    control_plane.set_estop(False)
    agent = FakeAgent(); factory = FakeFactory()
    register_basillio_tools(agent, factory)
    assert set(agent.tools) == {"delegate_to_specialist", "delegate_to_hermes", "list_specialists"}
    specialists = json.loads(agent.tools["list_specialists"]())
    # FINO ليس وكيلًا مستقلًا: سبعة وكلاء قابلون للتفويض فقط (2026-11-30).
    assert len(specialists) == 8
    assert {item["agent"] for item in specialists} == {
        "bixo", "niro", "vira", "sira", "diva", "wavica", "tiro", "hermes",
    }
    import asyncio
    result = json.loads(asyncio.run(agent.tools["delegate_to_specialist"]("vira", "review architecture", "independent review")))
    assert result["status"] == "completed" and result["agent"] == "vira"


def test_delegation_budget_resets_for_each_supervisor_run(monkeypatch, tmp_path):
    from app import approval_policy, graph
    from app.basillio_runtime import begin_delegation_scope, end_delegation_scope

    monkeypatch.setenv("BIXO_CYCLE_MAX_DELEGATIONS", "2")
    monkeypatch.setattr(control_plane, "STATE_PATH", tmp_path / "estop.json")
    monkeypatch.setattr(graph, "must_require_approval", lambda *args: False)
    monkeypatch.setattr(approval_policy, "must_require_approval", lambda *args: False)
    control_plane.set_estop(False)

    agent = FakeAgent(); register_basillio_tools(agent, FakeFactory())
    import asyncio

    async def one_run():
        token = begin_delegation_scope()
        try:
            first = json.loads(await agent.tools["delegate_to_specialist"]("vira", "first", "why"))
            second = json.loads(await agent.tools["delegate_to_specialist"]("vira", "second", "why"))
            third = json.loads(await agent.tools["delegate_to_specialist"]("vira", "third", "why"))
            return first, second, third
        finally:
            end_delegation_scope(token)

    first, second, third = asyncio.run(one_run())
    assert first["status"] == second["status"] == "completed"
    assert third["status"] == "limit_reached"
    # A new owner request must start with a fresh budget, not inherit the old one.
    assert asyncio.run(one_run())[0]["status"] == "completed"


def test_basillio_does_not_delegate_when_estop_or_approval_is_required(monkeypatch, tmp_path):
    from app import approval_policy, graph
    monkeypatch.setattr(control_plane, "STATE_PATH", tmp_path / "estop.json")
    monkeypatch.setattr(graph, "must_require_approval", lambda *args: True)
    monkeypatch.setattr(approval_policy, "must_require_approval", lambda *args: True)
    agent = FakeAgent(); register_basillio_tools(agent, FakeFactory())
    control_plane.set_estop(True, "stop")
    import asyncio
    stopped = json.loads(asyncio.run(agent.tools["delegate_to_specialist"]("sira", "research", "why")))
    assert stopped["status"] == "stopped"
    control_plane.set_estop(False)
    agent2 = FakeAgent(); register_basillio_tools(agent2, FakeFactory())
    pending = json.loads(asyncio.run(agent2.tools["delegate_to_specialist"]("bixo", "write production file", "why")))
    assert pending["status"] == "owner_approval_required"


def test_tool_history_has_one_aggregate_budget_per_run():
    import asyncio
    async def scenario():
        token=bind_tool_history_budget(120)
        try:
            first=await guard_tool_output_with_budget("a"*100,tool_name="local_tool",max_chars=100)
            second=await guard_tool_output_with_budget("b"*100,tool_name="local_tool",max_chars=100)
            third=await guard_tool_output_with_budget("c"*100,tool_name="local_tool",max_chars=100)
            return first,second,third
        finally: reset_tool_history_budget(token)
    first,second,third=asyncio.run(scenario())
    assert len(first)==100
    assert "TRUNCATED" in second
    assert "BUDGET EXHAUSTED" in third


def test_basillio_delegates_independent_review_to_hermes(monkeypatch, tmp_path):
    from app import hermes_bridge
    from app.basillio_runtime import begin_delegation_scope, end_delegation_scope
    monkeypatch.setattr(control_plane, "STATE_PATH", tmp_path / "estop.json")
    control_plane.set_estop(False)
    async def fake_run(task, mode="review"):
        return {"status": "completed", "agent": "hermes", "mode": mode, "provider": "gemini-3.5-flash-lite", "answer": "evidence report"}
    monkeypatch.setattr(hermes_bridge, "run_hermes_task", fake_run)
    agent = FakeAgent(); register_basillio_tools(agent, FakeFactory())
    import asyncio
    token = begin_delegation_scope()
    try:
        result = json.loads(asyncio.run(agent.tools["delegate_to_hermes"]("Review auth boundaries", "review")))
        assert result["status"] == "completed"
        assert result["agent"] == "hermes"
        assert result["answer"] == "evidence report"
    finally:
        end_delegation_scope(token)
