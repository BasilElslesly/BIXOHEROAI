"""Unit tests for the FlowPlan HTTP bridge (mocked HTTP, no live board)."""

import json

import pytest
from app import flowplan_bridge
from app.flowplan_bridge import (
    add_flowplan_card,
    create_flowplan_plan,
    get_flowplan_feedback,
    get_flowplan_plan,
    register_flowplan_bridge,
)
from fastapi import HTTPException  # noqa: F401 - keeps import surface honest


@pytest.fixture
def fake_mcp(monkeypatch):
    """Patch the transport: successful session + scripted tool responses."""
    calls = []

    async def fake_call(name, arguments):
        calls.append((name, arguments))
        if name == "create_plan":
            return json.dumps({"planId": "plan-1"})
        if name == "get_plan":
            return json.dumps({"id": "plan-1", "cards": [{"id": "card-1", "type": "research"}]})
        if name == "get_all_feedback":
            return json.dumps([])
        return json.dumps({"cardIds": ["card-9"]})

    monkeypatch.setattr(flowplan_bridge, "_call_tool", fake_call)
    return calls


def test_bridge_registers_four_tools():
    registered = []

    class FakeAgent:
        def tool_plain(self, name=None, description=None, timeout=None, **kwargs):
            def decorator(func):
                registered.append(name)
                return func
            return decorator

    register_flowplan_bridge(FakeAgent())
    assert set(registered) == {
        "create_flowplan_plan", "add_flowplan_card",
        "get_flowplan_feedback", "get_flowplan_plan",
    }


@pytest.mark.asyncio
async def test_create_plan_returns_plan_id(fake_mcp):
    result = await create_flowplan_plan("مراجعة", "وصف", "🔍")
    assert "plan-1" in result
    assert fake_mcp[0][0] == "create_plan"
    assert fake_mcp[0][1]["title"] == "مراجعة"


@pytest.mark.asyncio
async def test_add_card_validates_type(fake_mcp):
    with pytest.raises(ValueError):
        await add_flowplan_card("plan-1", "عنوان", "وصف", "طبخ")
    result = await add_flowplan_card("plan-1", "عنوان", "وصف", "test", ["card-1"])
    assert "card-9" in result
    assert fake_mcp[-1][1]["cards"][0]["card_type"] == "test"
    assert fake_mcp[-1][1]["cards"][0]["dependencies"] == ["card-1"]


@pytest.mark.asyncio
async def test_feedback_empty_and_present(fake_mcp, monkeypatch):
    async def empty(name, arguments):
        if name == "get_plan":
            return json.dumps({"cards": [{"id": "card-1", "type": "research"}]})
        assert name == "get_all_feedback" and arguments == {}
        return json.dumps([])

    monkeypatch.setattr(flowplan_bridge, "_call_tool", empty)
    assert "لا توجد ملاحظات" in await get_flowplan_feedback("plan-1")

    async def filled(name, arguments):
        if name == "get_plan":
            return json.dumps({"cards": [{"id": "card-1", "type": "research"}]})
        assert name == "get_all_feedback" and arguments == {}
        return json.dumps([
            {"card_id": "card-1", "feedback_type": "question", "text": "وصف أكثر؟"},
            {"card_id": "other-card", "feedback_type": "issue", "text": "خارج الخطة"},
        ])

    monkeypatch.setattr(flowplan_bridge, "_call_tool", filled)
    out = await get_flowplan_feedback("plan-1")
    assert "ملاحظات المالك" in out
    assert "وصف أكثر؟" in out
    assert "خارج الخطة" not in out


@pytest.mark.asyncio
async def test_get_plan_summarizes_cards(fake_mcp, monkeypatch):
    async def fake(name, arguments):
        return json.dumps({"cards": [
            {"title": "أ", "type": "research"},
            {"title": "ب", "type": "planning"},
        ]})

    monkeypatch.setattr(flowplan_bridge, "_call_tool", fake)
    out = await get_flowplan_plan("plan-1")
    assert "2 بطاقة" in out
    assert "- أ [research]" in out


@pytest.mark.asyncio
async def test_call_tool_handles_missing_flowplan(monkeypatch):
    class FakeResponse:
        status_code = 200
        text = "data: {\"jsonrpc\":\"2.0\",\"id\":1,\"result\":{\"content\":[{\"type\":\"text\",\"text\":\"{}\"}]}}"

        @property
        def headers(self):
            return {"mcp-session-id": "sess-1"}

        def raise_for_status(self): ...

    class FakeClient:
        def __init__(self, *a, **k): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, headers=None, json=None):
            if json and json.get("method") == "initialize":
                return FakeResponse()
            return FakeResponse()

    monkeypatch.setattr(flowplan_bridge.httpx, "AsyncClient", FakeClient)
    out = await flowplan_bridge._call_tool("get_plan", {"plan_id": "p"})
    assert out is not None


def test_bridge_does_not_touch_production_paths():
    source = flowplan_bridge.__file__
    with open(source, encoding="utf-8") as stream:
        text = stream.read()
    assert "self_development" not in text
    assert "apply_bixo_patch" not in text
    assert "systemctl" not in text


@pytest.mark.asyncio
async def test_add_card_requires_existing_dependency_when_plan_has_cards(monkeypatch):
    calls = []
    async def fake(name, arguments):
        calls.append((name, arguments))
        if name == "get_plan":
            return json.dumps({"cards": [{"id": "card-1", "type": "research"}]})
        return json.dumps({"cardIds": ["card-2"]})
    monkeypatch.setattr(flowplan_bridge, "_call_tool", fake)
    with pytest.raises(ValueError, match="اعتمادية"):
        await add_flowplan_card("plan-1", "البطاقة الثانية", "وصف", "planning")
    with pytest.raises(ValueError, match="موجود"):
        await add_flowplan_card("plan-1", "البطاقة الثانية", "وصف", "planning", ["unknown"])
    result = await add_flowplan_card("plan-1", "البطاقة الثانية", "وصف", "planning", ["card-1"])
    assert "card-2" in result
    assert calls[-1][1]["cards"][0]["dependencies"] == ["card-1"]
