"""اختبارات القواعد الحتمية المالية (V2-2): كود خالص بلا LLM وبلا قاعدة بيانات.

تثبت شرط المالك 3: FINO حَكمه الحسابي حتمي — فشل/نجاح يُقرر بالكود،
ودليل المخرج الحسابي نفسه يُنتج من الدوال لا من نموذج.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app import verification_rules as vr  # noqa: E402


# AC-V2-4 (وحدة): مخرج مالي بمجموع غير متوازن يُكتشف بلا أي LLM
def test_unbalanced_journal_is_deterministically_rejected():
    answer = "قيد 1: مدين 1200 دائن 1100\nقيد 2: مدين 300 دائن 300"
    verdict, results = vr.financial_verdict(answer)
    assert verdict == "REJECTED"
    balance = next(r for r in results if r.rule == "journal_balance")
    assert not balance.passed
    assert balance.evidence["debit_total"] == 1500
    assert balance.evidence["credit_total"] == 1400


def test_balanced_journal_is_approved_with_arithmetic_evidence():
    answer = "قيد 1: مدين 1200 دائن 1200\nقيد 2: مدين 300 دائن 300"
    verdict, results = vr.financial_verdict(answer)
    assert verdict == "APPROVED"
    balance = next(r for r in results if r.rule == "journal_balance")
    assert balance.passed
    assert balance.evidence["debit_total"] == balance.evidence["credit_total"] == 1500


def test_vat_rule_catches_wrong_tax_amount():
    # الصافي 1000، ضريبة 15% ⇒ المتوقع 150؛ النتيجة تزعم 200 ⇒ رفض حتمي
    answer = "الصافي 1000 · ضريبة القيمة المضافة 200 · الإجمالي 1200"
    verdict, results = vr.financial_verdict(answer)
    assert verdict == "REJECTED"
    vat = next(r for r in results if r.rule == "invoice_vat")
    assert not vat.passed
    assert vat.evidence["expected_vat"] == 150


def test_correct_vat_invoice_passes():
    answer = "الصافي 1000 · ضريبة القيمة المضافة 150 · الإجمالي 1150"
    verdict, results = vr.financial_verdict(answer)
    assert verdict == "APPROVED"
    vat = next(r for r in results if r.rule == "invoice_vat")
    assert vat.passed and vat.evidence["total"] == 1150


# V2-4 عبر الحتمي: لا أرقام قابلة للفحص ⇒ لا إغلاق (FAILED_TO_VERIFY) لا موافقة
def test_no_checkable_numbers_never_approves():
    answer = "تمت مراجعة الحسابات وكل شيء سليم تمامًا بفضل الله."
    verdict, results = vr.financial_verdict(answer)
    assert verdict == "FAILED_TO_VERIFY"
    assert results[0].detail == "no_checkable_numeric_content"


def test_arabic_indic_digits_are_parsed():
    answer = "قيد 1: مدين ١٢٠٠ دائن ١٢٠٠"
    verdict, _ = vr.financial_verdict(answer)
    assert verdict == "APPROVED"


def test_extract_ledger_lines_ignores_unstructured_numbers():
    # أرقام عائمة بلا سياق مدين/دائن ليست قيودًا
    assert vr.extract_ledger_lines("في 2026 كان السعر 150 والخصم 10") == []


# الصيغة السطرية (قائمة نقطية): كل خانة في سطر مستقل
def test_bullet_separate_lines_are_paired_and_checked():
    answer = "- مدين: 500\n- دائن: 500\nالشرح: القيد متوازن."
    verdict, results = vr.financial_verdict(answer)
    assert verdict == "APPROVED"
    balance = next(r for r in results if r.rule == "journal_balance")
    assert balance.passed and balance.evidence["lines"] == 1


def test_bullet_separate_lines_catch_imbalance():
    answer = "- مدين: 500\n- دائن: 400"
    verdict, results = vr.financial_verdict(answer)
    assert verdict == "REJECTED"


def test_unequal_counts_are_not_paired():
    # مدين بلا مقابل دائن: لا قرن أعمى — لا أرقام قابلة للفحص
    answer = "مدين: 500 ثم شرح عام عن المبيعات"
    verdict, _ = vr.financial_verdict(answer)
    assert verdict == "FAILED_TO_VERIFY"
