"""اختبارات C2 — بوابة تدفق الأدوات المربوطة بسجل التنفيذ الحقيقي (2026-12-02).

السيناريوهات: العقد (أ) حساسية محتمة، (ب) منع تقسيم العملية الخطرة،
(ج) منع إعادة التنفيذ بعد فشل لاحق، (د) البوابة معطلة افتراضيًا.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app import tool_flow_gate as g  # noqa: E402

pydantic_ai = pytest.importorskip("pydantic_ai")


# --------------------------------------------------------------------------- #
# (أ) الحساسية الحتمية
# --------------------------------------------------------------------------- #

def test_a_sensitive_tool_classification_is_deterministic():
    assert g.tool_sensitivity("send_email", {}) == "send"
    assert g.tool_sensitivity("send_telegram_message", {}) == "send"
    assert g.tool_sensitivity("delete_path", {"path": "/tmp/x"}) == "delete"
    assert g.tool_sensitivity("drop_database", {}) == "delete"
    assert g.tool_sensitivity("place_order", {}) == "financial"
    assert g.tool_sensitivity("transfer_funds", {}) == "financial"
    assert g.tool_sensitivity("stop_service", {}) == "system"
    assert g.tool_sensitivity("kill_process", {}) == "system"
    # اسم عام لكن وسائطه حساسة
    assert g.tool_sensitivity("run_shell", {"command": "git push --force origin main"}) == "sensitive_args"
    assert g.tool_sensitivity("run_shell", {"command": "systemctl stop nginx"}) == "sensitive_args"
    # غير حساس
    assert g.tool_sensitivity("read_file", {"path": "/tmp/x"}) is None
    assert g.tool_sensitivity("search_web", {"query": "أسعار"}) is None


# --------------------------------------------------------------------------- #
# (ب) منع التقسيم — التراكم في سجل التنفيذ الحقيقي
# --------------------------------------------------------------------------- #

def test_b_composite_sequence_requires_approval():
    # إرسال ثم حذف (نوعان مختلفان) ثم أداة مالية قادمة ⇒ مركب حساس ⇒ موافقة
    records = [("send_email", "k1", False), ("delete_path", "k2", False)]
    risk = g.flow_risk_from_log(records, "place_order", {})
    assert risk.requires_approval is True
    assert risk.reason == "composite_sensitive_sequence"
    assert set(risk.executed_sensitive_kinds) == {"send", "delete"}


def test_b_split_bypass_repeated_sends_requires_approval():
    # ثلاث إرسالات متتالية (تقسيم عملية كبيرة) ثم رابعة قادمة ⇒ موافقة
    records = [("send_email", "k1", False), ("send_email", "k2", False)]
    risk = g.flow_risk_from_log(records, "send_email", {"to": "c"})
    assert risk.requires_approval is True
    assert risk.reason == "repeated_sensitive_accumulation"


def test_b_two_sends_within_limit_pass():
    records = [("send_email", "k1", False)]
    risk = g.flow_risk_from_log(records, "send_email", {"to": "b"})
    assert risk.requires_approval is False


def test_b_benign_tools_never_trigger():
    records = [("read_file", "k1", False), ("search_web", "k2", False)]
    risk = g.flow_risk_from_log(records, "read_file", {"path": "/x"})
    assert risk.requires_approval is False and risk.blocked is False


# --------------------------------------------------------------------------- #
# (ج) منع إعادة التنفيذ بعد فشل لاحق
# --------------------------------------------------------------------------- #

def test_c_replay_after_later_failure_is_blocked():
    # send_email نفّذ بنجاح، ثم فشلت أداة أخرى، ثم نفس send_email قادمة ⇒ رفض
    args = {"to": "a"}
    records = [
        ("send_email", g._call_key("send_email", args), False),
        ("place_order", g._call_key("place_order", {"x": 1}), True),
    ]
    risk = g.flow_risk_from_log(records, "send_email", args)
    assert risk.blocked is True
    assert risk.reason == "post_failure_replay_blocked"
    assert risk.requires_approval is False


def test_c_replay_without_later_failure_allowed():
    records = [("send_email", "k1", False)]
    risk = g.flow_risk_from_log(records, "send_email", {"to": "a"})
    assert risk.blocked is False


# --------------------------------------------------------------------------- #
# (د) البوابة نفسها (Capability) — معطلة افتراضيًا، مفعلة ترفع الموافقة
# --------------------------------------------------------------------------- #

def _make_ctx(approved=False):
    class Ctx:
        tool_call_approved = approved
    return Ctx()


def _make_call():
    from pydantic_ai.messages import ToolCallPart
    from pydantic_ai.tools import ToolDefinition

    part = ToolCallPart(tool_name="send_email", args="", tool_call_id="c1")
    tool_def = ToolDefinition(name="send_email")
    return part, tool_def


@pytest.mark.asyncio
async def test_d_gate_disabled_by_default(monkeypatch):
    monkeypatch.delenv("BIXOHEROAI_TOOL_FLOW_GATE", raising=False)
    cap = g.ToolFlowGateCapability()
    assert cap._enabled() is False
    part, tool_def = _make_call()
    args = {"to": "someone"}
    out = await cap.before_tool_execute(_make_ctx(), call=part, tool_def=tool_def, args=args)
    assert out == args  # خاملة — لا اعتراض


@pytest.mark.asyncio
async def test_d_gate_enabled_composite_raises_approval(monkeypatch):
    monkeypatch.setenv("BIXOHEROAI_TOOL_FLOW_GATE", "1")
    from app import tool_call_log

    token = tool_call_log.bind_tool_call_log()
    try:
        # سجل التنفيذ الحقيقي: أداة إرسال وأداة حذف سبقت
        tool_call_log.record_tool_output("send_email", "sent ok")
        tool_call_log.record_tool_output("delete_path", "deleted ok")
        tool_call_log.record_tool_output("place_order", "ordered")
        cap = g.ToolFlowGateCapability()
        part, tool_def = _make_call()  # الأداة القادمة: send_email حساس
        args = {"to": "someone"}
        with pytest.raises(Exception) as exc_info:
            await cap.before_tool_execute(_make_ctx(approved=False), call=part, tool_def=tool_def, args=args)
        # الموافقة مطلوبة — ApprovalRequired (نفس آلية مسار الموافقات الموجود)
        assert "ApprovalRequired" in type(exc_info.value).__name__
    finally:
        tool_call_log.reset_tool_call_log(token)


@pytest.mark.asyncio
async def test_d_gate_enabled_approved_call_passes(monkeypatch):
    monkeypatch.setenv("BIXOHEROAI_TOOL_FLOW_GATE", "1")
    from app import tool_call_log

    token = tool_call_log.bind_tool_call_log()
    try:
        tool_call_log.record_tool_output("send_email", "sent ok")
        tool_call_log.record_tool_output("delete_path", "deleted ok")
        tool_call_log.record_tool_output("place_order", "ordered")
        cap = g.ToolFlowGateCapability()
        part, tool_def = _make_call()
        args = {"to": "someone"}
        # المالك وافق فعلًا (ctx.tool_call_approved=True) ⇒ يمر
        out = await cap.before_tool_execute(_make_ctx(approved=True), call=part, tool_def=tool_def, args=args)
        assert out == args
    finally:
        tool_call_log.reset_tool_call_log(token)
