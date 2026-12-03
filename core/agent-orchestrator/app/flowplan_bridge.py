"""FlowPlan bridge: local tool adapters that talk HTTP to the FlowPlan MCP server.

pydantic_ai's streamable-HTTP MCP client fails the FlowPlan handshake, while a
plain HTTP JSON-RPC session works reliably (verified with curl). This bridge
exposes a bounded subset of FlowPlan's tools to NIRO as native tools, keeping
the visual review loop: NIRO posts plans/cards; the owner reviews them in the
FlowPlan window and leaves feedback, which NIRO reads back via
get_flowplan_feedback.

Read-only for the BIXO system: FlowPlan stores its own plan data; this bridge
never touches production files, services, or permissions.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

MCP_URL = "http://127.0.0.1:3100/mcp"
STATE_DIR = Path("/home/basil/BIXOHEROAI/data/flowplan")
SESSION_FILE = STATE_DIR / "session.json"
CONNECT_TIMEOUT = 5.0
CALL_TIMEOUT = 20.0

CARD_TYPES = {"research", "planning", "create", "edit", "test"}


async def _ensure_session(client: httpx.AsyncClient) -> str | None:
    """Return a cached MCP session id, initializing a new one when needed."""
    cached = ""
    try:
        cached = SESSION_FILE.read_text(encoding="utf-8").strip()
    except (OSError, FileNotFoundError):
        pass
    if cached:
        probe = await client.post(
            MCP_URL,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "mcp-session-id": cached,
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        if probe.status_code == 200:
            return cached
    init = await client.post(
        MCP_URL,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "bixo-flowplan-bridge", "version": "0.1"},
            },
        },
    )
    init.raise_for_status()
    session_id = init.headers.get("mcp-session-id", "")
    if session_id:
        STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(SESSION_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as stream:
            stream.write(session_id)
        await client.post(
            MCP_URL,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "mcp-session-id": session_id,
            },
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
    return session_id


async def _call_tool(name: str, arguments: dict) -> str:
    timeout = httpx.Timeout(CALL_TIMEOUT, connect=CONNECT_TIMEOUT)
    async with httpx.AsyncClient(timeout=timeout) as client:
        session_id = await _ensure_session(client)
        if not session_id:
            return "FlowPlan غير متاح: لم يكتمل إنشاء الجلسة. تأكد أن تطبيق FlowPlan يعمل."
        response = await client.post(
            MCP_URL,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "mcp-session-id": session_id,
            },
            json={
                "jsonrpc": "2.0",
                "id": int(time.time() * 1000) % 100000,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
        )
        response.raise_for_status()
        body = response.text
        start = body.find('{"jsonrpc"')
        if start < 0:
            return "رد غير مفهوم من FlowPlan."
        payload = json.loads(body[start:body.rfind("}") + 1])
        result = payload.get("result", {})
        texts = [item.get("text", "") for item in result.get("content", []) if item.get("type") == "text"]
        return "\n".join(texts) or "FlowPlan رد بدون نص."


def _parse_json_answer(text: str) -> dict | str:
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return text


async def create_flowplan_plan(title: str, description: str, icon: str = "📋") -> str:
    """Create a review plan on the owner's FlowPlan board and return its plan_id."""
    if not title.strip() or len(title) > 200:
        raise ValueError("عنوان الخطة مطلوب (حتى 200 حرف).")
    if len(description) > 4000:
        raise ValueError("الوصف أطول من الحد (4000).")
    result = await _call_tool("create_plan", {"title": title.strip(), "icon": icon[:8], "description": description.strip()[:4000]})
    parsed = _parse_json_answer(result)
    if isinstance(parsed, dict) and parsed.get("planId"):
        return f"تم إنشاء الخطة على اللوحة. plan_id={parsed['planId']} — بانتظار مراجعة المالك."
    return f"FlowPlan: {result[:500]}"


async def add_flowplan_card(plan_id: str, title: str, description: str, card_type: str = "research", dependencies: list[str] | None = None) -> str:
    """Add one review card to an existing FlowPlan plan."""
    if not plan_id.strip() or not title.strip():
        raise ValueError("plan_id والعنوان مطلوبان.")
    card_type = card_type.strip().casefold()
    if card_type not in CARD_TYPES:
        raise ValueError("نوع البطاقة غير معروف. المسموح: " + ", ".join(sorted(CARD_TYPES)))
    deps = [d.strip() for d in (dependencies or []) if d.strip()][:10]
    plan_payload = _parse_json_answer(await _call_tool("get_plan", {"plan_id": plan_id.strip()}))
    if not isinstance(plan_payload, dict) or "cards" not in plan_payload:
        raise ValueError("الخطة غير موجودة أو تعذر قراءة بطاقاتها قبل الإضافة.")
    existing_cards = plan_payload.get("cards", [])
    existing_ids = {str(card.get("id")) for card in existing_cards if card.get("id")}
    if existing_cards and not deps:
        raise ValueError("FlowPlan يشترط ربط كل بطاقة جديدة باعتمادية واحدة على الأقل؛ مرر card_id من بطاقة سابقة.")
    if any(dep not in existing_ids for dep in deps):
        raise ValueError("كل dependency لازم يكون card_id موجود بالفعل في نفس الخطة.")
    result = await _call_tool(
        "add_cards",
        {
            "plan_id": plan_id.strip(),
            "cards": [{
                "title": title.strip()[:200],
                "description": description.strip()[:4000],
                "card_type": card_type,
                "repo": "BIXOHEROAI",
                "files": [],
                "dependencies": deps,
            }],
        },
    )
    parsed = _parse_json_answer(result)
    if isinstance(parsed, dict) and parsed.get("cardIds"):
        return f"تمت إضافة البطاقة. card_id={parsed['cardIds'][0]}"
    return f"FlowPlan: {result[:500]}"


async def get_flowplan_feedback(plan_id: str) -> str:
    """Read the owner's questions/directives/issues left on the board."""
    if not plan_id.strip():
        raise ValueError("plan_id مطلوب.")
    plan_payload = _parse_json_answer(await _call_tool("get_plan", {"plan_id": plan_id.strip()}))
    if not isinstance(plan_payload, dict) or "cards" not in plan_payload:
        return "تعذر قراءة الخطة أو أنها غير موجودة."
    card_ids = {str(card.get("id")) for card in plan_payload.get("cards", []) if card.get("id")}
    if not card_ids:
        return "لا توجد بطاقات في الخطة، وبالتالي لا توجد ملاحظات مرتبطة بها."
    # Upstream FlowPlan get_all_feedback takes NO arguments and returns all unread feedback.
    all_feedback = _parse_json_answer(await _call_tool("get_all_feedback", {}))
    if not isinstance(all_feedback, list):
        return f"تعذر قراءة ملاحظات FlowPlan: {str(all_feedback)[:500]}"
    matched = [item for item in all_feedback if str(item.get("card_id", "")) in card_ids]
    if not matched:
        return "لا توجد ملاحظات من المالك على هذه الخطة بعد."
    compact = [{
        "card_id": item.get("card_id"),
        "type": item.get("feedback_type"),
        "text": item.get("text"),
        "owner": item.get("owner_username"),
        "timestamp": item.get("timestamp"),
    } for item in matched]
    return "ملاحظات المالك على الخطة:\n" + json.dumps(compact, ensure_ascii=False)[:3000]


async def get_flowplan_plan(plan_id: str) -> str:
    """Read the current cards and dependencies of a plan (for review summaries)."""
    if not plan_id.strip():
        raise ValueError("plan_id مطلوب.")
    result = await _call_tool("get_plan", {"plan_id": plan_id.strip()})
    parsed = _parse_json_answer(result)
    if isinstance(parsed, dict):
        cards = parsed.get("cards", [])
        summary = [f"- {c.get('title','?')} [{c.get('type','?')}]" for c in cards[:40]]
        return f"الخطة تحتوي {len(cards)} بطاقة:\n" + "\n".join(summary)
    return f"FlowPlan: {result[:500]}"


def register_flowplan_bridge(agent) -> None:
    """Attach the FlowPlan visual-review tools (NIRO scope)."""
    agent.tool_plain(
        name="create_flowplan_plan",
        description=(
            "أنشئ خطة مراجعة على لوحة FlowPlan المرئية للمالك. البطاقات تظهر بصريًا "
            "على سطح مكتب المالك، ويمكنه كتابة ملاحظات وأوامر على كل بطاقة تقرأها "
            "لاحقًا بـget_flowplan_feedback. استخدمها لعرض خطط مراجعتك وتحسيناتك."
        ),
        timeout=30,
    )(create_flowplan_plan)
    agent.tool_plain(
        name="add_flowplan_card",
        description=(
            "أضف بطاقة مراجعة إلى خطة موجودة على لوحة FlowPlan. الأنواع: research, "
            "planning, create, edit, test. الاعتماديات تكون بأرقام بطاقات سابقة."
        ),
        timeout=30,
    )(add_flowplan_card)
    agent.tool_plain(
        name="get_flowplan_feedback",
        description="اقرأ أسئلة وتوجيهات المالك المكتوبة على بطاقات الخطة في لوحة FlowPlan.",
        timeout=30,
    )(get_flowplan_feedback)
    agent.tool_plain(
        name="get_flowplan_plan",
        description="اقرأ بطاقات خطة موجودة على لوحة FlowPlan مع أنواعها (لملخصات المراجعة).",
        timeout=30,
    )(get_flowplan_plan)
