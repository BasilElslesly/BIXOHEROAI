"""Trajectory evaluation for BIXO runs (Hermes-inspired, MIT reference).

Hermes Agent (NousResearch/hermes-agent) records every run as a trajectory —
an ordered, redactable sequence of steps with tool evidence — and evaluates
runs from that record instead of trusting the final prose. This module ports
that discipline to BIXO:

- ``build_trajectory`` converts a finished run report (a development-team
  combined report or a single answer) into a Hermes-style trajectory.
- ``evaluate_trajectory`` scores it deterministically from markers and tool
  evidence only — no LLM judgment, no unverifiable claims.
- ``persist_trajectory_evaluation`` writes the trajectory JSONL record to
  ``data/trajectory/`` and stores the evaluation as a retrievable lesson
  memory, feeding BIXO's learning loop.

Invariants:
- Evaluation is deterministic and evidence-based; the report remains attributed
  evidence ("as reported by tools"), never re-labeled as a re-verified fact.
- Persistence is best-effort: it must never break the owner's reply.
- Read-only: evaluation never mutates source or triggers actions.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from app.memory import save_memory

logger = logging.getLogger(__name__)

TRAJECTORY_ROOT = Path("/home/basil/BIXOHEROAI/data/trajectory")
MAX_STEP_CHARS = 6000

# Hermes-style report sections produced by BIXO's development team.
SECTION_HEADERS: dict[str, str] = {
    "تخطيط مدير المشروع": "pm_plan",
    "البحث الفني": "research",
    "تنفيذ Development Agent": "implementation",
    "مراجعة Code Review Agent المستقلة": "review",
    "إغلاق مدير المشروع": "pm_closeout",
}
SECTION_RE = re.compile(
    r"^##\s+(" + "|".join(re.escape(h) for h in SECTION_HEADERS) + r")\s*$",
    re.MULTILINE,
)
ATTEMPT_RE = re.compile(r"Attempt (\d+)\s*:")

# Tool evidence patterns: each hit is a distinct kind of verifiable claim.
EVIDENCE_PATTERNS: dict[str, re.Pattern[str]] = {
    "tests_passed": re.compile(r"tests?\s*=\s*PASSED", re.IGNORECASE),
    "tests_failed": re.compile(r"tests?\s*=\s*FAILED", re.IGNORECASE),
    "exit_zero": re.compile(r"exit\s*=\s*0\b"),
    "pytest_report": re.compile(r"\b\d+\s+passed\b|\bpytest\b"),
    "http_status": re.compile(r"HTTP:?\s*\d{3}\b"),
    "status_marker": re.compile(r"\[\[BIXO_STATUS:\s*(DONE|BLOCKED|RETRY)\]\]"),
    "review_marker": re.compile(r"\[\[BIXO_REVIEW:\s*(APPROVED|CHANGES)\]\]"),
    "source_file": re.compile(r"(?:app|apps|tests|docs|core)/[\w./-]+\.(?:py|md|json|service|html)"),
    "patch_applied": re.compile(r"\bpatch\b|Unified Diff|apply_bixo", re.IGNORECASE),
}

DONE_MARKER = "[[BIXO_STATUS: DONE]]"
BLOCKED_MARKER = "[[BIXO_STATUS: BLOCKED]]"
REVIEW_APPROVED_MARKER = "[[BIXO_REVIEW: APPROVED]]"
REVIEW_CHANGES_MARKER = "[[BIXO_REVIEW: CHANGES]]"


@dataclass
class TrajectoryStep:
    role: str
    content: str
    attempt: int | None = None


@dataclass
class TrajectoryEvaluation:
    task: str
    status: str
    attempts: int
    domain: str = "coding"
    steps: list[TrajectoryStep] = field(default_factory=list)
    evidence_kinds: list[str] = field(default_factory=list)
    evidence_hits: int = 0
    flags: list[str] = field(default_factory=list)
    score: int = 0
    verdict: str = "unknown"
    reviewed_report: str = "unreviewed"

    def to_dict(self) -> dict:
        return {
            "task": self.task[:1500],
            "domain": self.domain,
            "status": self.status,
            "attempts": self.attempts,
            "steps": [
                {"role": s.role, "attempt": s.attempt, "chars": len(s.content)}
                for s in self.steps
            ],
            "evidence_kinds": self.evidence_kinds,
            "evidence_hits": self.evidence_hits,
            "flags": self.flags,
            "score": self.score,
            "verdict": self.verdict,
            "reviewed_report": self.reviewed_report,
            "evaluated_at": datetime.now(UTC).isoformat(),
        }


def parse_report_sections(answer: str) -> list[TrajectoryStep]:
    """Split a development-team report into ordered steps; plain answers -> one step."""
    matches = list(SECTION_RE.finditer(answer))
    if not matches:
        return [TrajectoryStep(role="run_report", content=answer)]
    steps: list[TrajectoryStep] = []
    bounds: list[tuple[str, int, int]] = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(answer)
        bounds.append((SECTION_HEADERS[match.group(1)], match.start(), end))
    for role, start, end in bounds:
        steps.append(TrajectoryStep(role=role, content=answer[start:end][:MAX_STEP_CHARS]))
    return steps


def _count_attempts(answer: str) -> int:
    markers = ATTEMPT_RE.findall(answer)
    return max((int(n) for n in markers), default=1)


def _evidence(answer: str) -> tuple[list[str], int]:
    kinds = [name for name, pattern in EVIDENCE_PATTERNS.items() if pattern.search(answer)]
    return kinds, len(kinds)


def evaluate_trajectory(task: str, answer: str, domain: str = "coding") -> TrajectoryEvaluation:
    """Deterministic evidence evaluation for coding and source-backed research runs."""
    domain = (domain or "coding").strip().casefold()
    steps = parse_report_sections(answer)
    attempts = _count_attempts(answer)
    evidence, _ = _evidence(answer)
    research_urls = sorted(set(re.findall(r"https?://[^\s)\]>]+", answer)))
    research_domains = sorted({re.sub(r"^https?://", "", u).split("/", 1)[0].casefold() for u in research_urls})
    research_mode = domain in {"sira", "research", "security_research"}
    if research_mode:
        if len(research_urls) >= 2:
            evidence.extend(["source_urls", "multi_source_research"])
            if len(research_domains) >= 2:
                evidence.append("independent_domains")
        elif research_urls:
            evidence.append("source_url")

    if BLOCKED_MARKER in answer:
        status = "BLOCKED"
    elif research_mode and len(research_urls) >= 2:
        status = "DONE"
    elif research_mode and len(research_urls) == 1:
        status = "PARTIAL"
    elif DONE_MARKER in answer:
        status = "DONE"
    elif "PARTIAL" in answer:
        status = "PARTIAL"
    else:
        status = "UNKNOWN"

    review_approved = REVIEW_APPROVED_MARKER in answer
    review_changes = REVIEW_CHANGES_MARKER in answer
    reviewed_report = (
        "review_approved" if review_approved
        else "review_changes" if review_changes
        else "unreviewed"
    )

    flags: list[str] = []
    # Read-only tasks cannot produce test evidence; a declared DONE there is
    # only lightly penalized instead of flagged as an unsupported claim.
    read_only_task = bool(re.search(r"ممنوع أي تعديل|دون تعديل|قراءة فقط", task))
    if status == "DONE" and "tests_passed" not in evidence and "exit_zero" not in evidence:
        flags.append("READ_ONLY_TASK" if read_only_task else "DONE_WITHOUT_TEST_EVIDENCE")
    if review_changes and not review_approved:
        flags.append("REVIEW_REJECTED")
    if not review_approved and not research_mode:
        flags.append("REVIEW_NOT_APPROVED")
    if research_mode and len(research_urls) < 2:
        flags.append("INSUFFICIENT_SOURCE_DIVERSITY")
    if status == "BLOCKED":
        flags.append("BLOCKED_RUN")
    if attempts >= 3:
        flags.append("MAX_ATTEMPTS_USED")
    elif attempts == 2:
        flags.append("RETRY_USED")
    if len(steps) > 1 and "pm_closeout" not in {s.role for s in steps}:
        flags.append("MISSING_PM_CLOSEOUT")

    score = 100
    score -= {"DONE": 0, "PARTIAL": 25, "BLOCKED": 45, "UNKNOWN": 35}[status]
    if research_mode:
        score -= 0
    elif review_approved:
        score -= 0
    elif review_changes:
        score -= 20
    else:
        score -= 15
    if research_mode:
        if len(research_urls) == 0:
            score -= 35
        elif len(research_urls) == 1:
            score -= 20
        if len(research_domains) < 2:
            score -= 10
    elif "DONE_WITHOUT_TEST_EVIDENCE" in flags:
        score -= 25
    elif "READ_ONLY_TASK" in flags:
        score -= 5
    if attempts >= 3:
        score -= 10
    elif attempts == 2:
        score -= 5
    if not evidence:
        score -= 20
    elif len(evidence) <= 2:
        score -= 10
    score = max(0, min(100, score))
    verdict = "strong" if score >= 85 else "acceptable" if score >= 60 else "weak" if score >= 40 else "failed"

    return TrajectoryEvaluation(
        task=task,
        domain=domain,
        status=status,
        attempts=attempts,
        steps=steps,
        evidence_kinds=evidence,
        evidence_hits=sum(
            1 for s in steps for p in EVIDENCE_PATTERNS.values() if p.search(s.content)
        ),
        flags=flags,
        score=score,
        verdict=verdict,
        reviewed_report=reviewed_report,
    )


def _summary(evaluation: TrajectoryEvaluation) -> str:
    flags = "، ".join(evaluation.flags) if evaluation.flags else "لا ملاحظات"
    return (
        f"تقييم مسار مهمة: {evaluation.task[:300]}\n"
        f"الحالة: {evaluation.status} | المحاولات: {evaluation.attempts} | "
        f"المراجعة المستقلة: {evaluation.reviewed_report}\n"
        f"الدرجة: {evaluation.score}/100 ({evaluation.verdict})\n"
        f"أنواع الدليل: {', '.join(evaluation.evidence_kinds) or 'لا شيء'}\n"
        f"ملاحظات: {flags}\n"
        f"التقرير يبقى دليلًا منسوبًا لما أبلغت عنه الأدوات، وليس حقيقة معاد التحقق منها."
    )


def _persist_json(evaluation: TrajectoryEvaluation) -> Path | None:
    try:
        day_dir = TRAJECTORY_ROOT / datetime.now(UTC).strftime("%Y-%m-%d")
        day_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%H%M%S")
        path = day_dir / f"{stamp}-{evaluation.score:03d}.json"
        path.write_text(
            json.dumps(evaluation.to_dict(), ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        return path
    except Exception:  # noqa: BLE001 - trajectory persistence is best-effort
        return None


async def persist_trajectory_evaluation(
    settings,
    user_id: str,
    message: str,
    answer: str,
    domain: str = "coding",
) -> TrajectoryEvaluation | None:
    """Evaluate a finished run and persist the trajectory + lesson. Never raises.

    The PostgreSQL lesson (with the compact trajectory in metadata) is the
    durable store. The JSON file mirror under ``data/trajectory/`` is optional
    enrichment: the orchestrator service runs with ``data/`` read-only by
    security policy, so file writes there are best-effort and may be skipped.
    """
    try:
        evaluation = evaluate_trajectory(message, answer, domain=domain)
        path = _persist_json(evaluation)
        payload = evaluation.to_dict()
        await save_memory(
            settings,
            user_id,
            "project",
            f"trajectory evaluation ({evaluation.score}): {message[:120]}",
            _summary(evaluation),
            {
                "domain": evaluation.domain,
                "lesson": "trajectory_evaluation",
                "score": evaluation.score,
                "verdict": evaluation.verdict,
                "status": evaluation.status,
                "attempts": evaluation.attempts,
                "flags": evaluation.flags,
                "evidence_kinds": evaluation.evidence_kinds,
                "trajectory": {
                    "steps": payload["steps"],
                    "evidence_hits": payload["evidence_hits"],
                },
                "trajectory_file": str(path) if path else None,
                "confidence": "deterministic_evaluator",
                "source_label": "trajectory_evaluator",
            },
        )
        return evaluation
    except Exception:  # noqa: BLE001 - evaluation must not break the reply
        logger.warning("Trajectory evaluation persistence failed", exc_info=True)
        return None


async def recent_trajectory_lessons(settings, limit: int = 10) -> list[dict]:
    """Read the most recent trajectory-evaluation lessons from the memory store.

    Reads the database instead of files because the orchestrator service runs
    with ``data/`` read-only; the JSON mirror may be absent there.
    """
    import psycopg

    if not getattr(settings, "database_url", None):
        return []
    try:
        async with (
            await psycopg.AsyncConnection.connect(settings.database_url) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute(
                "SELECT created_at, title, content, metadata FROM bixo_memories "
                "WHERE metadata->>'lesson' = 'trajectory_evaluation' "
                "ORDER BY created_at DESC LIMIT %s",
                (max(1, min(int(limit), 25)),),
            )
            rows = await cur.fetchall()
    except Exception:  # noqa: BLE001 - read-only helper degrades to empty
        return []
    lessons: list[dict] = []
    for created_at, title, content, metadata in rows:
        lessons.append(
            {
                "created_at": str(created_at),
                "title": title,
                "content": content,
                "metadata": metadata if isinstance(metadata, dict) else {},
            }
        )
    return lessons


def recent_trajectories(limit: int = 10) -> list[dict]:
    """Read the most recent trajectory records (read-only)."""
    records: list[dict] = []
    if not TRAJECTORY_ROOT.is_dir():
        return records
    files = sorted(TRAJECTORY_ROOT.glob("*/*.json"), reverse=True)[: max(1, limit)]
    for path in files:
        try:
            records.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return records
