"""مصنّف نطاق المهمة: مستخرج من `app.agents` لقطع دورة استيراد حقيقية.

الدورة كانت: `agents → basillio_runtime → approval_policy → agents` لأن
سياسة الموافقة تحتاج تصنيف نطاق الرسالة. تصنيف النطاق منطق خالص بلا
تبعية للوكلاء، فصار في وحدة مستقلة يستوردها الطرفان.
"""

from __future__ import annotations

import re

from app.schemas import AgentDomain

DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    # These are task signals, not agent-name triggers. An explicitly addressed
    # agent must still hand a cross-domain task to the correct specialist.
    "vira": ("security", "أمن", "تحصين", "ثغرة", "ثغرات", "owasp", "ssrf", "prompt injection", "secure code", "appsec"),
    "fino": ("fino", "فاينو", "محاسبة", "محاسبي", "محاسبية", "حسابات", "قيد", "قيود", "فاتورة", "فواتير", "ميزانية", "مخزون", "ضريبة القيمة المضافة", "accounting", "bookkeeping", "ledger", "financial statements"),
    # NIRO مسؤول النمو والتسويق (2026-11-30). إشارات الأتمتة والتكامل
    # الهندسية انتقلت إلى مجال automation الذي يملكه VIRA.
    "niro": ("نمو", "تطوير الأعمال", "استراتيجية نمو", "growth", "إدارة حسابات التواصل", "ادارة حسابات التواصل", "الرد على الرسائل", "الرد على التعليقات", "إدارة الرسائل", "ادارة الرسائل", "إدارة التعليقات", "ادارة التعليقات", "رسائل وتعليقات", "أدر رسائل", "تعليقات صفحات التواصل", "صفحات التواصل", "خدمة العملاء على السوشيال", "حملات إعلانية", "الحملات الإعلانية", "social inbox", "community management"),
    "communications": ("gmail", "google mail", "email", "e-mail", "calendar", "meeting", "schedule", "agenda", "إيميل", "ايميل", "بريد إلكتروني", "بريد الكتروني", "جيميل", "تقويم", "كالندر", "موعد", "اجتماع", "مواعيد"),
    "security_research": ("security research", "cybersecurity research", "بحث أمني", "بحث الأمن السيبراني", "تعلم الأمن السيبراني", "تطوير فيرا", "تطوير VIRA", "مصادر أمنية", "cve research", "owasp research"),
    "sira": ("تحليل الأسواق", "تحليل الاسواق", "أبحاث السوق", "ابحاث السوق", "تحليل الاقتصاد", "تحليل الشركات", "مصادر موثوقة", "قاعدة المعرفة", "تحقق من صحة", "أبحاث علمية", "research papers", "arxiv", "بحث تقني", "البحث التقني", "دراسة تقنية", "دراسة الأدوات", "دراسة الادوات", "مقارنة المكتبات", "مقارنة frameworks", "توثيق api", "technical research", "open source research", "github project research"),
    "trading": ("بورصة", "سهم", "اسهم", "تداول", "مقاومة", "دعم", "egx", "stock", "trade"),
    "coding": ("كود", "برمجة", "برمج", "برنامج", "تطوير", "طور", "تنفيذ برنامج", "بايثون", "python", "code", "bug", "debug", "api", "خطأ برمجي", "software", "website", "web app", "feature", "implement", "develop", "build", "آلة حاسبة", "سطر الأوامر", "سطر اوامر", "cli", "سكريبت", "script", "مشروع برمجي", "خدمة وكيل", "agent-app",
               # Everyday owner phrasing ("اكتب ملف ... دالة ... اختبار") used to fall
               # through to `general`, where no coding tools exist, so BIXO explained
               # instead of implementing. These are the words actually used in Telegram.
               "اكتب ملف", "ملف بايثون", "دالة", "function", "كلاس", "module", "وحدة اختبار",
               "اختبار وحدة", "unit test", "pytest", "unittest", "اختبارات", "tests",
               "refactor", "إعادة هيكلة", "exception", "traceback", "endpoint",
               "library", "صحح الكود", "تصحيح الكود"),
    "marketing": ("تسويق", "اعلان", "إعلان", "حملة", "سوشيال", "marketing", "campaign"),
    "analytics": ("تحليل بيانات", "بيانات", "تقارير", "dashboard", "analytics", "sql", "إحصاء"),
    "automation": ("n8n", "أتمتة النظام", "أتمتة البرمجة", "أتمتة برمجية", "أتمتة الخدمات", "workflow", "automation", "ربط التطبيقات", "ربط النظام", "تكامل النظام", "تكامل الأنظمة", "بناء تكامل", "webhook", "integration", "integrations", "تكامل", "تكاملات", "orchestration", "system integration", "workflow engine", "api integration", "مراقبة الخدمات", "اعتمادية النظام"),
    "sales": ("مبيعات", "بيع", "عميل", "متابعة عميل", "sales", "lead", "conversion"),
    "ecommerce": ("متجر", "تجارة إلكترونية", "التجارة الالكترونية", "منتج", "سلة", "شحن", "ecommerce", "shopify"),
    "content_design": ("تصميم", "صورة", "صور", "فيديو", "فيديوهات", "محتوى إبداعي", "محتوى ابداعي", "محتوى", "كابشن", "سكريبت", "سيناريو", "جرافيك", "بوست", "تصميم جرافيك", "image", "images", "video", "graphic", "creative", "copywriting", "storyboard"),
    "accounting": ("محاسبة", "محاسبي", "محاسبية", "حسابات", "قيد", "فاتورة", "فواتير", "ميزانية", "مخزون", "نقاط بيع", "دفتر الأستاذ", "ميزان المراجعة", "ضريبة القيمة المضافة", "accounting", "bookkeeping", "erp", "pos"),
    "project_management": ("إدارة مشروع", "ادارة مشروع", "مهام", "جدول المشروع", "project management", "milestone"),
    "business_management": ("إدارة الأعمال", "ادارة الاعمال", "تشغيل", "إدارة النشاط", "business management", "operations"),
    "software_maintenance": ("صيانة النظام", "فيدورا", "linux", "systemd", "تحديث النظام", "إصلاح النظام", "software maintenance"),
    "research": ("ابحث", "بحث", "مصادر", "دراسة", "research", "قارن", "مراجعة", "طقس", "الجو", "أخبار", "خبر", "news", "weather", "اقتصاد مصر", "سياسة مصر", "سعر الدولار", "التضخم"),
}

_ARABIC_LETTER = r"\u0621-\u064A"
# Short words that are also common verb/preposition fragments. They must match as
# standalone words so "تدعم" (supports) does not route a request to trading via "دعم".
BOUNDARY_KEYWORDS = frozenset({"دعم", "بيع", "شراء", "سهم", "تداول", "طور", "sql"})


def _keyword_hit(text: str, keyword: str) -> bool:
    """Match keywords as substrings, except ambiguous Arabic words needing word boundaries."""
    if keyword in BOUNDARY_KEYWORDS:
        pattern = rf"(?<![{_ARABIC_LETTER}]){re.escape(keyword)}(?![{_ARABIC_LETTER}])"
        return re.search(pattern, text) is not None
    return keyword in text


AGENT_NAME_ALIASES: dict[str, tuple[str, ...]] = {
    "basillio": ("basillio", "باسيليو"),
    "bixo": ("bixo", "بيكسو"),
    "diva": ("diva", "ديفا"),
    "niro": ("niro", "نايرو"),
    "fino": ("fino", "فاينو"),
    "tiro": ("tiro", "تيرو"),
    "sira": ("sira", "سيرا"),
    "wavica": ("wavica", "وافيكا"),
    "vira": ("vira", "فيرا"),
}
AGENT_FALLBACK_DOMAIN: dict[str, AgentDomain] = {
    "basillio": "general",
    "bixo": "coding",
    "diva": "content_design",
    "niro": "niro",
    "fino": "fino",
    "tiro": "trading",
    "sira": "sira",
    "wavica": "accounting",
    "vira": "vira",
}


def classify_domain(message: str) -> AgentDomain:
    normalized = message.casefold()
    mentioned_agents = [
        agent_id
        for agent_id, aliases in AGENT_NAME_ALIASES.items()
        if any(_keyword_hit(normalized, alias) for alias in aliases)
    ]

    # Remove agent names before classifying the actual task. This prevents
    # "NIRO: analyze a stock" from being trapped in NIRO's specialty, for example.
    task_text = normalized
    for aliases in AGENT_NAME_ALIASES.values():
        for alias in aliases:
            task_text = task_text.replace(alias, " ")

    # Task intent wins over the addressed inbox. Unknown/simple messages can
    # still use the named agent as a sensible default.
    order = (
        "communications", "trading", "niro", "security_research", "sira", "vira", "software_maintenance", "coding", "automation", "fino",
        "accounting", "analytics", "content_design", "ecommerce", "sales",
        "project_management", "business_management", "marketing",
        "research",
    )
    for domain in order:
        if any(_keyword_hit(task_text, keyword) for keyword in DOMAIN_KEYWORDS[domain]):
            return domain  # type: ignore[return-value]
    if mentioned_agents:
        return AGENT_FALLBACK_DOMAIN[mentioned_agents[0]]
    return "general"

