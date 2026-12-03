"""مصفوفة التحقق المستقل — النص الملزم: وثيقة التحقق المستقل النسخة 2 (V2).

منطق خالص بلا LLM ولا قاعدة بيانات (يُستورد من basillio_runtime وdelegation_verification):

- C1 (V2-1): كل معيار قبول حاجب يحتاج دليلًا من نوع ``direct`` مرتبطًا بادعاء صريح؛
  دليل ``inference`` وحده لا يعتمد معيارًا حاجبًا أبدًا.
- C2 (V2-2): مهام FINO/الحسابات تُتحقق حتميًا بوحدة القواعد النقية قبل أي مراجع LLM،
  والقرار المالي الحساس للمالك دائمًا.
- المبدأ الأساسي (§2.1): المراجع لا يكون المنفّذ أبدًا؛ إن لم يوجد مراجع مغاير
  فالنوع يصبح ``needs_human`` لا تحقق ذاتي.
- الاستعلام البسيط (ضابط 10): لا تحقق مستقل ولا استدعاء مراجع — SKIP مسجَّل بسبب.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SCOPE_FULL = "full"
SCOPE_REDUCED = "reduced"
SCOPE_SKIP = "skip"

#: أنواع المهام التي تُغلق بحكم مراجع مغاير إلزامي (المصفوفة §2.2 عمود «مراجعة؟ كاملة»)
FULL_KINDS = frozenset({"coding", "accounting"})
#: أنواع «مخففة» — مراجع مغاير خفيف؛ في المرحلة 3 تُسجَّل SKIP مع سبب حتى يُفعّل مالك.
REDUCED_KINDS = frozenset({"research", "security", "trading", "marketing", "content_design"})

#: كلمات القرار المالي الحساس/المعاملة الخارجية (V2-2 بند 4) — لا إغلاق آلي أبدًا
SENSITIVE_FINANCIAL_TERMS = (
    "دفع", "سدد", "سداد", "تحويل", "إيداع", "سحب", "معاملة خارجية", "ترحيل نهائي",
    "ترحيل القيود", "رحّل", "رحل", "إقفال",
    "payment", "transfer", "withdraw", "deposit", "post to ledger", "settle",
)

_TASK_KIND_TERMS: dict[str, tuple[str, ...]] = {
    "coding": ("كود", "برمجة", "دالة", "اختبار", "pytest", "code", "bug", "تنفيذ", "ملف"),
    "accounting": ("محاسبة", "قيد", "قيود", "فاتورة", "فواتير", "ميزانية", "ميزان", "ضريبة", "invoice", "ledger", "journal"),
    "research": ("ابحث", "بحث", "مصادر", "دراسة", "research", "قارن"),
    "security": ("أمن", "ثغرة", "ثغرات", "security", "vulnerability", "cve"),
    "trading": ("تداول", "سهم", "أسهم", "بورصة", "stock", "trade", "egx"),
    "marketing": ("تسويق", "حملة", "إعلان", "marketing", "campaign"),
    "content_design": ("تصميم", "صورة", "فيديو", "محتوى", "capTION", "caption", "بوست", "graphic"),
}


@dataclass(frozen=True)
class Criterion:
    """معيار قبول قابل للفحص: معرّف ثابت + نص الادعاء المطلوب إثباته."""

    id: str
    text: str


@dataclass(frozen=True)
class ScopeDecision:
    scope: str  # full | reduced | skip
    kind: str
    reason: str
    sensitive_financial: bool = False
    criteria: tuple[Criterion, ...] = ()
    verifier_agent: str = ""  # فارغ = لا مراجع مغاير ⇒ needs_human عند الحاجة
    internal_evidence: bool = False  # أده النتيجة داخل مسار المنفّذ (development_team)


_CODING_CRITERIA = (
    Criterion("code_change_claims_verified", "التغيير المزعوم في الكود مُنفَّذ فعلًا بمسار ملف ودليل من مراجعة مستقلة"),
    Criterion("tests_ran_green", "اختبارات وحدة مُشغَّلة فعلًا ونتيجتها ناجحة، بمخرج أداة محفوظ"),
)
_ACCOUNTING_CRITERIA = (
    Criterion("arithmetic_deterministic", "التحقق الحتمي: توازن القيود/مجاميع الفواتير/الضريبة يحسبه كود خالص ولا يفشل أي قاعدة"),
)
_RESEARCH_CRITERIA = (
    Criterion("sources_documented", "كل معلومة جوهرية بمصدر موثق (رابط+تاريخ) بدرجة ثقة معلنة"),
)
_SECURITY_CRITERIA = (
    Criterion("finding_location_evidence", "كل ملاحظة أمنية بمسار ملف/سطر واختبار قبول مقترح"),
)
_MARKETING_CRITERIA = (
    Criterion("deliverable_is_plan", "المخرج خطة/تقويم منطقي ومختصر وليس وعودًا عامة"),
)
_CONTENT_CRITERIA = (
    Criterion("media_file_exists", "ملف الوسائط المزعوم موجود فعلًا بمسار صحيح"),
)
_TRADING_CRITERIA = (
    Criterion("numbers_sourced_no_execution", "الأرقام بمصدر معلن ولا يوجد أي أمر تنفيذ تداول"),
)

_KIND_CRITERIA: dict[str, tuple[Criterion, ...]] = {
    "coding": _CODING_CRITERIA,
    "accounting": _ACCOUNTING_CRITERIA,
    "research": _RESEARCH_CRITERIA,
    "security": _SECURITY_CRITERIA,
    "marketing": _MARKETING_CRITERIA,
    "content_design": _CONTENT_CRITERIA,
    "trading": _TRADING_CRITERIA,
}

#: مراجع مغاير لكل نوع (المنفّذ يُستبعد دائمًا في اختيار المراجع)
_VERIFIER_CANDIDATES: dict[str, tuple[str, ...]] = {
    "coding": ("vira",),  # VIRA تراجع، BIXO ينفذ — لا مراجعة ذاتية
    "accounting": (),  # FINO تحت WAVICA: الحكم حتمي بالكامل (V2-2)، لا مراجع LLM
    "research": ("vira",),
    "security": ("vira",),  # VIRA هي المنفذة ⇒ يستبعدها الاختيار ويصبح needs_human
    "trading": ("sira",),
    "marketing": ("basillio",),  # BASILLIO خارجي عن المنفّذ
    "content_design": ("basillio",),
}

_SIMPLE_QUERY_PATTERNS = re.compile(
    r"^(ما|من|متى|أين|كيف|لماذا|هل|اشرح|عرّف|عرف|وضّح|وضح|سمِّ|سمي|ما هو|ما هي)\b|^what |^who |^when |^why |^how |^explain |^is |^are ",
    re.IGNORECASE,
)
#: أفعال تنفيذية تجعل الطلب مهمة حاجبة وإن صيغ كسؤال
_EXECUTIVE_VERBS = (
    "اكتب", "نفّذ", "انفذ", "سجّل", "سجل", "احسب", "أنشئ", "انشئ", "راجع", "دفع", "سدد",
    "رحّل", "رحل", "حدّث", "حدث", "عدّل", "عدل", "أضف", "اضف", "ابحث", "قدّم", "قدم",
    "ارسل", "أرسل", "احذف", "امسح", "طبّق", "طبق", "implement", "create", "delete", "run",
)


def classify_task_kind(agent_id: str, domain: str, task: str) -> str:
    """تصنيف حتمي لنوع المهمة من (الوكيل، المجال، نص المهمة) — بلا LLM."""
    text = f"{task} {domain}".casefold()
    if agent_id == "bixo":
        return "coding"
    if agent_id in {"fino", "wavica"} or "accounting" in domain:
        return "accounting"
    if agent_id == "sira" or "sira" in domain or "research" in domain:
        return "research"
    if agent_id == "vira" or "vira" in domain:
        return "security"
    if agent_id == "tiro" or "trading" in domain:
        return "trading"
    if agent_id == "niro" or "marketing" in domain or "sales" in domain or "niro" in domain:
        return "marketing"
    if agent_id == "diva" or "content_design" in domain:
        return "content_design"
    for kind, terms in _TASK_KIND_TERMS.items():
        if any(term.casefold() in text for term in terms):
            return kind
    return "simple_query"


def contains_sensitive_financial_terms(task: str, answer: str = "") -> bool:
    """V2-2 بند 4: قرار مالي حساس/معاملة خارجية ⇒ needs_human دائمًا."""
    text = f"{task}\n{answer}".casefold()
    return any(term.casefold() in text for term in SENSITIVE_FINANCIAL_TERMS)


def looks_like_simple_query(task: str) -> bool:
    """ضابط 10: استعلام نصي بلا أثر قابل للفحص لا يُفحص مستقلًا.

    صيغة سؤال وحدها لا تكفي: أي فعل تنفيذي (اكتب/سجّل/سدد…) يجعل الطلب مهمة
    حاجبة وإن بدأ بكلمة استفهام.
    """
    stripped = (task or "").strip()
    if not stripped:
        return True
    if any(verb in stripped.casefold() for verb in _EXECUTIVE_VERBS):
        return False
    if len(stripped) <= 160 and _SIMPLE_QUERY_PATTERNS.match(stripped):
        return True
    return False


def verifier_for(kind: str, executor_agent: str) -> str:
    """اختيار مراجع مغاير حتميًا: المنفّذ لا يراجع نفسه أبدًا (ضابط 7)."""
    for candidate in _VERIFIER_CANDIDATES.get(kind, ()):
        if candidate != executor_agent:
            return candidate
    return ""


def decide_scope(
    agent_id: str,
    domain: str,
    task: str,
    *,
    output_answer: str = "",
    internal_evidence_available: bool = False,
    reduced_llm_enabled: bool = False,
) -> ScopeDecision:
    """قرار نطاق التحقق لتفويض منفّذ — حتمي بالكود (المصفوفة §2.2 + القاعدة أسفلها).

    القاعدة: SKIP فقط إذا (أ) استعلام بسيط بلا أثر، أو (ب) النتيجة لا تدّعي
    تغييرًا قابلًا للفحص ولا تحتوي أثر أداة. غير ذلك تُطبق المصفوفة.
    """
    kind = classify_task_kind(agent_id, domain, task)
    sensitive = contains_sensitive_financial_terms(task, output_answer)

    # مهمة حاجبة بقرار مالي حساس/معاملة خارجية: لا إغلاق آلي أبدًا (V2-2 بند 4)
    # — تسبق فحص الاستعلام البسيط لأن «ما هو رصيدي؟ دفع الفاتورة» ليست سؤالًا.
    if sensitive:
        criteria = _KIND_CRITERIA.get(kind, ())
        return ScopeDecision(SCOPE_FULL, kind, "sensitive_financial_owner_only", True, criteria)

    # الاستعلام البسيط: بلا معيار عامل ولا استدعاء مراجع (ضابط 10)
    if kind == "simple_query" or looks_like_simple_query(task):
        return ScopeDecision(SCOPE_SKIP, kind, "simple_text_query_no_checkable_trace", False)

    if kind in FULL_KINDS:
        if kind == "coding":
            # لا تحقق مزدوج (AC-V2-9): مسار development_team يحمل مراجعته المستقلة
            # الداخلية بأدلة؛ تُخزَّن كأدلة direct بمرجع دون مراجع LLM إضافي.
            if agent_id == "bixo" and internal_evidence_available:
                return ScopeDecision(
                    SCOPE_FULL, kind, "development_team_internal_evidence", False,
                    _CODING_CRITERIA, internal_evidence=True,
                )
            # تنفيذ برمجي خارج مسار الفريق: مراجع مغاير إلزامي
            verifier = verifier_for(kind, agent_id)
            if not verifier:
                return ScopeDecision(SCOPE_FULL, kind, "no_independent_verifier_needs_human", False, _CODING_CRITERIA)
            return ScopeDecision(SCOPE_FULL, kind, "independent_verifier", False, _CODING_CRITERIA, verifier)
        # accounting: التحقق الحتمي هو الحَكم (V2-2) — المراجع المغاير للصياغة فقط
        criteria = _ACCOUNTING_CRITERIA
        if not internal_evidence_available:
            return ScopeDecision(SCOPE_FULL, kind, "deterministic_rules_only", sensitive, criteria)
        return ScopeDecision(SCOPE_FULL, kind, "deterministic_rules_with_internal_evidence", sensitive, criteria,
                             internal_evidence=True)

    if kind in REDUCED_KINDS:
        criteria = _KIND_CRITERIA.get(kind, ())
        if not reduced_llm_enabled:
            return ScopeDecision(SCOPE_SKIP, kind, "reduced_verification_not_enabled_phase3", False, criteria)
        verifier = verifier_for(kind, agent_id)
        if not verifier:
            return ScopeDecision(SCOPE_REDUCED, kind, "no_independent_verifier_needs_human", False, criteria)
        return ScopeDecision(SCOPE_REDUCED, kind, "independent_verifier_reduced", False, criteria, verifier)

    # نتيجة عامة غير مصنفة ذات أثر محتمل: خفيفة — تسجيل SKIP بسبب صريح
    return ScopeDecision(SCOPE_SKIP, kind, "unclassified_generic_result", False)
