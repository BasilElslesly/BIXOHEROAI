"""كشف الطلب المركب (A) — التصنيف الحتمي أولًا وLLM للمبهم فقط (معتمد من المالك).

القواعد (وثيقة A/B/C/D §A):
- الطلب البسيط لا يُقسَّم إطلاقًا: صفر خطط، مسار التفويض الحالي كما هو.
- المركب = مجالان مختلفان على الأقل أو تعداد صريح بفعلي تنفيذ مستقلين.
- التبعيات من الروابط التسلسلية («ثم/بعد/بناءً على») — وإلا فالمهام مستقلة.
- LLM فقط للحالات المبهمة، وممارُسه مُمرَّر (لا استدعاء صامت)؛ بلا مُمرِّر
  المبهم يُعامل بسيطًا مع سبب مسجَّل — لا تخمين.
- إنشاء الخطة هنا فقط (بوابة anti-over-splitting): أقل من مهمتين ⇒ رفض.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

logger = logging.getLogger("bixo.composite_detector")

#: مجالات المرشحين وكلماتهم (بالعربية والمصرية والإنجليزية)
DOMAIN_TERMS: dict[str, tuple[str, ...]] = {
    "coding": ("كود", "برمجة", "دالة", "اختبار", "سكربت", "تطبيق", "باج", "إصلاح", "ملف", "code", "bug", "script", "test"),
    "accounting": ("محاسبة", "قيد", "قيود", "فاتورة", "فواتير", "ميزانية", "ضريبة", "رصيد", "مدين", "دائن", "invoice", "ledger", "vat"),
    "research": ("بحث", "مصادر", "دراسة", "قارن", "تحليل معلومات", "research", "study", "sources"),
    "security": ("أمن", "ثغرة", "ثغرات", "اختراق", "حماية", "security", "vulnerability", "pentest"),
    "trading": ("تداول", "سهم", "أسهم", "بورصة", "سعر", "أسعار", "محفظة", "stock", "trade", "portfolio"),
    "marketing": ("تسويق", "حملة", "إعلان", "منشور", "جمهور", "marketing", "campaign", "ad", "post"),
    "content_design": ("تصميم", "صورة", "فيديو", "صوت", "شعار", "لوجو", "caption", "تصميمي"),
    "automation": ("أتمتة", "أتوماتيك", "جدولة", "تكامل", "api", "automation", "schedule", "integration"),
    "analytics": ("تحليل", "إحصاء", "لوحة", "تقرير أداء", "analytics", "dashboard"),
}

#: روابط تسلسلية تعني اعتمادية (الأول قبل الثاني)
SEQUENCE_MARKERS = ("ثم", "وبعد", "بعد ذلك", "من ثم", "بناءً على", "بعدما", "then", "after that")
#: معرجات تعداد صريحة
ENUM_MARKERS = re.compile(
    r"(?:^|\n)\s*(?:1[\).\-]|[٠-٩][\).\-]|أولًا|أولا|ثانيًا|ثانيا|ثالثًا|ثالثا|رابعًا|رابعا)",
    re.MULTILINE,
)
_SPLIT_RE = re.compile(
    r"(?:^|\n|\.\s+|\؟\s*|\?\s*|\!\s*|؛\s*|،\s*|\s+ثم\s+|\s+وبعد\s+|\s+من ثم\s+|\s+وأيضًا\s+|\s+وأيضا\s+|\s+وكذلك\s+|\s+بالإضافة إلى\s+)",
)

#: أفعال تنفيذية دالة على ناتج (تستخدم لرفض تقسيم الهمس النصي)
ACTION_TERMS = ("اكتب", "أنشئ", "أنشء", "صمم", "سجّل", "سجل", "عدّل", "عدل", "حلّل", "حلل",
                "ابحث", "قارن", "احسب", "رتّب", "خطّط", "خطط", "نفّذ", "نفذ", "راجع", "ثبّت",
                "build", "write", "create", "design", "analyze", "compare")

MIN_SEGMENT_CHARS = 12


@dataclass
class SubtaskDraft:
    seq: int
    title: str
    domain: str
    description: str
    depends_on_seq: list[int] = field(default_factory=list)


@dataclass
class CompositeDecision:
    composite: bool
    reason: str
    domains: list[str] = field(default_factory=list)
    subtasks: list[SubtaskDraft] = field(default_factory=list)
    ambiguous: bool = False


def _domain_of(text: str) -> str | None:
    low = text.casefold()
    best: tuple[int, str] | None = None
    for domain, terms in DOMAIN_TERMS.items():
        hits = sum(1 for t in terms if t in low)
        if hits and (best is None or hits > best[0]):
            best = (hits, domain)
    return best[1] if best else None


def _has_action(text: str) -> bool:
    low = text.casefold()
    return any(t in low for t in ACTION_TERMS)


def _depends_on_previous(segment: str, previous_domain: str | None) -> bool:
    low = segment.casefold()
    return any(marker in low for marker in SEQUENCE_MARKERS)


def detect(owner_request: str, *, llm_classifier: Callable[[str], Awaitable[dict]] | None = None) -> CompositeDecision:
    """تصنيف حتمي: بسيط لا يُقسَّم؛ مركب يُقسَّم لمهام بتبعياتها. LLM للمبهم فقط."""
    request = (owner_request or "").strip()
    if not request:
        return CompositeDecision(False, "empty_request")

    segments = [s.strip() for s in _SPLIT_RE.split(request) if len(s.strip()) >= MIN_SEGMENT_CHARS]
    actionable = [s for s in segments if _has_action(s)]

    if ENUM_MARKERS.search(request):
        # تعداد صريح: كل بند فعل تنفيذي ⇒ مركب مهما تشابهت المجالات
        pass
    elif len(segments) < 2 or len(actionable) < 2:
        return CompositeDecision(False, "single_deliverable_no_split")

    domains: list[str] = []
    subtasks: list[SubtaskDraft] = []
    previous_seq_with_domain: int | None = None
    seq = 0
    for segment in actionable[:8]:  # سقف التقسيم الحتمي — ما فوقه مبهم للـLLM
        seq += 1
        domain = _domain_of(segment)
        if domain is None:
            domain = "general"
        depends: list[int] = []
        if previous_seq_with_domain is not None and _depends_on_previous(segment, None):
            depends = [previous_seq_with_domain]
        title = segment.split("\n")[0][:120]
        subtasks.append(SubtaskDraft(seq=seq, title=title, domain=domain,
                                     description=segment[:1000], depends_on_seq=depends))
        domains.append(domain)
        previous_seq_with_domain = seq

    distinct = set(domains) - {"general"}
    explicit_enum = bool(ENUM_MARKERS.search(request))
    if len(distinct) >= 2 or (explicit_enum and len(subtasks) >= 2):
        return CompositeDecision(True, "multi_domain_or_enumerated_deliverables",
                                 domains=domains, subtasks=subtasks)

    # طلب بمهمة واحدة فعلية رغم تعدد الجمل: بسيط — لا تقسيم لمجرد إنشاء خطة
    if len(subtasks) <= 1:
        return CompositeDecision(False, "single_deliverable_no_split")

    ambiguous = len(distinct) < 2 and not explicit_enum
    if ambiguous:
        if llm_classifier is None:
            logger.info("composite detection ambiguous; treated simple (no llm classifier): %s",
                        request[:80])
            return CompositeDecision(False, "ambiguous_treated_simple_no_llm_fallback",
                                     ambiguous=True)
        # لا قرار صامت: نتيجة الـLLM تُسجَّل مع سببها (تُحقَّن من الطبقة الأعلى)
        return CompositeDecision(False, "ambiguous_needs_llm_classifier", ambiguous=True)
    return CompositeDecision(False, "single_domain_repeated_verb")


async def create_plan_for_request(
    thread_id: str,
    owner_request: str,
    *,
    llm_classifier: Callable[[str], Awaitable[dict]] | None = None,
    taskplan_enabled: bool = False,
) -> dict[str, Any]:
    """بوابة إنشاء الخطة من الطلب (تكامل مع TaskPlan+DAG) — بلا كشف لا خطة.

    يعيد {"created": False, ...} للطلبات البسيطة (مسار التفويض الحالي دون تغيير)،
    ويرفض خطة أقل من مهمتين (anti-over-splitting / AC-R8).
    """
    if not taskplan_enabled:
        return {"created": False, "reason": "taskplan_disabled"}
    decision = detect(owner_request, llm_classifier=llm_classifier)
    if not decision.composite:
        return {"created": False, "reason": decision.reason,
                "ambiguous": decision.ambiguous, "domains": decision.domains}
    from app import basillio_planner as planner
    specs = []
    for draft in decision.subtasks:
        agent_id = _agent_for_domain(draft.domain)
        specs.append(planner.TaskSpec(
            seq=draft.seq, title=draft.title, agent_id=agent_id, domain=draft.domain,
            description=draft.description, depends_on_seq=draft.depends_on_seq,
        ))
    if len(specs) < 2:
        # AC-R8: منع خطة المهمة الواحدة — الطلب البسيط يبقى على مساره
        return {"created": False, "reason": "single_task_plan"}
    result = await planner.create_plan(
        thread_id, owner_request,
        title=owner_request.strip()[:120] or "خطة مالك",
        tasks=specs, actor="basillio",
        description=json.dumps({"detection_reason": decision.reason,
                                "domains": decision.domains}, ensure_ascii=False),
    )
    return {"created": True, "detection": decision.reason, "domains": decision.domains,
            **result}


def _agent_for_domain(domain: str) -> str:
    """مطابقة مجال المرشّح للوكيل المالك له (بلا سقوط صامت)."""
    mapping = {
        "coding": "bixo", "accounting": "wavica", "research": "sira", "analytics": "sira",
        "security": "vira", "trading": "tiro", "marketing": "niro",
        "content_design": "diva", "automation": "bixo",
    }
    if domain in mapping:
        return mapping[domain]
    from app.agent_registry import resolve_agent_for_domain
    agent_id, status = resolve_agent_for_domain(domain)
    if status == "assigned_specialist":
        return agent_id
    raise ValueError(f"unrouted_domain:{domain}")
