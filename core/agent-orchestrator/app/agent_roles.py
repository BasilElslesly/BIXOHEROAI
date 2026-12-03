"""توزيع مسؤوليات الوكلاء المعتمد من المالك (قرار 2026-11-30).

مصدر واحد للحقيقة: سجل الوكلاء، تعليمات النظام، توجيه المهام، وسطح التشغيل
تقرأ جميعها من هذا الملف. القاعدة الحاكمة:

- VIRA: الهندسة والأمن ومراجعة الكود (لا كتابة ملفات التنفيذ — الكاتب الواحد BIXO).
- BIXO: البرمجة والتنفيذ الفعلي والأتمتة البرمجية وتكامل مكونات النظام.
- NIRO: النمو والتسويق وتشغيل قنوات التسويق والحملات وخدمة العملاء.
- SIRA: البحث الخارجي والتحقق، بما فيه البحث التقني ودراسة الأدوات والمشروعات.
- WAVICA: الاستشارات المالية والمحاسبية ومراجعة مخرجات FINO.
- FINO: نظام محاسبي تنفيذي تابع لـWAVICA، وليس وكيلًا مستقلًا ولا يُفوَّض مباشرة.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RoleSpec:
    agent_id: str
    title: str
    kind: str
    domains: tuple[str, ...]
    responsibilities: tuple[str, ...]
    forbidden: tuple[str, ...]
    delegable: bool = True
    system_only: bool = False


OWNER_ROLE_DECISION = "2026-11-30"

ROLES: dict[str, RoleSpec] = {
    "basillio": RoleSpec(
        "basillio", "BASILLIO", "supervisor",
        ("general", "communications", "project_management"),
        (
            "المنسق المركزي ومتحكم تنفيذ المهام وتوزيعها",
            "إدارة الأولويات والموافقات وتجميع النتائج",
            "الحفاظ على سلطة المالك وعدم تجاوز قراراته",
        ),
        (
            "تنفيذ تغييرات الكود بنفسه بدلًا من BIXO",
            "منح نفسه صلاحيات مالك أو إنشاء مالك بديل",
            "اعتماد نتيجة وكيل دون دليل أو تحقق مستقل",
        ),
    ),
    "bixo": RoleSpec(
        "bixo", "BIXO", "executor",
        ("coding", "software_maintenance", "backend", "backend_development",
         "automation", "workflow_engineering", "integrations", "system_integration"),
        (
            "المنفذ الفعلي الوحيد للتغييرات البرمجية داخل النظام",
            "تطبيق التصحيحات المعتمدة وتشغيل الاختبارات وإرفاق الأدلة",
            "إدارة الملفات والأوامر ضمن نطاق المشروع المعتمد",
        ),
        (
            "اعتماد تغييره دون مراجعة VIRA المستقلة",
            "تعديل المصادقة أو صلاحيات المالك من تلقاء نفسه",
            "تنفيذ أوامر مدمّرة دون تصريح المالك",
        ),
    ),
    "vira": RoleSpec(
        "vira", "VIRA", "engineering_security",
        (
            "vira", "security", "appsec", "secure_code_review", "hardening",
            "system_design",
        ),
        (
            "هندسة النظام والبنية المعمارية وتصميم الحلول",
            "مراجعة الكود وجودة الاختبارات قبل الاعتماد",
            "الأمن السيبراني ومراجعة المصادقة والجلسات والصلاحيات",
            "اكتشاف الثغرات ومخاطر التصعيد ومراجعة التكاملات",
            "إقرار جاهزية التغيير — والتنفيذ يبقى لـBIXO (كاتب واحد لكل ملف)",
        ),
        (
            "التسويق أو الحملات أو المحتوى التجاري",
            "اعتماد أمني بلا دليل أو اختبار مستقل",
            "مجاراة وكيل آخر في مراجعة تغييره لنفسه",
        ),
    ),
    "niro": RoleSpec(
        "niro", "NIRO", "growth_marketing",
        (
            "niro", "marketing", "sales", "ecommerce", "business_management",
            "social_media_management", "campaign_management",
            "marketing_project_management",
        ),
        (
            "استراتيجيات النمو وتطوير الأعمال والتسويق الرقمي والتجارة الإلكترونية",
            "إدارة حسابات التواصل والحملات الإعلانية والتقويم والنشر",
            "أتمتة العمليات التسويقية: فرز الرسائل والتعليقات والردود والمتابعة وخدمة العملاء وفق قوالب وموافقات معتمدة",
            "تحليل الجمهور والمنافسين وتحسين التحويل والمبيعات واكتساب العملاء والاحتفاظ بهم",
            "تحديد متطلبات الأتمتة وتسليم الربط البرمجي والتنفيذ الفعلي إلى BIXO",
        ),
        (
            "مراجعة الكود أو هندسة النظام أو الحماية",
            "اعتماد تغييرات تقنية أو منح موافقة أمنية",
        ),
    ),
    "wavica": RoleSpec(
        "wavica", "WAVICA", "finance",
        ("accounting", "accounting_systems", "accounting_automation", "fino"),
        (
            "الاستشارات المالية والمحاسبية والسياسات المحاسبية",
            "القواعد المحاسبية الحتمية ومراجعة القيود والأرصدة والتقارير",
            "المعالجات الضريبية وفق القواعد المعتمدة ومراجعة التسويات",
            "مراجعة مخرجات نظام FINO واكتشاف الأخطاء والتعارضات",
        ),
        (
            "اعتماد نتيجة محاسبية باجتهاد LLM يخالف القاعدة الحتمية",
            "كتابة قيد غير متوازن أو تعديل قيد مرحّل",
            "التسويق أو تطوير الكود",
        ),
    ),
    "sira": RoleSpec(
        "sira", "SIRA", "research",
        (
            "research", "technical_research", "technical_learning", "tool_research",
            "analytics", "knowledge", "learning", "fact_check",
            "security_research", "cybersecurity_research", "sira",
        ),
        ("البحث الخارجي والتحقق من المصادر والتغذية المعرفية",
         "البحث التقني: دراسة الأدوات والمكتبات والمشروعات مفتوحة المصدر وواجهات API/MCP والتوثيق والتوافق والتراخيص والأمان",
         "تسليم نتائج البحث والتوصيات ومواصفات التنفيذ إلى BIXO دون تنفيذ تغييرات النظام"),
        ("تنفيذ تغييرات برمجية أو اعتماد أمني",),
    ),
    "tiro": RoleSpec(
        "tiro", "TIRO", "trading",
        ("trading", "market_intelligence", "market_data"),
        ("التداول وتحليل الأسواق والاستراتيجيات المالية والتداول التجريبي أولًا",),
        ("التداول الحقيقي بلا موافقة صريحة",),
    ),
    "diva": RoleSpec(
        "diva", "DIVA", "creative",
        ("content_design", "frontend_creative", "creative_production"),
        ("إنتاج الصور والفيديو والمحتوى الإبداعي للمستخدم الثانوي والواجهة",),
        ("تعديل إعدادات الأمان أو الملفات أو طرفية عامة",),
    ),
    "fino": RoleSpec(
        "fino", "FINO", "accounting_system",
        (),
        ("نظام المحاسبة التنفيذي: القيود، الأستاذ، الميزان، التقارير، المخزون والضريبة",),
        ("العمل كوكيل مستقل أو استقبال تفويض مباشر خارج WAVICA",),
        delegable=False,
        system_only=True,
    ),
}


def get_role(agent_id: str) -> RoleSpec:
    key = str(agent_id or "").strip().lower()
    if key not in ROLES:
        raise KeyError(f"unknown_agent:{key or '<empty>'}")
    return ROLES[key]


def delegable_agent_ids() -> tuple[str, ...]:
    return tuple(agent_id for agent_id, role in ROLES.items() if role.delegable)


def owner_of(domain: str) -> str | None:
    key = str(domain or "").strip().lower()
    for agent_id, role in ROLES.items():
        if key in role.domains:
            return agent_id
    return None


def domain_owner_map() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for agent_id, role in ROLES.items():
        for domain in role.domains:
            if domain in mapping:
                raise ValueError(f"domain_owned_twice:{domain}")
            mapping[domain] = agent_id
    return mapping


def role_summary() -> list[dict[str, object]]:
    return [
        {
            "agent_id": role.agent_id,
            "title": role.title,
            "kind": role.kind,
            "domains": list(role.domains),
            "responsibilities": list(role.responsibilities),
            "forbidden": list(role.forbidden),
            "delegable": role.delegable,
            "system_only": role.system_only,
        }
        for role in ROLES.values()
    ]


def validate_distribution(domains: tuple[str, ...] | None = None) -> list[str]:
    """يرجع قائمة أخطاء التوزيع (فارغة = متسق). لا يعدّل أي حالة."""
    errors: list[str] = []
    seen: dict[str, str] = {}
    for agent_id, role in ROLES.items():
        if role.agent_id != agent_id:
            errors.append(f"agent_id_mismatch:{agent_id}")
        for domain in role.domains:
            if domain in seen:
                errors.append(f"domain_owned_twice:{domain}:{seen[domain]}:{agent_id}")
            seen[domain] = agent_id
    if domains is not None:
        missing = sorted(set(domains) - set(seen))
        extra = sorted(set(seen) - set(domains))
        errors.extend(f"domain_unowned:{d}" for d in missing)
        errors.extend(f"domain_unknown:{d}" for d in extra)
    return errors

