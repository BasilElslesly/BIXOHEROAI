"""سياسة الموافقة المركزية في BIXO.

مفصولة عن `app.graph` عمدًا: طبقة الوكلاء (basillio_runtime) تحتاج هذه
السياسة، وتستورد `app.graph` كان سيخلق دورة استيراد
(agents -> basillio_runtime -> graph -> agents). محطة واحدة، بلا تكرار.
"""

from __future__ import annotations

import re

from app.schemas import AgentDomain


APPROVAL_TERMS = (
    "delete", "remove", "overwrite", "write file", "send email", "send message",
    "publish", "post", "buy", "sell", "trade", "transfer", "pay", "purchase",
    "place order", "submit order", "live order", "send order", "execute order",
    "deploy", "install", "uninstall", "restart service", "shutdown", "execute command",
    "run command", "run in terminal", "terminal command", "terminal", "shell", "create file",
    "create branch", "create issue", "create pull request", "comment on issue", "merge pull request", "github write",
    "run tests", "run pytest", "change permissions", "commit", "push", "merge",
    "launch app", "open app",
    "حذف", "احذف", "امسح", "اكتب ملف", "ابعت", "أرسل", "انشر", "بيع", "شراء",
    "نفذ صفقة", "حول فلوس", "ادفع", "ثبت", "حمّل", "شغل خدمة", "أوقف خدمة",
    "أرسل أمر", "ارسل أمر", "تنفيذ أمر تداول", "أمر شراء", "أمر بيع",
    "غير الصلاحيات", "اعمل commit", "انشئ فرع", "إنشاء فرع", "اعمل issue", "انشئ issue", "اعمل pull request", "ادمج pull request", "ادمج PR", "ارفع الكود", "انقل الملفات", "ترمينال",
    "التيرمينال", "الطرفية", "اكتب في التيرمينال", "نفذ أمر", "نفّذ أمر",
    "شغل أمر", "شغّل أمر", "شغل الاختبارات", "شغّل الاختبارات", "تشغيل الاختبارات",
    "افتح تطبيق", "شغل تطبيق", "شغّل تطبيق", "فتح تطبيق", "افتح البرنامج", "شغل البرنامج", "شغّل البرنامج",
)


# Sandbox project work is reversible and tool-guarded (argv allowlist, per-project
# venv, resource limits, audit log), so these wordings do not need an owner approval
# round-trip when the task is already classified as coding.
SANDBOX_SAFE_TERMS = frozenset({
    "install", "run tests", "run pytest", "run command", "execute command",
    "create file", "write file", "shell", "terminal",
    "ثبت", "تشغيل الاختبارات", "شغل الاختبارات", "شغّل الاختبارات",
    "اكتب ملف", "نفذ أمر", "نفّذ أمر", "شغل أمر", "شغّل أمر", "الطرفية", "ترمينال",
})


# Delivery-to-self wording that is safe for DIVA's tool-less, private chat surface.
DIVA_SELF_DELIVERY_TERMS = frozenset({"ابعت", "أرسل"})
# Any mention of an outside recipient/channel cancels the self-delivery exception.
EXTERNAL_TARGET_TERMS = (
    "ايميل", "إيميل", "بريد", "رسالة", "واتساب", "تليجرام", "تلجرام", "فيسبوك",
    "فيسبوك", "انستجرام", "انستقرام", "تويتر", "لينكد", "عميل", "العملاء",
    "email", "e-mail", "whatsapp", "telegram", "facebook", "instagram", "twitter",
    "linkedin", "sms", "post", "publish", "customer", "client",
)

_ARABIC_LETTERS = r"\u0621-\u064A"


def _approval_term_hit(text: str, term: str) -> bool:
    """Single Arabic words need boundaries so "التربيعي" is not read as "بيع"."""
    if " " in term:
        return term in text
    if term.isascii():
        pattern = rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])"
    else:
        pattern = rf"(?<![{_ARABIC_LETTERS}]){re.escape(term)}(?![{_ARABIC_LETTERS}])"
    return re.search(pattern, text) is not None


def must_require_approval(message: str, domain: AgentDomain, assistant: str = "bixo") -> bool:
    if assistant == "basillio" and domain == "communications":
        # BASILLIO's persona domain is "communications" because that is how he talks
        # to the owner, not because every task he receives is a message to send.
        # Gating on the channel made every ordinary coding request stall for
        # approval. Judge the *task's* domain instead; a real send/mail request still
        # classifies as communications and is still gated, and delegated work is
        # re-gated when the specialist actually runs.
        from app.domain_classifier import classify_domain

        domain = classify_domain(message)
    normalized = message.casefold()
    hits = {term for term in APPROVAL_TERMS if _approval_term_hit(normalized, term)}
    if not hits:
        return False
    paper_markers = ("paper trade", "paper trading", "paper-trade", "paper-trading", "تداول افتراضي", "محاكاة تداول")
    live_markers = ("live order", "real order", "real money", "حقيقي", "تنفيذ فعلي", "أمر حقيقي")
    if (
        domain == "trading"
        and any(marker in normalized for marker in paper_markers)
        and not any(marker in normalized for marker in live_markers)
        and hits <= {"trade", "buy", "sell"}
    ):
        return False
    if domain in {"coding", "software_maintenance", "accounting"} and hits <= SANDBOX_SAFE_TERMS:
        return False
    # DIVA exposes no external-action tools (no publishing, messaging, payments or
    # account access). "Send me the asset" is self-delivery inside her own chat,
    # not an external side effect, so it must not block creative generation.
    return not (
        assistant == "diva"
        and domain == "content_design"
        and hits <= DIVA_SELF_DELIVERY_TERMS
        and not any(term in normalized for term in EXTERNAL_TARGET_TERMS)
    )
