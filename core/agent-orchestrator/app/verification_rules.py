"""القواعد الحتمية المالية (V2-2): كود خالص بلا LLM — حَكم FINO الحسابي.

كل قاعدة تعيد ``RuleResult`` يحمل حكمها وأدلتها (المخرج الحسابي نفسه هو الدليل
من نوع direct). فشل قاعدة واحدة = رفض حتمي بلا أي مراجع LLM.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

VAT_RATE = 0.15

_ARABIC_NUM = r"[٠-٩0-9]"
_NUM = r"(?:[0-9٠-٩][0-9٠-٩,\.]*)"

# سطور قيد: «مدين 1200 دائن 1200» أو «Debit 1200 Credit 1200» أو جدول بخانتين
_LINE_PATTERNS = (
    re.compile(rf"مدين[\s:]*{_NUM}[\s,|]+دائن[\s:]*{_NUM}"),
    re.compile(rf"debit[\s:]*{_NUM}[\s,|]+credit[\s:]*{_NUM}", re.IGNORECASE),
    re.compile(rf"({_NUM})[\s|]+({_NUM})[\s|]*(?:مدين|دائن|debit|credit)?", re.IGNORECASE),
)
# سطر فاتورة: «الإجمالي 1150 · الضريبة 15% = 172.5» أو «ضريبة القيمة المضافة ...»
_TOTAL_LINE = re.compile(rf"(?:الإجمالي|الاجمالي|total|المجموع)[\s:]*{_NUM}", re.IGNORECASE)
_VAT_LINE = re.compile(rf"(?:ضريبة القيمة المضافة|ضريبة|vat)[^\d٠-٩]*({_NUM})\s*%?", re.IGNORECASE)
_VAT_PERCENT = re.compile(rf"({_NUM})\s*%")
_NET_LINE = re.compile(rf"(?:الصافي|الصافى|net|قبل الضريبة|الخاضع)[\s:]*{_NUM}", re.IGNORECASE)


@dataclass
class RuleResult:
    rule: str
    passed: bool
    detail: str
    evidence: dict = field(default_factory=dict)


def _to_number(token: str) -> float | None:
    """تحويل رقم عربي/إنجليزي محتمل لقيمة عائمة. يفشل بصمت عند عدم الوضوح."""
    try:
        normalized = str(token).strip().replace("٫", ".").replace(",", "")
        # أرقام عربية-هندية
        table = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
        normalized = normalized.translate(table)
        if not normalized or normalized in {".", ""}:
            return None
        return float(normalized)
    except (ValueError, TypeError):
        return None


def extract_ledger_lines(text: str) -> list[tuple[float, float]]:
    """استخراج أزواج (مدين، دائن) من نص النتيجة.

    تقبل صورتين: الخانتان في سطر واحد («مدين 500 دائن 500»)، أو كل خانة
    في سطر مستقل بترتيب ثابت (قائمة نقطية: «- مدين: 500\n- دائن: 500») —
    تُقرن بالترتيب فقط إذا تساوى عدد المدين مع عدد الدائن.
    إن لم تُحدَّد الخانات فلا تُعبد.
    """
    lines: list[tuple[float, float]] = []
    for pattern in _LINE_PATTERNS[:2]:
        for match in pattern.finditer(text):
            numbers = re.findall(rf"{_NUM}", match.group(0))
            if len(numbers) >= 2:
                debit, credit = _to_number(numbers[0]), _to_number(numbers[1])
                if debit is not None and credit is not None:
                    lines.append((debit, credit))
    if lines:
        return lines
    # الصيغة السطرية: كل خانة في سطر مستقل
    debit_values = re.findall(rf"مدين[\s:*\-•ـ]*({_NUM})", text)
    credit_values = re.findall(rf"دائن[\s:*\-•ـ]*({_NUM})", text)
    if debit_values and len(debit_values) == len(credit_values):
        for d_token, c_token in zip(debit_values, credit_values):
            debit, credit = _to_number(d_token), _to_number(c_token)
            if debit is not None and credit is not None:
                lines.append((debit, credit))
    return lines


def has_checkable_numbers(text: str) -> bool:
    """هل النتيجة تحوي أرقامًا يمكن فحصها حسابيًا؟ (يقرر FAIL_TO_VERIFY عند غيابها)."""
    for pattern in _LINE_PATTERNS[:2]:
        if pattern.search(text):
            return True
    # الصيغة السطرية: مدين/دائن كلٌّ في سطر بعدد متساوٍ
    debit_values = re.findall(rf"مدين[\s:*\-•ـ]*({_NUM})", text)
    credit_values = re.findall(rf"دائن[\s:*\-•ـ]*({_NUM})", text)
    if debit_values and len(debit_values) == len(credit_values):
        return True
    if _TOTAL_LINE.search(text) and _VAT_LINE.search(text):
        return True
    # أرقام مطلقة كثيرة بلا سياق ليست أدلة قابلة للفحص
    return False


def check_journal_balance(text: str) -> RuleResult:
    """قاعدة 1: مجموع المدين = مجموع الدائن (إعادة حساب كاملة بكود خالص)."""
    lines = extract_ledger_lines(text)
    if not lines:
        return RuleResult("journal_balance", True, "no_ledger_lines_to_check")
    debit_total = round(sum(d for d, _ in lines), 2)
    credit_total = round(sum(c for _, c in lines), 2)
    passed = abs(debit_total - credit_total) < 0.005
    return RuleResult(
        "journal_balance", passed,
        f"مدين={debit_total} دائن={credit_total} سطور={len(lines)}",
        {"debit_total": debit_total, "credit_total": credit_total, "lines": len(lines),
         "lines_detail": [[d, c] for d, c in lines]},
    )


def check_invoice_vat(text: str) -> RuleResult:
    """قاعدة 2: الضريبة = المعدل × الخاضع، والإجمالي = الخاضع + الضريبة."""
    vat_match = _VAT_LINE.search(text)
    if not vat_match:
        return RuleResult("invoice_vat", True, "no_vat_line_to_check")
    vat = _to_number(vat_match.group(1))
    if vat is None:
        return RuleResult("invoice_vat", True, "no_vat_line_to_check")
    net_match = _NET_LINE.search(text)
    total_match = _TOTAL_LINE.search(text)
    if not net_match or not total_match:
        return RuleResult("invoice_vat", True, "no_net_or_total_to_check")
    net_numbers = re.findall(_NUM, net_match.group(0))
    total_numbers = re.findall(_NUM, total_match.group(0))
    if not net_numbers or not total_numbers:
        return RuleResult("invoice_vat", True, "unparseable_amounts")
    net, total = _to_number(net_numbers[-1]), _to_number(total_numbers[-1])
    if net is None or total is None:
        return RuleResult("invoice_vat", True, "unparseable_amounts")
    # نسبة الضريبة المعلنة (إن وُجدت) أو المعدل المعتمد 15%
    percent = VAT_RATE
    percent_match = _VAT_PERCENT.search(text)
    if percent_match:
        declared = _to_number(percent_match.group(1))
        if declared is not None and declared > 1:  # «15%» وليس «0.15»
            percent = declared / 100.0
    expected_vat = round(net * percent, 2)
    passed = abs(expected_vat - vat) < 0.01 and abs((net + vat) - total) < 0.01
    return RuleResult(
        "invoice_vat", passed,
        f"خاضع={net} ضريبة={vat} متوقع={expected_vat} إجمالي={total}",
        {"net": net, "vat": vat, "expected_vat": expected_vat, "total": total, "rate": percent},
    )


def run_financial_rules(answer: str) -> list[RuleResult]:
    """تشغيل كل القواعد المالية القابلة للتطبيق. المخرجات هي الأدلة المباشرة."""
    results = [check_journal_balance(answer)]
    if _VAT_LINE.search(answer):
        results.append(check_invoice_vat(answer))
    return results


def financial_verdict(answer: str) -> tuple[str, list[RuleResult]]:
    """حَكم FINO الحتمي: APPROVED | REJECTED | FAILED_TO_VERIFY — بلا LLM إطلاقًا.

    - لا أرقام قابلة للفحص ⇒ FAILED_TO_VERIFY (لا يغلق: صمت التحقق ليس موافقة).
    - فشل أي قاعدة ⇒ REJECTED حتمي.
    - نجاح كل القواعد المطبقة ⇒ APPROVED بأدلة الحساب نفسها.
    """
    if not has_checkable_numbers(answer):
        return "FAILED_TO_VERIFY", [RuleResult("numeric_content", False, "no_checkable_numeric_content")]
    results = run_financial_rules(answer)
    if any(not r.passed for r in results):
        return "REJECTED", results
    return "APPROVED", results

# ---------------------------------------------------------------------------
# بوابة حتمية لمصادر البحث (AC-R6): نتيجة بحث بلا مصادر لا تُقبل بحثًا مكتملًا
# ---------------------------------------------------------------------------

_URL_RE = re.compile(r"https?://[^\s)>\"'\u060c]+")
_DATE_RE = re.compile(
    r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b|\b\d{1,2}[-/]\d{1,2}[-/]20\d{2}\b"
)


def research_sources_gate(answer: str) -> list[RuleResult]:
    """فحص كود نقي بلا LLM: البحث يحتاج روابط موثقة وتواريخ.

    يعيد None إن لم تكن المهمة بحثًا بنتيجة قابلة للحكم (لا بوابة)، أو قائمة
    RuleResult (مخرجها هو الدليل direct): فشل القاعدة ⇒ NEEDS_REVISION.
    """
    if not answer or not answer.strip():
        return None
    urls = _URL_RE.findall(answer)
    dates = _DATE_RE.findall(answer)
    passed = bool(urls) and bool(dates)
    result = RuleResult(
        "research_sources", passed,
        f"روابط={len(urls)} تواريخ={len(dates)}",
        {"url_count": len(urls), "date_count": len(dates),
         "urls": urls[:10], "has_date": bool(dates)},
    )
    return [result]
