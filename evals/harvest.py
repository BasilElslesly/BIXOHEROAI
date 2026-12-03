"""حصاد مجموعة تقييم BIXO من البيانات الحقيقية.

مصدران:

1. **مسارات المسجَّلة**: ``data/trajectory/<YYYY-MM-DD>/*.json`` — كل ملف ناتج
   من :func:`app.trajectory_eval.evaluate_trajectory` ويحتوي
   ``task/status/attempts/steps/evidence_kinds/flags/score/verdict``.
2. **ذاكرة المالك**: صفوف ``bixo_memories`` في PostgreSQL (حصاد يدوي اختياري
   فقط عبر ``--include-memory``)، لأن قراءة القاعدة لا تبرَّر في التشغيل
   اليومي.

المخرج: ``evals/corpus/tasks.jsonl`` — سطر JSON لكل مهمة حقيقية:

``{id, task, domain, source, evidence, verdict, score, recorded_at}``

**قاعدة غير قابلة للكسر**: كل نص يمرّ على ``app.content_guard.redact_secrets``
قبل كتابته. لا يُكتب سر ولا مقطع منه.

إعادة البناء:

.. code-block:: bash

    PYTHONPATH=.:core/agent-orchestrator python -m evals.harvest
    PYTHONPATH=.:core/agent-orchestrator python -m evals.harvest --include-memory

هذه أداة **تقييم** لا تدريب: لا تغيّر أي نموذج ولا أي نسخة إنتاجية.
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals import EVALS_ROOT, TASKS_PATH

#: جذر مسارات المسجَّلة داخل المستودع.
DEFAULT_TRAJECTORY_ROOT = EVALS_ROOT.parent / "data" / "trajectory"

#: رابط القاعدة الافتراضي عند عدم ضبط ``BIXOHEROAI_DATABASE_URL``.
DEFAULT_DATABASE_URL = "postgresql:///bixoheroai_orchestrator?user=basil"

#: الحد الأقصى لعدد صفوف الذاكرة في الحصاد اليدوي.
DEFAULT_MEMORY_LIMIT = 500

#: أنواع الذاكرة التي تُعتبر "مهمة حقيقية" قابلة للتقييم.
MEMORY_TYPES: tuple[str, ...] = ("task", "project")


@dataclass
class HarvestStats:
    """إحصاء حصاد المجموعة."""

    written: int = 0
    from_trajectory: int = 0
    from_memory: int = 0
    rejected: list[str] = field(default_factory=list)
    redacted_fields: int = 0
    date_from: str | None = None
    date_to: str | None = None
    sources: list[str] = field(default_factory=list)
    memory_error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "written": self.written,
            "from_trajectory": self.from_trajectory,
            "from_memory": self.from_memory,
            "rejected": list(self.rejected),
            "redacted_fields": self.redacted_fields,
            "date_from": self.date_from,
            "date_to": self.date_to,
            "sources": list(self.sources),
            "memory_error": self.memory_error,
        }


def _redact(text: str, stats: HarvestStats) -> str:
    """إخفاء الأسرار من نص مع تسجيل عدد النصوص التي غيّرت."""
    from app.content_guard import redact_secrets

    if not isinstance(text, str) or not text:
        return ""
    redacted = redact_secrets(text)
    if redacted != text:
        stats.redacted_fields += 1
    return redacted


def _record(
    *,
    record_id: str,
    task: str,
    domain: str,
    source: str,
    evidence: dict[str, Any],
    verdict: str,
    score: int | float | None,
    recorded_at: str | None,
    stats: HarvestStats,
) -> dict[str, Any]:
    """بناء سجل مجموعة تقييم بعد إخفاء الأسرار من كل نص فيه."""
    return {
        "id": _redact(record_id, stats),
        "task": _redact(task, stats),
        "domain": _redact(str(domain or "general"), stats),
        "source": _redact(source, stats),
        "evidence": {
            "kinds": list(evidence.get("kinds") or []),
            "flags": list(evidence.get("flags") or []),
            "attempts": evidence.get("attempts"),
            "status": evidence.get("status"),
        },
        "verdict": _redact(str(verdict or "unreviewed"), stats),
        "score": score,
        "recorded_at": recorded_at,
    }


# ---------------------------------------------------------------------------
# المصدر 1: المسارات المسجَّلة
# ---------------------------------------------------------------------------


def harvest_trajectory(root: Path, stats: HarvestStats) -> list[dict[str, Any]]:
    """قراءة ``root/<YYYY-MM-DD>/*.json`` وبناء سجلات مجموعة التقييم."""
    records: list[dict[str, Any]] = []
    if not root.is_dir():
        stats.rejected.append(f"مجلد المسارات غير موجود: {root}")
        return records

    for day_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        day = day_dir.name
        for path in sorted(day_dir.glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                stats.rejected.append(f"{path}: تعذّرت القراءة ({exc})")
                continue
            if not isinstance(payload, dict):
                stats.rejected.append(f"{path}: المحتوى ليس كائن JSON")
                continue
            task = payload.get("task")
            if not isinstance(task, str) or not task.strip():
                stats.rejected.append(f"{path}: لا توجد نص مهمة")
                continue
            record = _record(
                record_id=f"traj-{day}-{path.stem}",
                task=task,
                domain=str(payload.get("domain") or "general"),
                source="trajectory",
                evidence={
                    "kinds": payload.get("evidence_kinds") or [],
                    "flags": payload.get("flags") or [],
                    "attempts": payload.get("attempts"),
                    "status": payload.get("status"),
                },
                verdict=str(payload.get("verdict") or "unreviewed"),
                score=payload.get("score"),
                recorded_at=str(payload.get("evaluated_at") or day),
                stats=stats,
            )
            records.append(record)
            stats.written += 1
            stats.from_trajectory += 1
            stats.sources.append(f"trajectory:{day}")
    return records


# ---------------------------------------------------------------------------
# المصدر 2: ذاكرة المالك (حصاد يدوي فقط)
# ---------------------------------------------------------------------------


def harvest_memory(
    database_url: str,
    stats: HarvestStats,
    limit: int = DEFAULT_MEMORY_LIMIT,
) -> list[dict[str, Any]]:
    """قراءة صفوف ``bixo_memories`` للقراءة فقط وبناء سجلات مجموعة التقييم.

    أي فشل في الاتصال أو الاستعلام لا يُسقط الحصاد: يُسجَّل كرسالة ويُتخطّى.
    """
    records: list[dict[str, Any]] = []
    try:
        import psycopg
        from psycopg.rows import dict_row
    except Exception as exc:  # noqa: BLE001 - اعتماد اختياري
        stats.memory_error = f"psycopg غير متاح: {exc}"
        return records

    try:
        with psycopg.connect(database_url, row_factory=dict_row) as conn:
            # قراءة فقط: لا يمكن للجلسة أن تكتب حتى بالخطأ.
            conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, memory_type, title, content, metadata, created_at "
                    "FROM bixo_memories "
                    "WHERE metadata->>'lesson' = 'trajectory_evaluation' "
                    "   OR memory_type = ANY(%s) "
                    "ORDER BY created_at DESC LIMIT %s",
                    (list(MEMORY_TYPES), max(1, min(int(limit), 5000))),
                )
                rows = cur.fetchall()
    except Exception as exc:  # noqa: BLE001 - الحصاد اليدوي متسامح
        stats.memory_error = f"تعذّرت القراءة من القاعدة: {type(exc).__name__}: {exc}"
        return records

    for row in rows:
        metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        title = str(row.get("title") or "").strip()
        content = str(row.get("content") or "").strip()
        task = title or content[:400]
        if not task:
            stats.rejected.append(f"mem-{row.get('id')}: لا يوجد نص مهمة")
            continue
        created_at = row.get("created_at")
        record = _record(
            record_id=f"mem-{row.get('id')}",
            task=task,
            domain=str(metadata.get("domain") or "general"),
            source="memory",
            evidence={
                "kinds": metadata.get("evidence_kinds") or [],
                "flags": metadata.get("flags") or [],
                "attempts": metadata.get("attempts"),
                "status": metadata.get("status"),
            },
            verdict=str(metadata.get("verdict") or "unreviewed"),
            score=metadata.get("score"),
            recorded_at=created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at or ""),
            stats=stats,
        )
        records.append(record)
        stats.written += 1
        stats.from_memory += 1
        stats.sources.append("memory:bixo_memories")
    return records


# ---------------------------------------------------------------------------
# الحصاد الكامل
# ---------------------------------------------------------------------------


def harvest(
    output_path: Path = TASKS_PATH,
    *,
    trajectory_root: Path = DEFAULT_TRAJECTORY_ROOT,
    include_memory: bool = False,
    database_url: str | None = None,
    memory_limit: int = DEFAULT_MEMORY_LIMIT,
) -> HarvestStats:
    """بناء مجموعة التقييم وكتابتها في ``output_path`` (JSONL).

    قابل لإعادة البناء: تشغيل نفس الأمر ينتج نفس المحتوى (المصادر متطابقة).
    """
    stats = HarvestStats()
    records = harvest_trajectory(trajectory_root, stats)

    if include_memory:
        url = database_url or os.environ.get("BIXOHEROAI_DATABASE_URL") or DEFAULT_DATABASE_URL
        records.extend(harvest_memory(url, stats, limit=memory_limit))
    else:
        stats.sources.append("memory:skipped(manual-only)")

    dates = sorted(record["recorded_at"][:10] for record in records if record.get("recorded_at"))
    stats.date_from = dates[0] if dates else None
    stats.date_to = dates[-1] if dates else None

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return stats


def _print_summary(stats: HarvestStats, output_path: Path) -> None:
    print("حصاد مجموعة تقييم BIXO")
    print(f"- الملف الناتج: {output_path}")
    print(f"- إجمالي السجلات: {stats.written}")
    print(f"- من المسارات المسجَّلة: {stats.from_trajectory}")
    print(f"- من ذاكرة المالك: {stats.from_memory}")
    print(f"- نصوص تم إخفاء أسرارها: {stats.redacted_fields}")
    print(f"- المدى الزمني: {stats.date_from or '—'} ← {stats.date_to or '—'}")
    print(f"- المصادر: {', '.join(sorted(set(stats.sources))) or '—'}")
    if stats.memory_error:
        print(f"- تعذّر حصاد الذاكرة: {stats.memory_error}")
    if stats.rejected:
        print(f"- سجلات مرفوضة: {len(stats.rejected)}")
        for problem in stats.rejected[:20]:
            print(f"  • {problem}")
    else:
        print("- سجلات مرفوضة: 0")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m evals.harvest",
        description="بناء مجموعة تقييم BIXO من بيانات المسارات والذاكرة الحقيقية.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=TASKS_PATH,
        help="مسار ملف المهام الناتج (JSONL)",
    )
    parser.add_argument(
        "--trajectory-root",
        type=Path,
        default=DEFAULT_TRAJECTORY_ROOT,
        help="جذر مسارات المسجَّلة",
    )
    parser.add_argument(
        "--include-memory",
        action="store_true",
        help="حصاد صفوف ذاكرة المالك من PostgreSQL (حصاد يدوي فقط)",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="رابط قاعدة البيانات (افتراضيًا BIXOHEROAI_DATABASE_URL أو الرابط المحلي)",
    )
    parser.add_argument(
        "--memory-limit",
        type=int,
        default=DEFAULT_MEMORY_LIMIT,
        help="الحد الأقصى لعدد صفوف الذاكرة",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    stats = harvest(
        args.out,
        trajectory_root=args.trajectory_root,
        include_memory=args.include_memory,
        database_url=args.database_url,
        memory_limit=args.memory_limit,
    )
    _print_summary(stats, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
