"""أداة الاستيضاح (GEAR-14).

الغرض: حين يكون الطلب غامضًا، يسأل الوكيل سؤالًا واحدًا محددًا بدل التخمين.
هذه الأداة ليست طلب موافقة ولا توقف التنفيذ: هي طلب توضيح، ونصّها يحمل
علامة `CLARIFY_MARKER` ليعرف لاحقًا أن الرد سؤال توضيح لا إجابة.

قرارات التصميم:
* `should_clarify` دالة خالصة وحذرة: ترجع True فقط عند غياب مفتاح حاسم
  فعلًا (تاريخ، مبلغ، عميل...)، ولا ترجع True لمجرد قِصر الطلب.
* `build_clarification` ترفض السؤال الفارغ أو الطويل أو عدد الخيارات
  الزائد، لأن سؤالًا غير قابل للإجابة لا يفيد.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# العلامة التي يحملها الرد حتى يعرف مسار التنفيذ أنه سؤال توضيح.
CLARIFY_MARKER = "[[BIXO_CLARIFY]]"

# الحد الأقصى لطول نص السؤال.
MAX_QUESTION_CHARS = 500

# الحد الأقصى لعدد الخيارات المعروضة.
MAX_OPTIONS = 5

# المفاتيح الحاسمة: غياب أحدها في الطلب يجعل التنفيذ عرضة للتخمين.
DECISIVE_KEYS: tuple[str, ...] = (
    "file_path",
    "project_name",
    "amount",
    "date",
    "client_name",
    "account_number",
)

# أسماء بديلة عربية للمفاتيح حتى يقبلها المستدعي بلغته.
KEY_ALIASES: dict[str, str] = {
    "file_path": "file_path",
    "مسار ملف": "file_path",
    "مسار_ملف": "file_path",
    "project_name": "project_name",
    "اسم مشروع": "project_name",
    "اسم_مشروع": "project_name",
    "amount": "amount",
    "مبلغ": "amount",
    "مبلغ أو عملة": "amount",
    "date": "date",
    "تاريخ": "date",
    "client_name": "client_name",
    "اسم عميل": "client_name",
    "عميل": "client_name",
    "account_number": "account_number",
    "رقم حساب": "account_number",
    "رقم_حساب": "account_number",
}

_ARABIC_INDIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_MONTHS_AR = (
    "يناير",
    "فبراير",
    "مارس",
    "أبريل",
    "ابريل",
    "مايو",
    "يونيو",
    "يوليو",
    "أغسطس",
    "اغسطس",
    "سبتمبر",
    "أكتوبر",
    "اكتوبر",
    "نوفمبر",
    "ديسمبر",
)

_MONTHS_EN = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)

_CURRENCIES = (
    "جنيه",
    "دولار",
    "ريال",
    "درهم",
    "فرنك",
    "يورو",
    "دولارًا",
    "جنيهًا",
)


class ClarificationError(ValueError):
    """خطأ في بناء طلب الاستيضاح (سؤال فارغ أو طويل أو خيارات زائدة)."""


@dataclass
class ClarificationRequest:
    """طلب توضيح واحد موجّه إلى المالك."""

    question: str
    options: list[str] = field(default_factory=list)
    why: str = ""
    blocking: bool = True


def _normalize_digits(text: str) -> str:
    """يحوّل الأرقام العربية الهندية إلى أرقام لاتينية."""
    return str(text or "").translate(_ARABIC_INDIC_DIGITS)


def _normalize_message(message: str) -> str:
    """يهيّئ النص للفحص: حروف صغيرة، أرقام موحّدة، وتطويل مُزال."""
    text = _normalize_digits(str(message or "")).lower()
    return text.replace("ـ", "").replace("~", " ")


def _clean_options(options: list[str] | None) -> list[str]:
    """ينظّف الخيارات: إزالة الفراغات والمكرر مع الحفاظ على الترتيب."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for option in options or []:
        text = str(option or "").strip()
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
    return cleaned


def build_clarification(
    question: str,
    options: list[str] | None = None,
    why: str = "",
    blocking: bool = True,
) -> ClarificationRequest:
    """يبني طلب استيضاح صالحًا.

    يرفع ClarificationError إذا كان السؤال فارغًا أو أطول من الحد، أو إذا
    زاد عدد الخيارات عن الحد المسموح.
    """
    clean_question = str(question or "").strip()
    if not clean_question:
        raise ClarificationError("سؤال الاستيضاح مطلوب، لا يمكن إرسال سؤال فارغ.")
    if len(clean_question) > MAX_QUESTION_CHARS:
        raise ClarificationError(
            f"سؤال الاستيضاح طويل جدًا ({len(clean_question)} حرفًا)، "
            f"الحد المسموح {MAX_QUESTION_CHARS} حرفًا."
        )

    raw_options = list(options or [])
    if len(raw_options) > MAX_OPTIONS:
        raise ClarificationError(
            f"عدد الخيارات {len(raw_options)} أكبر من الحد المسموح ({MAX_OPTIONS})."
        )

    cleaned = _clean_options(raw_options)
    return ClarificationRequest(
        question=clean_question,
        options=cleaned,
        why=str(why or "").strip(),
        blocking=bool(blocking),
    )


# ---------------------------------------------------------------------------
# كشف الغموض
# ---------------------------------------------------------------------------


def _has_file_path(text: str) -> bool:
    """هل ذكر الطلب مسار ملف أو اسم ملف؟"""
    if "/" in text or "\\" in text:
        return True
    if re.search(r"[a-z0-9_\-]+\.(py|md|txt|csv|json|yaml|yml|xlsx|docx|pdf|sql|sh)\b", text):
        return True
    return bool(re.search(r"(?:ملف|ملفات)\s+\S+", text))


def _has_project_name(text: str) -> bool:
    """هل ذكر الطلب اسم مشروع؟"""
    return bool(re.search(r"(?:مشروع|المشروع|بروجكت)\s+\S+", text))


def _has_amount(text: str) -> bool:
    """هل ذكر الطلب مبلغًا مع عملة؟"""
    has_digits = bool(re.search(r"\d", text))
    if not has_digits:
        return False
    for currency in _CURRENCIES:
        if currency in text:
            return True
    if "مبلغ" in text:
        return True
    return bool(re.search(r"\d\s*(?:£|\$|€)", text))


def _has_date(text: str) -> bool:
    """هل ذكر الطلب تاريخًا محددًا؟"""
    for month in _MONTHS_AR:
        if month in text:
            return True
    for month in _MONTHS_EN:
        if month in text:
            return True
    if re.search(r"\d{4}[-/]\d{1,2}([-/]\d{1,2})?", text):
        return True
    if re.search(r"\d{1,2}[-/]\d{1,2}([-/]\d{2,4})?", text):
        return True
    if re.search(r"(?:عام|سنه|سنة)\s*\d{4}", text):
        return True
    return False


def _has_client_name(text: str) -> bool:
    """هل ذكر الطلب اسم عميل أو فرع أو جهة؟"""
    return bool(re.search(r"(?:عميل|العميل|عميلة|فرع|الفرع|شركة|الشركة)\s+\S+", text))


def _has_account_number(text: str) -> bool:
    """هل ذكر الطلب رقم حساب؟"""
    if re.search(r"(?:حساب|الحساب)\s*[\w\-]*\d", text):
        return True
    if re.search(r"رقم\s+حساب\s*\S*\d", text):
        return True
    return bool(re.search(r"\b[A-Z]{2}\d{4,}\b", str(text)))


_PRESENCE_CHECKS = {
    "file_path": _has_file_path,
    "project_name": _has_project_name,
    "amount": _has_amount,
    "date": _has_date,
    "client_name": _has_client_name,
    "account_number": _has_account_number,
}


def _resolve_key(key: str) -> str | None:
    """يحوّل اسم المفتاح (بالعربية أو الإنجليزية) إلى مفتاح معروف."""
    raw = str(key or "").strip().lower()
    if not raw:
        return None
    if raw in _PRESENCE_CHECKS:
        return raw
    return KEY_ALIASES.get(raw)


def should_clarify(message: str, missing: list[str]) -> bool:
    """هل الطلب غامض ويستحق سؤال توضيح؟

    الدالة خالصة ولا تلمس الشبكة ولا التخزين. ترجع True فقط إذا كان أحد
    المفاتيح الحاسمة المطلوبة غائبًا فعلًا من نص الطلب. القِصر وحده ليس
    سببًا للسؤال.
    """
    keys = [key for key in (missing or [])]
    if not keys:
        return False

    text = _normalize_message(message)
    if not text.strip():
        return True

    for key in keys:
        resolved = _resolve_key(key)
        if resolved is None:
            continue
        check = _PRESENCE_CHECKS[resolved]
        if not check(text):
            return True
    return False


def format_clarification(req: ClarificationRequest) -> str:
    """ينسّق طلب الاستيضاح نصًا عربيًا للعرض."""
    lines = ["❓ أحتاج توضيحًا قبل المتابعة:"]
    lines.append(f"السؤال: {req.question}")
    if req.why:
        lines.append(f"السبب: {req.why}")
    if req.options:
        lines.append("الخيارات:")
        for index, option in enumerate(req.options, start=1):
            lines.append(f"{index}) {option}")
        lines.append("اكتب إجابتك نصًا إن لم يناسبك أي خيار.")
    else:
        lines.append("اكتب إجابتك نصًا.")
    if not req.blocking:
        lines.append("ملاحظة: أسألت توضيحًا فقط، وسأتابع العمل على ما تأكدت منه.")
    return "\n".join(lines)


def contains_clarification(answer: str) -> bool:
    """هل يحمل الرد علامة الاستيضاح؟"""
    return CLARIFY_MARKER in str(answer or "")


def parse_options(raw: str) -> list[str]:
    """يحوّل نص الخيارات (مفصول بفاصلة أو شرطة رأسية) إلى قائمة."""
    text = str(raw or "")
    if not text.strip():
        return []
    parts = re.split(r"[,،|]", text)
    return [part.strip() for part in parts if part.strip()]


def ask_owner_clarification(question: str, options: str = "", why: str = "") -> str:
    """أداة الوكيل: تعرض سؤال توضيح واحد مع علامته."""
    try:
        request = build_clarification(
            question,
            options=parse_options(options),
            why=why,
            blocking=True,
        )
    except ClarificationError as exc:
        return f"تعذّر بناء سؤال التوضيح: {exc}"

    return f"{format_clarification(request)}\n{CLARIFY_MARKER}"


def register_clarify_tools(agent) -> None:
    """يسجّل أداة الاستيضاح على الوكيل المعطى."""
    agent.tool_plain(
        name="ask_owner_clarification",
        description=(
            "اسأل المالك سؤال توضيح واحد محدد حين يكون الطلب غامضًا ولا يمكن "
            "التخمين. الخيارات تُكتب مفصولة بفاصلة. هذه الأداة ليست طلب موافقة "
            "ولا توقف التنفيذ."
        ),
        timeout=10,
        retries=0,
    )(ask_owner_clarification)
