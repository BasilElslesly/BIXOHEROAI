"""Unit tests for the deterministic trajectory evaluator (Hermes-inspired)."""
from __future__ import annotations

import json

import pytest

from app.trajectory_eval import (
    TrajectoryEvaluation,
    evaluate_trajectory,
    parse_report_sections,
    recent_trajectories,
)

STRONG_REPORT = """## تخطيط مدير المشروع
الهدف: إضافة دالة. معايير القبول: اختبارات ناجحة.

## البحث الفني
فحصت الملفات فعليًا.

## تنفيذ Development Agent
Attempt 1:
عدّلت app/text_utils.py وأضفت tests/unit/test_text_utils.py. pytest: 7 passed. tests=PASSED exit=0.
[[BIXO_STATUS: DONE]]

## مراجعة Code Review Agent المستقلة
راجعت git diff فعليًا. لا ملاحظات جوهرية.
[[BIXO_REVIEW: APPROVED]]

## إغلاق مدير المشروع
الحالة DONE. الفحوص: pytest 7 passed. الملفات: app/text_utils.py.
"""

DONE_NO_EVIDENCE = """## تنفيذ Development Agent
عدّلت الملفات وكل شيء يعمل بشكل ممتاز.
[[BIXO_STATUS: DONE]]

## مراجعة Code Review Agent المستقلة
[[BIXO_REVIEW: APPROVED]]
"""

BLOCKED_REPORT = """## تنفيذ Development Agent
Attempt 1: فشل. Attempt 2: فشل بنفس السبب. Attempt 3: فشل.
[[BIXO_STATUS: BLOCKED]]

## مراجعة Code Review Agent المستقلة
[[BIXO_REVIEW: CHANGES]]
"""


def test_strong_run_scores_high_with_no_flags():
    evaluation = evaluate_trajectory("أضف دالة تحويل نص", STRONG_REPORT)
    assert evaluation.status == "DONE"
    assert evaluation.reviewed_report == "review_approved"
    assert evaluation.attempts == 1
    assert evaluation.evidence_hits >= 3
    assert "tests_passed" in evaluation.evidence_kinds
    assert evaluation.flags == []
    assert evaluation.score >= 85
    assert evaluation.verdict == "strong"


def test_sections_parsed_into_steps():
    steps = parse_report_sections(STRONG_REPORT)
    roles = [step.role for step in steps]
    assert roles == ["pm_plan", "research", "implementation", "review", "pm_closeout"]
    assert all(step.content.startswith("##") for step in steps)


def test_plain_answer_is_single_step():
    steps = parse_report_sections("رد بسيط بلا أقسام")
    assert len(steps) == 1
    assert steps[0].role == "run_report"


def test_done_without_test_evidence_is_flagged_and_penalized():
    evaluation = evaluate_trajectory("مهمة", DONE_NO_EVIDENCE)
    assert evaluation.status == "DONE"
    assert "DONE_WITHOUT_TEST_EVIDENCE" in evaluation.flags
    assert evaluation.score < 85
    assert evaluation.verdict in {"acceptable", "weak"}


def test_blocked_run_scores_low():
    evaluation = evaluate_trajectory("مهمة صعبة", BLOCKED_REPORT)
    assert evaluation.status == "BLOCKED"
    assert "BLOCKED_RUN" in evaluation.flags
    assert "REVIEW_REJECTED" in evaluation.flags
    assert "MAX_ATTEMPTS_USED" in evaluation.flags
    assert evaluation.score < 40
    assert evaluation.verdict == "failed"
    assert evaluation.attempts == 3


def test_unreviewed_run_is_flagged():
    evaluation = evaluate_trajectory("مهمة", "[[BIXO_STATUS: DONE]]\npytest 3 passed.")
    assert "REVIEW_NOT_APPROVED" in evaluation.flags


def test_to_dict_is_serializable():
    evaluation = evaluate_trajectory("مهمة", STRONG_REPORT)
    payload = evaluation.to_dict()
    assert json.loads(json.dumps(payload, ensure_ascii=False))["score"] == evaluation.score


def test_recent_trajectories_reads_written_records(tmp_path, monkeypatch):
    import app.trajectory_eval as module

    monkeypatch.setattr(module, "TRAJECTORY_ROOT", tmp_path)
    evaluation = evaluate_trajectory("مهمة اختبار", STRONG_REPORT)
    path = module._persist_json(evaluation)
    assert path is not None and path.exists()
    records = recent_trajectories(5)
    assert records
    assert records[0]["task"].startswith("مهمة اختبار")


@pytest.mark.asyncio
async def test_persist_never_raises_without_database(tmp_path, monkeypatch):
    import app.trajectory_eval as module

    class Settings:
        database_url = None

    monkeypatch.setattr(module, "TRAJECTORY_ROOT", tmp_path)
    result = await module.persist_trajectory_evaluation(
        Settings(), "basil", "مهمة", STRONG_REPORT
    )
    # Evaluation is computed even if memory saving fails; the reply is never broken.
    assert result is None or isinstance(result, TrajectoryEvaluation)


def test_read_only_done_is_not_flagged_as_unsupported_claim():
    evaluation = evaluate_trajectory(
        "اقرأ التقييمات فقط، ممنوع أي تعديل على أي ملف.",
        "[[BIXO_STATUS: DONE]]\nقرأت السجلات الفعلية بالأداة.",
    )
    assert "DONE_WITHOUT_TEST_EVIDENCE" not in evaluation.flags
    assert "READ_ONLY_TASK" in evaluation.flags
    assert evaluation.score >= 60


def test_sira_research_trajectory_uses_source_diversity_not_code_tests():
    answer = (
        "تحليل موثق من مصدرين مستقلين\n"
        "https://www.cisa.gov/advisories/example\n"
        "https://nvd.nist.gov/vuln/detail/CVE-2026-1234\n"
        "النتيجة: ثغرة منشورة، والتوصية تتطلب تحققًا محليًا."
    )
    evaluation = evaluate_trajectory("بحث أمني عن ثغرة", answer, domain="sira")
    assert evaluation.domain == "sira"
    assert evaluation.status == "DONE"
    assert "multi_source_research" in evaluation.evidence_kinds
    assert "independent_domains" in evaluation.evidence_kinds
    assert evaluation.score >= 75


def test_sira_research_with_one_source_is_partial():
    evaluation = evaluate_trajectory("بحث", "مصدر واحد https://cisa.gov/advisory", domain="security_research")
    assert evaluation.status == "PARTIAL"
    assert "INSUFFICIENT_SOURCE_DIVERSITY" in evaluation.flags
