"""Project Knowledge Profiles: each project is fed by its own sources.

The owner ruled that memory feeding must be per project, because the sources
that matter differ per project, plus a shared general layer for knowledge
that helps every project.

This module declares those profiles and says, honestly, which sources exist
today and which are still declared gaps. A gap is never estimated: it stays
declared until a real source is found.

Profiles are data, not code paths: each source names a *kind* that the
ingester knows how to read. Adding a source later means adding one kind and
one line, not rewriting the pipeline.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: Source kinds the ingester can actually read today.
KNOWN_SOURCE_KINDS = (
    "sessions",          # the conversation history (episodic)
    "sira_findings",     # SIRA's verified findings (semantic)
    "decision_log",      # the ADR log (semantic, per ADR entry)
    "change_requests",   # the change/gap registry (episodic)
    "reference_data",    # the repo-resident reference corpora (semantic)
    "market_dataset",    # SIRA's market snapshot rows (semantic)
)


@dataclass
class SourceSpec:
    """One knowledge source of a project."""

    kind: str
    label: str
    available: bool = True
    detail: str = ""
    domains: tuple[str, ...] = ()          # for sira_findings
    paths: tuple[str, ...] = ()            # for file-based kinds
    limit: int = 40

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "label": self.label,
            "available": self.available,
            "detail": self.detail,
            "domains": list(self.domains),
            "paths": list(self.paths),
            "limit": self.limit,
        }


@dataclass
class ProjectProfile:
    """The knowledge sources of one project."""

    key: str
    title: str
    owner_agent: str
    description: str = ""
    # The words that decide which past sessions belong to this project.
    # Without it every project would inherit whichever sessions were most recent.
    session_query: str = ""
    sources: list[SourceSpec] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)

    def available_sources(self) -> list[SourceSpec]:
        return [source for source in self.sources if source.available]

    def missing_sources(self) -> list[SourceSpec]:
        return [source for source in self.sources if not source.available]

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "owner_agent": self.owner_agent,
            "description": self.description,
            "session_query": self.session_query,
            "sources": [source.as_dict() for source in self.sources],
            "gaps": list(self.gaps),
        }


# --------------------------------------------------------------------------- #
# The profiles
# --------------------------------------------------------------------------- #
PROJECT_PROFILES: dict[str, ProjectProfile] = {
    "trading": ProjectProfile(
        key="trading",
        session_query="التداول والسوق والاقتصاد والنقد وأسهم trading market economic analysis",
        title="التداول وتحليل السوق",
        owner_agent="tiro",
        description=(
            "جلسات التداول، بيانات السوق، نتائج الصفقات، والتحليلات التقنية "
            "التي رجعت إليها فعلًا."
        ),
        sources=[
            SourceSpec("sessions", "جلسات التداول السابقة", limit=25),
            SourceSpec(
                "sira_findings",
                "نتائج البحث في الاقتصاد والسوق",
                domains=(
                    "egypt_economy", "egypt_economy_ar", "egypt_markets",
                    "egypt_macro", "egypt_energy", "egypt_logistics", "market",
                    "trading", "official_central_banks", "official_monetary_policy",
                    "official_ecb", "official_energy",
                ),
                limit=60,
            ),
            SourceSpec(
                "market_dataset",
                "صفوف لقطة السوق (أسعار موثّقة بوقتها)",
                available=False,
                detail="لا يُخزّن أسعار السوق في جدول داخلي (يُلقط تلتقيط عند التقاط)",
            ),
        ],
        gaps=[
            "لا يوجد سجل صفقات (trade journal) مملوء بعد — الحقول معرّفة في مهارة TIRO فقط.",
            "كتب التحليل الفني غير مرفوعة كمصدر مرجعي بعد.",
            "إفصاحات الشركات (نموذج ٢٩) غير موصولة بمصدر مباشر.",
        ],
    ),
    "accounting": ProjectProfile(
        key="accounting",
        session_query="المحاسبة والقوائم المالية والفواتير والمخزون accounting invoice financial",
        title="FINO والمحاسبة",
        owner_agent="fino",
        description="نتائج الفحص المحاسبي، المعايير، وسجل الأخطاء في القوائم.",
        sources=[
            SourceSpec("sessions", "جلسات المراجعة المحاسبية", limit=20),
            SourceSpec(
                "bixo_memories",
                "معرفات FINO المؤكدت في المرايذة (مخافظ المعرفة)",
                limit=80,
            ),
            SourceSpec("reference_data", "مراجع المعايير المحاسبية المرفوعة", limit=20),
        ],
        gaps=[
            "الفواتير والمخزون والقيود live inside FINO: تحتاج موصل قراءة خاص بـFINO.",
            "المعايير المحاسبية (IAS/IFRS) لم تُرفع كمصدر مرجعي بعد.",
        ],
    ),
    "marketing": ProjectProfile(
        key="marketing",
        session_query="التسويق والحملات والعملاء marketing campaign growth",
        title="التسويق والحملات",
        owner_agent="niro",
        description="الحملات ونتائجها ودراسات العملاء والمحتوى والتواصل مع العملاء.",
        sources=[
            SourceSpec("sessions", "جلسات التسويق", limit=15),
            SourceSpec(
                "sira_findings",
                "نتائج البحث التجاري",
                domains=("business_ar", "ai_business", "egypt_startups_ar"),
                limit=40,
            ),
        ],
        gaps=[
            "لا يوجد مصدر لبيانات الحملات Ad insights (‏cost, ROAS, CTR) بعد.",
            "دراسات العملاء غير مجمّعة في مصدر واحد.",
            "أداء المحتوى لا يُقاس من مصدر داخل النظام بعد.",
        ],
    ),
    "software": ProjectProfile(
        key="software",
        session_query="البرمجة والتطوير والأخطاء والاختبارات code software fix",
        title="BIXO HERO AI (الكود والتطوير)",
        owner_agent="bixo",
        description=(
            "الكود والتوثيق وقرارات التصميم وسجل الأخطاء ونتائج الاختبارات — "
            "المصدر الذي يجعل النظام يتطور."
        ),
        sources=[
            SourceSpec("sessions", "جلسات التطوير والمراجعة", limit=30),
            SourceSpec(
                "sira_findings",
                "نتائج البحث التقني في الذكاء الاصطناعي",
                domains=("technology_ai", "technology_ai_ar", "ai_research", "official_ai_labs"),
                limit=50,
            ),
            SourceSpec(
                "decision_log",
                "سجل القرارات (ADR) — كل قرار وأسبابه",
                paths=(".project/memory/decisions/DECISION_LOG.md",),
                limit=60,
            ),
            SourceSpec(
                "change_requests",
                "سجل طلبات التطوير وفجوات النظام",
                paths=("var/change_requests/requests.jsonl",),
                limit=40,
            ),
        ],
        gaps=[
            "نتائج الاختبارات لا تُسحب كمصدر تلقائي بعد (لا يوجد مُشغّل نتائج محفوظ).",
            "أخطاء الإنتاج (logs) ليست داخل المستودع ولا تُقرأ تلقائيًا.",
        ],
    ),
    "content": ProjectProfile(
        key="content",
        session_query="المحتوى والمقالات والنشر content writing publish",
        title="صناعة المحتوى",
        owner_agent="diva",
        description="أبحاث الجمهور، اتجاهات المنصات، الأصول الإبداعية، وأداء المحتوى.",
        sources=[
            SourceSpec("sessions", "جلسات المحتوى", limit=15),
            SourceSpec(
                "sira_findings",
                "نتائج البحث في تفاعل الجمهور والتقنية",
                domains=("business_ar", "technology_ai_ar", "ai_business"),
                limit=30,
            ),
        ],
        gaps=[
            "أبحاث الجمهور لا تملك مصدرًا داخليًا بعد.",
            "اتجاهات المنصات تحتاج موصل بيانات خارجي (مثل Khorasan/Anthropic trend) غير مربوط.",
            "أداء المحتوى (المشاهدات/التفاعل) غير مقاس من مصدر داخل النظام.",
        ],
    ),
}

#: The shared layer: knowledge that helps every project.
GENERAL_PROFILE = ProjectProfile(
    key="general",
    title="المعرفة العامة المشتركة",
    owner_agent="sira",
    description=(
        "المعرفة التي تفيد كل المشروعات: الاقتصاد الكلي، الذكاء الاصطناعي، "
        "والمنهجيات العامة للتحقق."
    ),
    sources=[
        SourceSpec(
            "sira_findings",
            "نتائج البحث العامة والمعتمدة",
            domains=(
                "egypt_economy", "egypt_macro", "egypt_economy_ar", "global_impact",
                "regional_impact", "ai_evaluation", "ai_arabic", "ai_context_memory",
                "official_global_health", "official_un_goals", "ai_tools_learning",
            ),
            limit=60,
        ),
        SourceSpec("reference_data", "المراجع المرفوعة داخل المستودع", limit=20),
    ],
    gaps=["مراجع الاقتصاد الكلي الرسمية (IMF/World Bank) لم تُرفع كمصدر قابل للقراءة بعد."],
)


def profile(key: str) -> ProjectProfile | None:
    if key == "general":
        return GENERAL_PROFILE
    return PROJECT_PROFILES.get(key)


def all_profiles() -> list[ProjectProfile]:
    return list(PROJECT_PROFILES.values()) + [GENERAL_PROFILE]


def profile_report() -> dict[str, Any]:
    """What each project is fed by, and what is still missing."""
    report: dict[str, Any] = {}
    for item in all_profiles():
        report[item.key] = {
            "title": item.title,
            "owner_agent": item.owner_agent,
            "available": [source.label for source in item.available_sources()],
            "missing": [source.label for source in item.missing_sources()],
            "gaps": list(item.gaps),
        }
    return report
