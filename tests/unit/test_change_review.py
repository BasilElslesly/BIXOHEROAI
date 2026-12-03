"""اختبارات دورة تعديل النظام: NIRO → VIRA → BASILLIO → BIXO → NIRO."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app import change_review as cr  # noqa: E402


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(cr, "STORE_DIR", tmp_path / "changes")
    monkeypatch.setattr(cr, "STORE_FILE", tmp_path / "changes" / "requests.jsonl")
    return tmp_path


def _proposal():
    result = cr.submit_change(
        "تسريع دورة الاختبارات",
        "تشغيل الاختبارات المتوازية لتقليل زمن الدورة من 80 ثانية إلى أقل من 40.",
        risk="منخفض: لا تغيير سلوكي.",
        evidence="قياس زمني موثّق في تقرير NIRO.",
    )
    assert result["status"] == "proposed"
    return result["id"]


def test_happy_path_requires_every_role_in_order(store):
    change_id = _proposal()
    assert cr.security_verdict(change_id, "approve", "لا أثر أمني: لا صلاحيات جديدة.", actor="vira")["status"] == "vira_approved"
    assert cr.order_execution(change_id, "طبّق التوازي في إعداد pytest فقط.", actor="basillio")["status"] == "ordered"
    assert cr.mark_executed(change_id, "pytest -q زمن 38.5 ثانية، 0 فشل.", actor="bixo")["status"] == "executed"
    assert cr.verify_result(change_id, True, "أعدت القياس: 37.9 ثانية والاختبارات خضراء.", actor="niro")["status"] == "verified"
    state = cr.list_changes()["changes"][0]
    assert state["stage"] == cr.STAGE_VERIFIED


def test_security_block_stops_the_chain(store):
    change_id = _proposal()
    assert cr.security_verdict(change_id, "block", "يفتح منفذًا خارجيًا بلا مصادقة.", actor="vira")["status"] == "vira_blocked"
    refused = cr.order_execution(change_id, "نفّذ الآن بلا شرط.", actor="basillio")
    assert refused["status"] == "refused" and "موقوف" in refused["reason"]
    assert cr.mark_executed(change_id, "تم على مسؤوليتي أنا.", actor="bixo")["status"] == "refused"


def test_cannot_skip_vira(store):
    change_id = _proposal()
    skipped = cr.order_execution(change_id, "ابدأ التنفيذ مباشرة بلا مراجعة أمنية.", actor="basillio")
    assert skipped["status"] == "refused" and "VIRA" in skipped["reason"]
    assert cr.list_changes()["changes"][0]["stage"] == cr.STAGE_PROPOSED


def test_roles_are_enforced(store):
    change_id = _proposal()
    # NIRO لا يحكم أمنيًا، وBIXO لا يأمر، وBASILLIO لا ينفّذ، وVIRA لا يغلق.
    assert cr.security_verdict(change_id, "approve", "أنا أرى أنها آمنة تمامًا.", actor="niro")["status"] == "refused"
    assert cr.order_execution(change_id, "أمر مني أنا المنفّذ.", actor="bixo")["status"] == "refused"
    assert cr.mark_executed(change_id, "نفّذت بلا أمر.", actor="basillio")["status"] == "refused"
    assert cr.verify_result(change_id, True, "أغلقها أنا بدل NIRO.", actor="vira")["status"] == "refused"
    assert cr.submit_change("اقتراح من الوكيل الخطأ للنظام", "تفصيل كافٍ لتجاوز الحد الأدنى.", actor="bixo")["status"] == "refused"


def test_cannot_close_before_execution(store):
    change_id = _proposal()
    cr.security_verdict(change_id, "approve", "آمن ولا يمسّ الصلاحيات.", actor="vira")
    cr.order_execution(change_id, "نفّذ التعديل المحدد فقط.", actor="basillio")
    early = cr.verify_result(change_id, True, "أغلق بلا دليل تنفيذ.", actor="niro")
    assert early["status"] == "refused" and "تنفيذ" in early["reason"]


def test_failed_verification_is_recorded(store):
    change_id = _proposal()
    cr.security_verdict(change_id, "approve", "آمن بشرط عدم تغيير الصلاحيات.", actor="vira")
    cr.order_execution(change_id, "نفّذ بحسب الوصف المعتمد.", actor="basillio")
    cr.mark_executed(change_id, "التنفيذ تم، الاختبارات خضراء محليًا.", actor="bixo")
    assert cr.verify_result(change_id, False, "القياس لم يتحسن؛ الزمن 81 ثانية.", actor="niro")["status"] == cr.STAGE_FAILED


def test_validation_and_unknown_ids(store):
    assert cr.submit_change("قصير", "قصير")["status"] == "refused"
    assert cr.security_verdict("chg-deadbeef", "approve", "سبب كافٍ للاختبار.")["status"] == "not_found"
    assert cr.order_execution("chg-deadbeef", "أمر كافٍ للاختبار.")["status"] == "not_found"


def test_tool_registration_follows_roles(store):
    from app.change_review_tools import register_change_review_tools

    class FakeAgent:
        def __init__(self):
            self.tools = {}

        def tool_plain(self, *, name, description, timeout=30, retries=0):
            def deco(fn):
                self.tools[name] = fn
                return fn

            return deco

    expected = {
        "niro": {"list_change_requests", "submit_change_request", "verify_change_result",
                 "request_sira_research", "report_gap_finding"},
        "vira": {"list_change_requests", "review_change_security"},
        "basillio": {"list_change_requests", "order_change_execution",
                     "list_pending_gap_findings", "verify_and_register_gap"},
        "bixo": {"list_change_requests", "mark_change_executed"},
    }
    for actor, names in expected.items():
        agent = FakeAgent()
        register_change_review_tools(agent, actor)
        assert set(agent.tools) == names, actor

    # NIRO يملك الأدوات الأربع ويعمل بها فعلًا
    niro = FakeAgent()
    register_change_review_tools(niro, "niro")
    proposed = niro.tools["submit_change_request"](
        "تحديث فحص التبعيات", "إضافة فحص أسبوعي آلي للتبعيات مع تقرير.", "منخفض", "تقرير SIRA")
    assert '"proposed"' in proposed
    change_id = proposed.split('"id": "')[1].split('"')[0]
    assert '"not_found"' not in niro.tools["verify_change_result"](change_id, True, "لا تنفيذ بعد")


# ---------------------------------------------------------------------------
# شرط المالك (2026-11-23): كلام NIRO عن فجوة لا يتحول أبدًا إلى Change Request
# تلقائيًا. BASILLIO يتحقق من الدليل أولًا، ويمنع التكرار، ويُسجّل الطلب باسم
# NIRO (المكتشف) مع توضيح أن BASILLIO هو من سجّله.
# ---------------------------------------------------------------------------

VALID_EVIDENCE_QUOTE = (
    "bixoheroai-fino.service ActiveState=inactive SubState=dead "
    "UnitFileState=enabled InactiveEnterTimestamp=Sun 2026-11-22"
)
GAP_TITLE = "خدمة FINO مفعّلة لكنها متوقفة منذ 2026-11-20"
GAP_DETAIL = (
    "وكيل FINO مسجّل بمهام محاسبة وواجهة API محلية على المنفذ 8001، لكن خدمته "
    "بالحالة enabled/inactive/dead منذ 2026-11-20، فأي طلب محاسبي عبر الواجهة يفشل "
    "بلا سبب ظاهر في المنظومة، ويؤثر على دورة المحاسبة المعتمدة."
)


def _niro_gap(store, *, title=GAP_TITLE, detail=GAP_DETAIL, quote=VALID_EVIDENCE_QUOTE,
              source="list_bixo_services", locator="bixoheroai-fino.service"):
    result = cr.report_gap(
        title, detail, evidence_source=source,
        evidence_quote=quote, locator=locator, actor=cr.ROLE_PROPOSER,
    )
    assert result["status"] == cr.FINDING_PENDING, result
    return result["id"]


def test_gap_report_never_creates_change_request_by_itself(store):
    """الشرط 1+5: بلاغ NIRO يبقى قيد التحقق ولا يولّد طلبًا تلقائيًا."""
    finding_id = _niro_gap(store)
    ledger = cr._events()
    findings = [e for e in ledger if e.get("id") == finding_id]
    assert all(e.get("kind") == "gap_finding" for e in findings)
    assert not any(str(e.get("id", "")).startswith("chg-") for e in ledger)


def test_basillio_rejects_opinion_without_tool_evidence(store):
    """الشرط 2: رأي أو انطباع بلا دليل أداة يُرفض ولا يُنشأ أي طلب."""
    opinion_id = cr.report_gap(
        "ربما الأداء غير مستقر",
        "أشعر أن استجابة الوكلاء قد تتباطأ أحيانًا تحت الضغط وهذا انطباع من الاستخدام اليومي فقط "
        "وليس ناتجًا عن أي قياس أو مخرج أداة فعلي، ولا يوجد اقتباس حرفي من أي فحص أعدته.",
        evidence_source="list_bixo_services",
        evidence_quote="أشعر أن استجابة الوكلاء قد تتباطأ أحيانًا تحت الضغط وهذا انطباع من الاستخدام اليومي.",
        locator="bixoheroai-agent-orchestrator.service",
        actor=cr.ROLE_PROPOSER,
    )
    assert opinion_id["status"] == cr.FINDING_PENDING, opinion_id
    # البلاغ نفسه مقبول للتحقق فقط؛ الرفض يقع عند تحقق BASILLIO.
    verdict = cr.verify_and_register_gap(opinion_id["id"], actor=cr.ROLE_SUPERVISOR)
    assert verdict["status"] == cr.FINDING_REJECTED
    assert "problems" in verdict
    ledger = cr._events()
    assert not any(str(e.get("id", "")).startswith("chg-") for e in ledger)


def test_verified_gap_becomes_request_in_niro_name_with_attribution(store):
    """الشرط 4: بطلب كافٍ — CR باسم NIRO ومسجَّل من BASILLIO بملاحظة تسجيل."""
    finding_id = _niro_gap(store)
    verdict = cr.verify_and_register_gap(finding_id, actor=cr.ROLE_SUPERVISOR)
    assert verdict["status"] == cr.FINDING_REGISTERED
    change_id = verdict["change_id"]
    cr2 = {e["id"]: e for e in cr._events() if e.get("id") == change_id}
    record = cr2[change_id]
    assert record["discoverer"] == cr.ROLE_PROPOSER
    assert record["registered_by"] == cr.ROLE_SUPERVISOR
    assert "سجّلها" in record["registration_note"]


def test_duplicate_open_gap_is_never_registered_twice(store):
    """الشرط 3: بلاغ مكرر لفجوة بطلب مفتوح يُرفض كنسخة مكررة بلا طلب جديد."""
    first = _niro_gap(store)
    registered = cr.verify_and_register_gap(first, actor=cr.ROLE_SUPERVISOR)
    assert registered["status"] == cr.FINDING_REGISTERED
    duplicate_finding = _niro_gap(store)
    verdict = cr.verify_and_register_gap(duplicate_finding, actor=cr.ROLE_SUPERVISOR)
    assert verdict["status"] == cr.FINDING_DUPLICATE
    assert verdict["existing_change_id"] == registered["change_id"]


def test_only_supervisor_can_register_gap(store):
    """الشرط 5: التحقيق والتسجيل من BASILLIO حصرًا؛ NIRO/VIRA/BIXO ممنوعون."""
    finding_id = _niro_gap(store)
    for actor in (cr.ROLE_PROPOSER, cr.ROLE_SECURITY, cr.ROLE_EXECUTOR):
        verdict = cr.verify_and_register_gap(finding_id, actor=actor)
        assert verdict["status"] in {"denied", "refused"}, actor
    assert cr.verify_and_register_gap(finding_id, actor=cr.ROLE_SUPERVISOR)["status"] == cr.FINDING_REGISTERED
