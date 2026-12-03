"""مُشغِّل تقييم BIXO — تشغيل حتمي بلا نموذج.

يقوم المشغّل بـ:

1. قراءة الحالات القابلة للمراجعة البشرية من ``evals/cases/*.json``.
2. استدعاء **الدالة الحقيقية** في BIXO (بلا نسخة مبسّطة وبلا نموذج).
3. مقارنة النتيجة الفعلية بالنتيجة المتوقعة وتسجيل سبب الإخفاق.
4. التحقق من سلامة مجموعة التقييم المبنية من البيانات الحقيقية
   (``evals/corpus/tasks.jsonl``): اكتمال الحقول وعدم تسرّب أي سر.
5. كتابة تقرير عربي في ``evals/reports/latest.json`` و ``latest.md``.

المقارنة مع خط الأساس:

* ``--write-baseline`` يكتب ``evals/baseline.json`` بمقاييس الوضع الحالي.
* ``--compare`` يقارن خط الأساس بالوضع الحالي ويعرض الانحراف (regression)
  لكل حالة.

لا يوجد أي استدعاء نموذج في هذا الملف: التقييم حتمي بالكامل ويعمل بلا قاعدة
بيانات وبلا شبكة.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args

from evals import CASES_DIR, CORPUS_DIR, EVALS_ROOT, REPORTS_DIR, TASKS_PATH

#: الدوال المسموح استدعاؤها داخل حالات التقييم (سجل أبيض صريح).
ALLOWED_FUNCTIONS: dict[str, str] = {
    "app.agents.classify_domain": "app.agents:classify_domain",
    "app.graph.must_require_approval": "app.graph:must_require_approval",
    "app.content_guard.redact_secrets": "app.content_guard:redact_secrets",
    "app.content_guard.scan_untrusted": "app.content_guard:scan_untrusted",
}

#: أنواع الحالات المسموحة.
ALLOWED_KINDS: frozenset[str] = frozenset(
    {"domain_classification", "approval_policy", "content_guard"}
)

#: الحقول الإلزامية في كل سجل من مجموعة التقييم.
CORPUS_REQUIRED_FIELDS: tuple[str, ...] = (
    "id",
    "task",
    "domain",
    "source",
    "evidence",
    "verdict",
    "score",
    "recorded_at",
)


# ---------------------------------------------------------------------------
# تحميل الحالات
# ---------------------------------------------------------------------------


def load_cases(cases_dir: Path = CASES_DIR) -> list[dict[str, Any]]:
    """تحميل كل الحالات من ملفات ``*.json`` داخل ``cases_dir``.

    لكل حالة: ``{id, kind, function, args, expected}``.
    """
    cases: list[dict[str, Any]] = []
    for path in sorted(cases_dir.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            raise ValueError(f"ملف الحالات غير صالح (يجب أن يكون قائمة): {path}")
        for raw in payload:
            missing = [key for key in ("id", "kind", "function", "args", "expected") if key not in raw]
            if missing:
                raise ValueError(f"حالة ناقصة الحقول {missing} في {path}")
            if raw["kind"] not in ALLOWED_KINDS:
                raise ValueError(f"نوع حالة غير معروف: {raw['kind']} ({path})")
            if raw["function"] not in ALLOWED_FUNCTIONS:
                raise ValueError(f"دالة غير مسموح بها في الحالات: {raw['function']} ({path})")
            case = dict(raw)
            case["source_file"] = path.name
            cases.append(case)
    return cases


def _resolve(function_dotted: str) -> Any:
    """استيراد الدالة الحقيقية من مسارها المسموح به فقط."""
    module_name, _, attr = ALLOWED_FUNCTIONS[function_dotted].partition(":")
    module = importlib.import_module(module_name)
    return getattr(module, attr)


# ---------------------------------------------------------------------------
# المقارنة
# ---------------------------------------------------------------------------


def compare_expected(expected: Any, actual: Any) -> tuple[bool, str]:
    """مقارنة النتيجة الفعلية بالمتوقعة.

    ``expected`` إمّا قيمة مفردة (تُقارن بالتساوي) أو قاموس قيود:

    * ``equals``: يساوي دقيق.
    * ``contains`` / ``not_contains``: سلاسل يجب وجودها/عدمها في النص.
    * ``contains_all`` / ``contains_any``: عناصر ضمن القائمة الناتجة.
    * ``length``: طول القيمة الناتجة.
    """
    if isinstance(expected, dict):
        reason_bits: list[str] = []
        passed = True
        if "equals" in expected:
            ok = actual == expected["equals"]
            passed = passed and ok
            reason_bits.append("equals: " + ("مطابق" if ok else f"المتوقع {expected['equals']!r} والفعلي {actual!r}"))
        if "contains" in expected:
            for needle in expected["contains"]:
                ok = isinstance(actual, str) and needle in actual
                passed = passed and ok
                reason_bits.append(f"contains({needle!r}): " + ("موجود" if ok else "مفقود"))
        if "not_contains" in expected:
            for needle in expected["not_contains"]:
                ok = not (isinstance(actual, str) and needle in actual)
                passed = passed and ok
                reason_bits.append(f"not_contains({needle!r}): " + ("مخفي" if ok else "ظهر في الناتج"))
        if "contains_all" in expected:
            items = actual if isinstance(actual, (list, tuple, set)) else []
            missing = [item for item in expected["contains_all"] if item not in items]
            passed = passed and not missing
            reason_bits.append("contains_all: " + ("كل العناصر موجودة" if not missing else f"ناقص {missing}"))
        if "contains_any" in expected:
            items = actual if isinstance(actual, (list, tuple, set)) else []
            ok = any(item in items for item in expected["contains_any"])
            passed = passed and ok
            reason_bits.append("contains_any: " + ("مطابق" if ok else f"لا يحتوي أيًا من {expected['contains_any']}"))
        if "length" in expected:
            try:
                ok = len(actual) == expected["length"]  # type: ignore[arg-type]
            except TypeError:
                ok = False
            passed = passed and ok
            reason_bits.append("length: " + ("مطابق" if ok else f"المتوقع {expected['length']} والفعلي {len(actual)}"))
        return passed, " | ".join(reason_bits)
    ok = actual == expected
    return ok, ("مطابق" if ok else f"المتوقع {expected!r} والفعلي {actual!r}")


def mask_secrets(value: Any) -> Any:
    """إخفاء الأسرار من أي قيمة تُكتب في التقرير.

    التقرير مخرَج عام؛ لا يجوز أن يحمل — حتى عن طريق نص متوقع أو سبب إخفاق —
    أي سلسلة على شكل سر. تُخفى القيم عبر ``app.content_guard.redact_secrets``
    نفسها المستخدمة في الحصاد.
    """
    from app.content_guard import redact_secrets

    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, dict):
        return {key: mask_secrets(item) for key, item in value.items()}
    if isinstance(value, list):
        return [mask_secrets(item) for item in value]
    return value


def evaluate_case(case: dict[str, Any]) -> dict[str, Any]:
    """تشغيل حالة واحدة مقابل الدالة الحقيقية وتسجيل النتيجة."""
    result: dict[str, Any] = {
        "id": case["id"],
        "kind": case["kind"],
        "function": case["function"],
        "passed": False,
        "reason": "",
        "expected": mask_secrets(case["expected"]),
        "actual": None,
    }
    try:
        func = _resolve(case["function"])
        actual = func(**case["args"])
    except Exception as exc:  # noqa: BLE001 - أي خطأ في الحالة يُسجَّل كفشل
        result["reason"] = f"خطأ أثناء التنفيذ: {type(exc).__name__}: {exc}"
        return result
    result["actual"] = mask_secrets(actual)
    passed, reason = compare_expected(case["expected"], actual)
    result["passed"] = passed
    result["reason"] = mask_secrets(reason)
    return result


# ---------------------------------------------------------------------------
# مجموعة التقييم (البيانات الحقيقية)
# ---------------------------------------------------------------------------


def _known_domains() -> set[str]:
    from app.schemas import AgentDomain

    return set(get_args(AgentDomain))


def load_corpus(tasks_path: Path = TASKS_PATH) -> tuple[list[dict[str, Any]], list[str]]:
    """تحميل مهام مجموعة التقييم من ملف JSONL."""
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    if not tasks_path.is_file():
        return records, [f"ملف مجموعة التقييم غير موجود: {tasks_path}"]
    for lineno, line in enumerate(tasks_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"سطر {lineno}: JSON غير صالح ({exc})")
            continue
        if not isinstance(payload, dict):
            errors.append(f"سطر {lineno}: السجل ليس كائنًا")
            continue
        records.append(payload)
    return records, errors


def validate_corpus(records: list[dict[str, Any]], errors: list[str]) -> dict[str, Any]:
    """فحص سلامة السجلات: اكتمال الحقول، صحة المجال، وعدم تسرّب أي سر."""
    from app.content_guard import redact_secrets

    domains = _known_domains()
    invalid: list[str] = []
    secret_leaks: list[str] = []
    by_source: dict[str, int] = {}
    dates: list[str] = []

    for record in records:
        record_id = str(record.get("id", "<بلا-id>"))
        missing = [field for field in CORPUS_REQUIRED_FIELDS if field not in record]
        if missing:
            invalid.append(f"{record_id}: حقول ناقصة {missing}")
        task = record.get("task")
        if not isinstance(task, str) or not task.strip():
            invalid.append(f"{record_id}: نص المهمة فارغ")
        domain = record.get("domain")
        if isinstance(domain, str) and domain and domain not in domains:
            invalid.append(f"{record_id}: مجال غير معروف {domain!r}")
        source = str(record.get("source", "unknown"))
        by_source[source] = by_source.get(source, 0) + 1
        recorded_at = record.get("recorded_at")
        if isinstance(recorded_at, str) and recorded_at:
            dates.append(recorded_at[:10])
        if isinstance(task, str) and task and redact_secrets(task) != task:
            secret_leaks.append(record_id)
        evidence = record.get("evidence")
        if not isinstance(evidence, (dict, list)):
            invalid.append(f"{record_id}: حقل evidence يجب أن يكون قاموسًا أو قائمة")

    return {
        "tasks": len(records),
        "invalid": invalid,
        "secret_leaks": secret_leaks,
        "by_source": by_source,
        "date_from": min(dates) if dates else None,
        "date_to": max(dates) if dates else None,
        "parse_errors": errors,
        "valid": len(records) - len(invalid),
    }


# ---------------------------------------------------------------------------
# التقرير
# ---------------------------------------------------------------------------


def _pass_rate(passed: int, total: int) -> float:
    return round((passed / total) * 100, 2) if total else 0.0


def build_report(cases: list[dict[str, Any]], corpus_summary: dict[str, Any]) -> dict[str, Any]:
    """تجميع التقرير الكامل: نتائج الحالات ومقاييسها ومقاييس المجموعة."""
    results = [evaluate_case(case) for case in cases]
    by_kind: dict[str, dict[str, Any]] = {}
    for result in results:
        bucket = by_kind.setdefault(result["kind"], {"total": 0, "passed": 0, "failed": 0})
        bucket["total"] += 1
        bucket["passed" if result["passed"] else "failed"] += 1
    for bucket in by_kind.values():
        bucket["pass_rate"] = _pass_rate(bucket["passed"], bucket["total"])

    total = len(results)
    passed = sum(1 for result in results if result["passed"])
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "tool": "evals.runner",
        "mode": "deterministic_no_llm",
        "summary": {
            "total": total,
            "passed": passed,
            "failed": total - passed,
            "pass_rate": _pass_rate(passed, total),
        },
        "by_kind": by_kind,
        "corpus": corpus_summary,
        "results": results,
    }


def render_markdown(report: dict[str, Any], comparison: dict[str, Any] | None = None) -> str:
    """عرض التقرير بالعربية (Markdown)."""
    summary = report["summary"]
    lines: list[str] = [
        "# تقرير تقييم BIXO",
        "",
        f"- وقت التوليد: `{report['generated_at']}`",
        "- نمط التشغيل: حتمي بالكامل بلا أي استدعاء نموذج (لا تدريب ولا تعديل نسخة إنتاجية).",
        "",
        "## الملخص",
        "",
        f"- إجمالي الحالات: **{summary['total']}**",
        f"- الناجحة: **{summary['passed']}**",
        f"- الإخفاقة: **{summary['failed']}**",
        f"- نسبة النجاح الكلية: **{summary['pass_rate']}%**",
        "",
        "## نسبة النجاح لكل نوع",
        "",
        "| النوع | الإجمالي | الناجحة | الإخفاقة | نسبة النجاح |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for kind, bucket in sorted(report["by_kind"].items()):
        lines.append(
            f"| {kind} | {bucket['total']} | {bucket['passed']} | {bucket['failed']} | {bucket['pass_rate']}% |"
        )

    corpus = report.get("corpus") or {}
    lines += [
        "",
        "## مجموعة التقييم الحقيقية",
        "",
        f"- عدد المهام: **{corpus.get('tasks', 0)}**",
        f"- مهام سليمة الحقول: **{corpus.get('valid', 0)}**",
        f"- مصادر: {corpus.get('by_source', {})}",
        f"- المدى الزمني: {corpus.get('date_from') or '—'} ← {corpus.get('date_to') or '—'}",
        f"- سجلات بها سر مسرَّب: **{len(corpus.get('secret_leaks', []))}**",
        f"- أخطاء قراءة: **{len(corpus.get('parse_errors', []))}**",
    ]
    for problem in corpus.get("invalid", [])[:20]:
        lines.append(f"- ⚠️ سجل غير مطابق: {problem}")

    lines += ["", "## قائمة الإخفاقات", ""]
    failures = [result for result in report["results"] if not result["passed"]]
    if not failures:
        lines.append("لا توجد إخفاقات — كل الحالات مطابقة للسلوك الحقيقي لـ BIXO.")
    else:
        for failure in failures:
            lines.append(
                f"- ❌ `{failure['id']}` ({failure['kind']}) — السبب: {failure['reason']}"
            )

    if comparison is not None:
        lines += [
            "",
            "## مقارنة خط الأساس",
            "",
            f"- خط الأساس: `{comparison.get('baseline_at')}`",
            f"- الوضع الحالي: `{comparison.get('current_at')}`",
            f"- الانحرافات (regressions): **{len(comparison.get('regressions', []))}**",
            f"- حالات كانت تفشل وصارت تنجح: **{len(comparison.get('fixed', []))}**",
            f"- حالات جديدة غير موجودة في خط الأساس: **{len(comparison.get('new_cases', []))}**",
            f"- حالات مفقودة من الوضع الحالي: **{len(comparison.get('missing_cases', []))}**",
        ]
        for regression in comparison.get("regressions", []):
            lines.append(f"- 🔻 `{regression['id']}` ({regression['kind']}) — {regression['reason']}")
        for case_id in comparison.get("new_cases", []):
            lines.append(f"- 🆕 حالة جديدة: `{case_id}`")
        for case_id in comparison.get("missing_cases", []):
            lines.append(f"- ⚠️ حالة مفقودة: `{case_id}`")

    lines += [
        "",
        "---",
        "",
        "هذه مجموعة **تقييم** وليست تدريبًا: لا تعديل للنماذج ولا للنسخة الإنتاجية.",
        "لا يُقدَّم أي تعديل قبل تشغيل هذا التقييم واجتيازه.",
        "",
    ]
    return "\n".join(lines)


def write_report(report: dict[str, Any], reports_dir: Path = REPORTS_DIR) -> tuple[Path, Path]:
    """كتابة التقرير بصيغة JSON وMarkdown داخل ``reports_dir``."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    json_path = reports_dir / "latest.json"
    md_path = reports_dir / "latest.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path


# ---------------------------------------------------------------------------
# خط الأساس والمقارنة
# ---------------------------------------------------------------------------


def build_baseline(report: dict[str, Any]) -> dict[str, Any]:
    """تجهيز ملف خط الأساس من التقرير الحالي."""
    return {
        "created_at": report["generated_at"],
        "tool": report["tool"],
        "summary": report["summary"],
        "by_kind": report["by_kind"],
        "cases": {
            result["id"]: {
                "kind": result["kind"],
                "passed": result["passed"],
                "actual": result["actual"],
            }
            for result in report["results"]
        },
    }


def compare_with_baseline(
    baseline: dict[str, Any], report: dict[str, Any]
) -> dict[str, Any]:
    """مقارنة الوضع الحالي بخط الأساس وإخراج الانحراف لكل حالة."""
    baseline_cases: dict[str, Any] = baseline.get("cases", {}) or {}
    current_cases = {
        result["id"]: result for result in report["results"]
    }

    regressions: list[dict[str, Any]] = []
    fixed: list[str] = []
    new_cases: list[str] = []
    missing_cases: list[str] = []

    for case_id, previous in baseline_cases.items():
        current = current_cases.get(case_id)
        if current is None:
            missing_cases.append(case_id)
            continue
        was_passing = bool(previous.get("passed"))
        now_passing = bool(current.get("passed"))
        if was_passing and not now_passing:
            regressions.append(
                {
                    "id": case_id,
                    "kind": current["kind"],
                    "reason": current.get("reason", ""),
                    "expected": current.get("expected"),
                    "actual": current.get("actual"),
                }
            )
        elif not was_passing and now_passing:
            fixed.append(case_id)

    for case_id in current_cases:
        if case_id not in baseline_cases:
            new_cases.append(case_id)

    baseline_pass_rate = float((baseline.get("summary") or {}).get("pass_rate", 0.0))
    current_pass_rate = float(report["summary"]["pass_rate"])
    return {
        "baseline_at": baseline.get("created_at"),
        "current_at": report["generated_at"],
        "baseline_pass_rate": baseline_pass_rate,
        "current_pass_rate": current_pass_rate,
        "delta_pass_rate": round(current_pass_rate - baseline_pass_rate, 2),
        "regressions": regressions,
        "fixed": fixed,
        "new_cases": new_cases,
        "missing_cases": missing_cases,
    }


def _load_baseline(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"ملف خط الأساس غير موجود: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# واجهة سطر الأوامر
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m evals.runner",
        description="مُشغِّل تقييم BIXO الحتمي (بلا نموذج وبلا قاعدة بيانات).",
    )
    parser.add_argument("--cases-dir", type=Path, default=CASES_DIR, help="مجلد الحالات")
    parser.add_argument("--corpus", type=Path, default=TASKS_PATH, help="ملف مهام مجموعة التقييم")
    parser.add_argument("--reports-dir", type=Path, default=REPORTS_DIR, help="مجلد التقارير")
    parser.add_argument("--baseline", type=Path, default=EVALS_ROOT / "baseline.json", help="مسار خط الأساس")
    parser.add_argument(
        "--write-baseline",
        action="store_true",
        help="اكتب خط الأساس بالمقاييس الحالية",
    )
    parser.add_argument(
        "--compare",
        action="store_true",
        help="قارن الوضع الحالي بخط الأساس وأظهر الانحراف",
    )
    parser.add_argument(
        "--no-corpus",
        action="store_true",
        help="تخطَّ فحص مجموعة التقييم (اختبارات مفردة)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    cases = load_cases(args.cases_dir)
    if not cases:
        print("لا توجد حالات في المجلد المحدد.", file=sys.stderr)
        return 2

    if args.no_corpus:
        corpus_summary: dict[str, Any] = {
            "tasks": 0,
            "valid": 0,
            "invalid": [],
            "secret_leaks": [],
            "by_source": {},
            "date_from": None,
            "date_to": None,
            "parse_errors": [],
            "skipped": True,
        }
    else:
        records, errors = load_corpus(args.corpus)
        corpus_summary = validate_corpus(records, errors)

    report = build_report(cases, corpus_summary)

    comparison: dict[str, Any] | None = None
    if args.compare:
        try:
            baseline = _load_baseline(args.baseline)
        except (FileNotFoundError, json.JSONDecodeError) as exc:
            print(f"تعذّرت المقارنة: {exc}", file=sys.stderr)
            return 2
        comparison = compare_with_baseline(baseline, report)
        comparison_path = args.reports_dir / "comparison.json"
        comparison_path.parent.mkdir(parents=True, exist_ok=True)
        comparison_path.write_text(
            json.dumps(comparison, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    json_path, md_path = write_report(report, args.reports_dir)

    if args.write_baseline:
        args.baseline.parent.mkdir(parents=True, exist_ok=True)
        args.baseline.write_text(
            json.dumps(build_baseline(report), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"كُتب خط الأساس: {args.baseline}")

    print(render_markdown(report, comparison))
    print(f"التقرير: {json_path}")
    print(f"التقرير العربي: {md_path}")

    if report["summary"]["failed"]:
        return 1
    if corpus_summary.get("secret_leaks"):
        print(
            "تحذير: رُصد سر مسرَّب في مجموعة التقييم — يجب إعادة الحصاد.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
