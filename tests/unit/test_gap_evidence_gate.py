"""اختبارات بوابة الدليل: لا يتحول كلام NIRO عن فجوة إلى طلب تعديل إلا بدليل.

التصميم المعتمد (قرار المالك 2026-11-22):
1) NIRO يبلّغ بوصف محدد + مصدر أداة + اقتباس مخرج + موضع.
2) BASILLIO يتحقق من كفاية الدليل.
3) منع التكرار قبل الإنشاء.
4) عند الكفاية: BASILLIO ينشئ الطلب باسم NIRO (المكتشف) ويعلن أنه هو من سجّله.
5) ثم VIRA → BASILLIO أمر → BIXO تنفيذ → NIRO تحقق مستقل.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app import change_review as cr  # noqa: E402

GOOD = dict(
    title="غياب فحص حالة خدمة التقرير الصباحي",
    description="لا توجد قراءة لحالة خدمة التقرير الصباحي قبل تشغيلها، فالفشل يظهر متأخرًا بلا إنذار مبكر.",
    evidence_source="list_bixo_services",
    evidence_quote="bixo-morning-report.service loaded inactive dead",
    locator="bixo-morning-report.service",
    risk="منخفض: قراءة فقط.",
)


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(cr, "STORE_DIR", tmp_path / "changes")
    monkeypatch.setattr(cr, "STORE_FILE", tmp_path / "changes" / "requests.jsonl")
    return tmp_path


def test_finding_without_evidence_is_refused(store):
    assert cr.report_gap("عنوان فجوة واضح", "وصف طويل بما يكفي لاجتياز حد الوصف المطلوب هنا.", "my_opinion", "short", "x")["status"] == "refused"
    assert cr.report_gap(**{**GOOD, "evidence_quote": "قصير"})["status"] == "refused"
    assert cr.report_gap(**{**GOOD, "locator": "في مكان ما بالنظام"})["status"] == "refused"
    assert cr.report_gap(**{**GOOD, "description": "قصير"})["status"] == "refused"
    assert cr.pending_findings()["count"] == 0


def test_opinion_restated_as_evidence_is_rejected_by_basillio(store):
    description = "الفجوة أن الخدمة ربما تفشل بلا إنذار مبكر، وهذا استنتاج من قراءة سريعة."
    finding = cr.report_gap(
        **{**GOOD, "description": description, "evidence_quote": description + " وهذا يحتاج تأكيدًا."},
    )
    result = cr.verify_and_register_gap(finding["id"], actor="basillio")
    assert result["status"] == cr.FINDING_REJECTED
    assert any("صياغة" in problem or "الموضع" in problem for problem in result["problems"])
    assert cr.list_changes()["count"] == 0, "لا يُنشأ أي طلب من رأي معاد صياغته"


def test_sufficient_evidence_creates_change_on_behalf_of_niro(store):
    finding = cr.report_gap(**GOOD)
    assert finding["status"] == cr.FINDING_PENDING
    assert cr.list_changes()["count"] == 0, "البلاغ وحده لا يُنشئ طلبًا"

    result = cr.verify_and_register_gap(finding["id"], actor="basillio")
    assert result["status"] == cr.FINDING_REGISTERED
    change = cr.list_changes()["changes"][0]
    assert change["stage"] == cr.STAGE_PROPOSED
    assert change["discoverer"] == "niro"
    assert change["registered_by"] == "basillio"
    assert "اكتشفها niro وسجّلها basillio" in change["registration_note"]
    assert change["evidence_source"] == GOOD["evidence_source"]
    assert change["locator"] == GOOD["locator"]


def test_duplicate_gap_is_not_registered_twice(store):
    first = cr.verify_and_register_gap(cr.report_gap(**GOOD)["id"], actor="basillio")
    assert first["status"] == cr.FINDING_REGISTERED
    second = cr.verify_and_register_gap(cr.report_gap(**GOOD)["id"], actor="basillio")
    assert second["status"] == cr.FINDING_DUPLICATE
    assert second["existing_change_id"] == first["change_id"]
    assert cr.list_changes()["count"] == 1


def test_duplicate_against_a_normal_open_change(store):
    cr.submit_change(GOOD["title"], GOOD["description"], risk="منخفض")
    finding = cr.report_gap(**GOOD)
    result = cr.verify_and_register_gap(finding["id"], actor="basillio")
    assert result["status"] == cr.FINDING_DUPLICATE
    assert cr.list_changes()["count"] == 1, "التكرار مع طلب عادي مفتوح لا يُضاعف السجل"


def test_roles_are_enforced_on_the_gate(store):
    finding = cr.report_gap(**GOOD)
    # لا BASILLIO يبلّغ، ولا NIRO يتحقق/يسجّل، ولا غيرهما.
    assert cr.report_gap(**{**GOOD, "actor": "basillio"})["status"] == "refused"
    assert cr.verify_and_register_gap(finding["id"], actor="niro")["status"] == "refused"
    assert cr.verify_and_register_gap(finding["id"], actor="bixo")["status"] == "refused"
    assert cr.verify_and_register_gap("gap-deadbeef", actor="basillio")["status"] == "not_found"


def test_registration_does_not_bypass_security_review(store):
    change_id = cr.verify_and_register_gap(cr.report_gap(**GOOD)["id"], actor="basillio")["change_id"]
    premature = cr.order_execution(change_id, "نفّذ التعديل الآن بلا مراجعة أمنية.", actor="basillio")
    assert premature["status"] == "refused" and "VIRA" in premature["reason"]
    cr.security_verdict(change_id, "approve", "قراءة فقط بلا صلاحيات جديدة.", actor="vira")
    cr.order_execution(change_id, "نفّذ الإضافة المحددة فقط.", actor="basillio")
    cr.mark_executed(change_id, "التنفيذ تم والاختبارات خضراء.", actor="bixo")
    assert cr.verify_result(change_id, True, "أعدت القراءة والاختبار: سليم.", actor="niro")["status"] == "verified"


def test_tool_roles_expose_the_gate_to_the_right_agents(store):
    from app.change_review_tools import register_change_review_tools

    class FakeAgent:
        def __init__(self):
            self.tools = {}

        def tool_plain(self, *, name, description, timeout=30, retries=0):
            def deco(fn):
                self.tools[name] = fn
                return fn

            return deco

    niro, basillio = FakeAgent(), FakeAgent()
    register_change_review_tools(niro, "niro")
    register_change_review_tools(basillio, "basillio")
    assert "report_gap_finding" in niro.tools
    assert "verify_and_register_gap" not in niro.tools
    assert "verify_and_register_gap" in basillio.tools
    assert "report_gap_finding" not in basillio.tools

    finding = niro.tools["report_gap_finding"](
        GOOD["title"], GOOD["description"], GOOD["evidence_source"], GOOD["evidence_quote"], GOOD["locator"])
    assert '"pending_verification"' in finding
    finding_id = finding.split('"id": "')[1].split('"')[0]
    registered = basillio.tools["verify_and_register_gap"](finding_id)
    assert '"registered"' in registered and '"discoverer": "niro"' in registered
