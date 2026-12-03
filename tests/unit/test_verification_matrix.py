"""اختبارات مصفوفة التحقق (منطق خالص): التصنيف، النطاق، المراجع المغاير، SKIP.

تثبت شروط المالك: المنفّذ لا يراجع نفسه (ضابط 7)، الاستعلام البسيط لا يُفحص
(ضابط 10)، والقرار المالي الحساس للمالك دائمًا (V2-2 بند 4).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app import verification_matrix as vm  # noqa: E402


# التصنيف الحتمي بلا LLM
def test_classification_by_agent_and_domain():
    assert vm.classify_task_kind("bixo", "coding", "اكتب دالة") == "coding"
    assert vm.classify_task_kind("fino", "fino", "راجع الفواتير") == "accounting"
    assert vm.classify_task_kind("sira", "sira", "ابحث") == "research"
    assert vm.classify_task_kind("diva", "content_design", "صورة") == "content_design"
    assert vm.classify_task_kind("basillio", "general", "ما هو تعريف القيد المحاسبي؟") == "accounting"


def test_executor_never_verifies_itself():
    # ضابط 7: لو كان المراجع الوحيد هو المنفّذ ⇒ لا مراجع (فارغ) ⇒ needs_human لاحقًا
    assert vm.verifier_for("coding", "bixo") == "vira"  # VIRA تراجع، BIXO ينفذ
    assert vm.verifier_for("coding", "vira") == ""  # VIRA لا تراجع عملها
    assert vm.verifier_for("accounting", "wavica") == ""  # الحكم حتمي بالكامل
    assert vm.verifier_for("marketing", "niro") == "basillio"


def test_simple_query_skips_with_reason():
    decision = vm.decide_scope("basillio", "general", "ما هو تعريف القيد؟")
    assert decision.scope == vm.SCOPE_SKIP
    assert decision.reason == "simple_text_query_no_checkable_trace"


def test_simple_query_with_executive_verb_is_not_skipped():
    # سؤال قصير لكنه يحمل فعلًا تنفيذيًا: التحويل المالي ⇒ حساس لا SKIP
    decision = vm.decide_scope("basillio", "general", "ما هو رصيدي؟ دفع الفاتورة 500")
    assert decision.scope == vm.SCOPE_FULL
    assert decision.sensitive_financial is True


def test_sensitive_financial_task_is_owner_only():
    decision = vm.decide_scope("fino", "fino", "رحّل القيود النهائية وسدد الفاتورة للبنك")
    assert decision.scope == vm.SCOPE_FULL
    assert decision.sensitive_financial is True
    assert not decision.verifier_agent  # لا إغلاق آلي أبدًا


def test_accounting_uses_deterministic_rules_not_llm():
    decision = vm.decide_scope("fino", "fino", "راجع قيود اليوم: مدين 500 دائن 500")
    assert decision.kind == "accounting"
    assert decision.scope == vm.SCOPE_FULL
    assert any(c.id == "arithmetic_deterministic" for c in decision.criteria)


def test_coding_with_internal_evidence_avoids_double_review():
    # لا تحقق مزدوج: مسار development_team يعتمد بأدلته الداخلية (AC-V2-9)
    decision = vm.decide_scope("bixo", "coding", "أضف دالة", internal_evidence_available=True)
    assert decision.scope == vm.SCOPE_FULL
    assert decision.internal_evidence is True
    assert decision.verifier_agent == ""  # لا مراجع LLM إضافي


def test_coding_without_internal_evidence_needs_independent_verifier():
    decision = vm.decide_scope("bixo", "coding", "أضف دالة")
    assert decision.scope == vm.SCOPE_FULL
    assert decision.verifier_agent == "vira"


def test_reduced_kinds_skip_until_owner_enables_llm_verifier():
    decision = vm.decide_scope("sira", "sira", "ابحث في الأسواق وقدم تقريرًا مفصلاً")
    assert decision.kind == "research"
    assert decision.scope == vm.SCOPE_SKIP
    assert decision.reason == "reduced_verification_not_enabled_phase3"
    enabled = vm.decide_scope("sira", "sira", "ابحث في الأسواق وقدم تقريرًا مفصلاً", reduced_llm_enabled=True)
    assert enabled.scope == vm.SCOPE_REDUCED
    assert enabled.verifier_agent == "vira"


def test_criteria_are_checkable_statements_not_opinions():
    for kind, criteria in {
        "coding": vm._CODING_CRITERIA,
        "accounting": vm._ACCOUNTING_CRITERIA,
    }.items():
        for criterion in criteria:
            assert criterion.id and criterion.text
            # كل معيار يصف دليلًا قابلًا للفحص، لا رأيًا
            assert any(word in criterion.text for word in ("فعلًا", "حتمي", "محفوظ", "مخرج"))
