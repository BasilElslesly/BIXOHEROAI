"""حزمة تقييم BIXO (مجموعة تقييم حقيقية + مُشغّل تقييم حتمي).

هذه الحزمة **ليست تدريبًا**: لا تحتوي أي حلقة تدرّب نموذجًا ولا تعدّل أي
نسخة إنتاجية. هي فقط:

* ``evals.harvest`` — يبني مجموعة التقييم من بيانات BIXO الحقيقية (مسارات
  مسجَّلة + ذاكرة المالك) مع إخفاء إلزامي للأسرار.
* ``evals.runner`` — يشغّل حالات السلوك الحتمية ويقارن النتيجة الفعلية
  بالمتوقعة، بلا أي استدعاء نموذج.

سياسة البوابة موثقة في ``evals/README.md``.
"""

from __future__ import annotations

__all__ = ["CASES_DIR", "CORPUS_DIR", "REPORTS_DIR"]

from pathlib import Path

#: جذر حزمة التقييم.
EVALS_ROOT = Path(__file__).resolve().parent

#: مجلد الحالات القابلة للمراجعة البشرية.
CASES_DIR = EVALS_ROOT / "cases"

#: مجلد مجموعة التقييم المبنية من البيانات الحقيقية.
CORPUS_DIR = EVALS_ROOT / "corpus"

#: مجلد تقارير التقييم.
REPORTS_DIR = EVALS_ROOT / "reports"

#: ملف مهام مجموعة التقييم (JSONL).
TASKS_PATH = CORPUS_DIR / "tasks.jsonl"

__all__ = [
    "CASES_DIR",
    "CORPUS_DIR",
    "EVALS_ROOT",
    "REPORTS_DIR",
    "TASKS_PATH",
]
