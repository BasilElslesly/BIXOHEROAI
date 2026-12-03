"""اختبارات مجموعة تقييم BIXO ومُشغِّل التقييم.

تعمل هذه الاختبارات **بلا قاعدة بيانات وبلا شبكة**: كل ما تفعله هو قراءة
ملفات محلية واستدعاء دوال BIXO الحقيقية (تصنيف المجال، سياسة الموافقة،
حارس المحتوى) على حتمية كاملة.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from evals import CASES_DIR, TASKS_PATH
from evals import harvest as harvest_module
from evals import runner as runner_module

#: كل الحالات المعروضة في ``evals/cases/*.json``.
ALL_CASES = runner_module.load_cases(CASES_DIR)

#: الحد الأدنى لعدد الحالات المطلوبة في التسليم.
MIN_CASES = 24


def _case_id(case: dict) -> str:
    return str(case["id"])


def _write_case(path: Path, case: dict) -> None:
    path.write_text(json.dumps([case], ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# 1) كل حالة في evals/cases تُنفَّذ فعليًا على الدوال الحقيقية
# ---------------------------------------------------------------------------


def test_cases_count_meets_minimum() -> None:
    """المجموعة تحتوي عددًا كافيًا من الحالات الحقيقية."""
    assert len(ALL_CASES) >= MIN_CASES


def test_case_ids_are_unique_and_kinds_are_known() -> None:
    """كل حالة لها معرّف فريد ونوع معروف."""
    ids = [_case_id(case) for case in ALL_CASES]
    assert len(ids) == len(set(ids)), "there are duplicate case ids"
    for case in ALL_CASES:
        assert case["kind"] in runner_module.ALLOWED_KINDS
        assert case["function"] in runner_module.ALLOWED_FUNCTIONS


@pytest.mark.parametrize("case", ALL_CASES, ids=_case_id)
def test_case_executes_against_real_function(case: dict) -> None:
    """تنفيذ كل حالة على الدالة الحقيقية ومقارنتها بالمتوقع."""
    result = runner_module.evaluate_case(case)
    assert result["passed"], (
        f"failure in {case['id']} — expected {case['expected']!r} got {result['actual']!r} "
        f"({result['reason']})"
    )


def test_cases_cover_all_three_kinds() -> None:
    """التغطية تشمل الأنواع الثلاثة المطلوبة."""
    kinds = {case["kind"] for case in ALL_CASES}
    assert kinds == {"domain_classification", "approval_policy", "content_guard"}


# ---------------------------------------------------------------------------
# 2) الحصّاد: إخفاء الأسرار إلزامي
# ---------------------------------------------------------------------------


def _fake_trajectory(root: Path, task: str, filename: str = "120000-100.json") -> Path:
    day_dir = root / "2026-11-21"
    day_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "task": task,
        "domain": "coding",
        "status": "DONE",
        "attempts": 1,
        "steps": [{"role": "implementation", "attempt": None, "chars": 10}],
        "evidence_kinds": ["tests_passed"],
        "flags": [],
        "score": 90,
        "verdict": "strong",
        "evaluated_at": "2026-11-21T12:00:00+00:00",
    }
    path = day_dir / filename
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def test_harvest_redacts_secret_from_trajectory(tmp_path: Path) -> None:
    """الحصّاد يخفي المفتاح المشوّه قبل كتابة ملف المجموعة."""
    secret = "sk-ant-DUMMYDUMMYdummy1234"
    trajectory_root = tmp_path / "trajectory"
    _fake_trajectory(trajectory_root, f"شغّل الاختباراتBasket والمفتاح {secret}")

    out_path = tmp_path / "tasks.jsonl"
    stats = harvest_module.harvest(out_path, trajectory_root=trajectory_root)

    assert stats.written == 1
    assert stats.redacted_fields >= 1
    content = out_path.read_text(encoding="utf-8")
    assert secret not in content
    assert "sk-ant-" not in content
    assert "[BIXO_REDACTED]" in content

    record = json.loads(content.splitlines()[0])
    assert record["task"].endswith("[BIXO_REDACTED]")
    # النص المخزَّن نظيف تمامًا: إعادة الإخفاء لا تغيّره.
    from app.content_guard import redact_secrets

    assert redact_secrets(record["task"]) == record["task"]


def test_harvest_rejects_broken_records(tmp_path: Path) -> None:
    """السجلات التالفة تُرفض وتُسجَّل كأسباب رفض لا كسجلات صامتة."""
    trajectory_root = tmp_path / "trajectory"
    day_dir = trajectory_root / "2026-11-21"
    day_dir.mkdir(parents=True, exist_ok=True)
    (day_dir / "broken.json").write_text("{not json", encoding="utf-8")
    (day_dir / "empty.json").write_text(
        json.dumps({"task": "", "score": 10}), encoding="utf-8"
    )
    _fake_trajectory(trajectory_root, "مهمة صحيحة", filename="ok.json")

    out_path = tmp_path / "tasks.jsonl"
    stats = harvest_module.harvest(out_path, trajectory_root=trajectory_root)

    assert stats.written == 1
    assert len(stats.rejected) == 2
    records = [json.loads(line) for line in out_path.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 1
    assert records[0]["source"] == "trajectory"


def test_harvest_without_database_is_successful(tmp_path: Path) -> None:
    """الحصاد يعمل بلا قاعدة بيانات (الذاكرة_manual فقط)."""
    trajectory_root = tmp_path / "trajectory"
    _fake_trajectory(trajectory_root, "مهمة بلا سر")
    out_path = tmp_path / "tasks.jsonl"

    stats = harvest_module.harvest(
        out_path, trajectory_root=trajectory_root, include_memory=False
    )
    assert stats.written == 1
    assert stats.memory_error is None
    assert out_path.is_file()


def test_harvest_memory_failure_is_reported_not_fatal(tmp_path: Path) -> None:
    """فشل الاتصال بالقاعدة (محلي غير موجود) لا يُسقط الحصاد."""
    trajectory_root = tmp_path / "trajectory"
    _fake_trajectory(trajectory_root, "مهمة حقيقية")
    out_path = tmp_path / "tasks.jsonl"

    stats = harvest_module.harvest(
        out_path,
        trajectory_root=trajectory_root,
        include_memory=True,
        database_url="postgresql:///bixo_missing_db_for_test?user=nosuchuser",
    )
    assert stats.written == 1
    assert stats.memory_error is not None
    assert out_path.is_file()


# ---------------------------------------------------------------------------
# 3) المُشغِّل: تقرير + خط أساس
# ---------------------------------------------------------------------------


def test_runner_writes_report_and_baseline(tmp_path: Path) -> None:
    """المُشغِّل ينتج تقريرًا ويحفظ خط الأساس في المسار المطلوب."""
    reports_dir = tmp_path / "reports"
    baseline_path = tmp_path / "baseline.json"

    exit_code = runner_module.main(
        [
            "--cases-dir",
            str(CASES_DIR),
            "--corpus",
            str(TASKS_PATH),
            "--reports-dir",
            str(reports_dir),
            "--baseline",
            str(baseline_path),
            "--write-baseline",
        ]
    )
    assert exit_code == 0

    json_report = reports_dir / "latest.json"
    md_report = reports_dir / "latest.md"
    assert json_report.is_file()
    assert md_report.is_file()
    assert baseline_path.is_file()

    report = json.loads(json_report.read_text(encoding="utf-8"))
    assert report["summary"]["failed"] == 0
    assert report["summary"]["total"] == len(ALL_CASES)
    assert report["mode"] == "deterministic_no_llm"
    assert set(report["by_kind"]) == {"domain_classification", "approval_policy", "content_guard"}

    markdown = md_report.read_text(encoding="utf-8")
    assert "تقرير تقييم BIXO" in markdown
    assert "مجموعة **تقييم** وليست تدريبًا" in markdown

    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    assert baseline["summary"]["total"] == len(ALL_CASES)
    assert len(baseline["cases"]) == len(ALL_CASES)


def test_runner_reports_failure_and_non_zero_exit(tmp_path: Path) -> None:
    """حالة متعمَّدة خاطئة تُسجَّل كإخفاق وتُرجع رمز خروج غير صفري."""
    cases_dir = tmp_path / "cases"
    cases_dir.mkdir(parents=True)
    _write_case(
        cases_dir / "broken.json",
        {
            "id": "dc-broken-expected",
            "kind": "domain_classification",
            "function": "app.agents.classify_domain",
            "args": {"message": "اكتب دالة بايثون"},
            "expected": "not-a-real-domain",
        },
    )

    exit_code = runner_module.main(
        [
            "--cases-dir",
            str(cases_dir),
            "--no-corpus",
            "--reports-dir",
            str(tmp_path / "reports"),
        ]
    )
    assert exit_code == 1
    report = json.loads((tmp_path / "reports" / "latest.json").read_text(encoding="utf-8"))
    assert report["summary"]["failed"] == 1
    failure = report["results"][0]
    assert failure["id"] == "dc-broken-expected"
    assert failure["reason"]


def test_compare_with_baseline_detects_regression() -> None:
    """المقارنة تُظهر الانحراف لكل حالة (regression) عند فشل حالة كانت ناجحة."""
    cases = [dict(case) for case in ALL_CASES]
    baseline_report = runner_module.build_report(cases, {})
    baseline = runner_module.build_baseline(baseline_report)

    # نُفس الحالة لكن الدالة الحقيقية تُعيد قيمة مخالفة للمتوقع.
    broken = [dict(case) for case in cases]
    broken[0] = dict(broken[0])
    broken[0]["expected"] = "definitely-not-the-real-domain"
    current_report = runner_module.build_report(broken, {})

    comparison = runner_module.compare_with_baseline(baseline, current_report)
    assert len(comparison["regressions"]) == 1
    assert comparison["regressions"][0]["id"] == cases[0]["id"]
    assert comparison["delta_pass_rate"] < 0
    assert comparison["fixed"] == []


def test_compare_with_baseline_detects_new_and_missing_cases() -> None:
    """المقارنة تُظهر الحالات الجديدة والمفقودة."""
    cases = [dict(case) for case in ALL_CASES]
    baseline = runner_module.build_baseline(runner_module.build_report(cases, {}))

    subset = [dict(case) for case in cases if case["id"] != cases[-1]["id"]]
    current = runner_module.build_report(subset, {})
    comparison = runner_module.compare_with_baseline(baseline, current)
    assert comparison["missing_cases"] == [cases[-1]["id"]]

    extra = [dict(case) for case in cases]
    extra.append(
        {
            "id": "dc-extra-case",
            "kind": "domain_classification",
            "function": "app.agents.classify_domain",
            "args": {"message": "اكتب كود بايثون"},
            "expected": "coding",
        }
    )
    current = runner_module.build_report(extra, {})
    comparison = runner_module.compare_with_baseline(baseline, current)
    assert comparison["new_cases"] == ["dc-extra-case"]


# ---------------------------------------------------------------------------
# 4) سلامة مجموعة التقييم الحقيقية
# ---------------------------------------------------------------------------


def test_corpus_records_are_complete_and_secret_free() -> None:
    """مجموعة التقييم الحقيقية مكتملة الحقول وخالية من الأسرار."""
    records, errors = runner_module.load_corpus(TASKS_PATH)
    assert errors == []
    assert records, "corpus must not be empty"

    summary = runner_module.validate_corpus(records, errors)
    assert summary["invalid"] == []
    assert summary["secret_leaks"] == []
    assert summary["valid"] == len(records)
    assert summary["by_source"]


def test_corpus_validation_flags_a_leaked_secret(tmp_path: Path) -> None:
    """الفحص يكتشف تسرّب سر لو دخل المجموعة خطأً."""
    leaky = {
        "id": "traj-1",
        "task": "مفتاح sk-ant-DUMMYDUMMYdummy1234",
        "domain": "coding",
        "source": "trajectory",
        "evidence": {"kinds": [], "flags": [], "attempts": 1, "status": "DONE"},
        "verdict": "strong",
        "score": 90,
        "recorded_at": "2026-11-21T12:00:00+00:00",
    }
    summary = runner_module.validate_corpus([leaky], [])
    assert summary["secret_leaks"] == ["traj-1"]
