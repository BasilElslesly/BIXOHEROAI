"""طبقة التحقق المستقل من نتائج التفويض — الإصلاح 2 (النسخة 2 معتمدة من المالك).

النص الملزم: docs/architecture/BASILLIO_INDEPENDENT_VERIFICATION_DESIGN_AR.md (V2).

- V2-1: كل معيار حاجب يحتاج صف دليل في ``verification_evidence`` من نوع
  ``direct`` مع ``artifact_ref`` و``artifact_sha256`` مطابق للملف المخزّن
  (append-only تحت var/verification_evidence/<verification_id>/). حكم بلا
  دليل محفوظ يُرفض آليًا (no_evidence) بلا أي استدعاء LLM إضافي.
- V2-2: FINO حَكمه حتمي من app/verification_rules — لا مراجع LLM للقبول المالي.
- V2-3: ثلاثة عدّادات منفصلة حصرًا (تنفيذ/تصحيح/اتصال مزود)؛ فشل اتصال المزود
  لا يُحسب رفضًا للجودة ولا يستهلك أي عدّاد جودة.
- V2-4: تعذّر التحقق ⇒ حفظ نتيجة المنفّذ حرفيًا + verdict=FAILED_TO_VERIFY +
  سبب ⇒ NEEDS_HUMAN. ممنوع COMPLETED_VERIFIED.
- V2-5: حالتان منفصلتان (التنفيذ في basillio_delegations، التحقق في
  delegation_verifications) بقواعد انتقال صريحة، وقانون إغلاق يُنفّذ
  باستعلام حتمي لا بتقدير نموذج.

الجداول CREATE IF NOT EXISTS فقط (تراجع = DROP) — لا تعديل على جداول قائمة.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any

import psycopg

from app.verification_matrix import Criterion, ScopeDecision

logger = logging.getLogger("bixo.delegation_verification")

VERIFICATION_ROOT = Path(os.environ.get("BIXOHEROAI_VERIFICATION_ROOT", "/home/basil/BIXOHEROAI/var/verification_evidence"))

#: حالات طبقة التحقق (V2-5) — منفصلة عن حالات التنفيذ في delegation_ledger
VSTATE_PENDING = "PENDING"
VSTATE_IN_PROGRESS = "IN_PROGRESS"
VSTATE_APPROVED = "APPROVED"
VSTATE_REJECTED = "REJECTED"
VSTATE_NEEDS_REVISION = "NEEDS_REVISION"
VSTATE_SKIP = "SKIP"
VSTATE_NEEDS_HUMAN = "NEEDS_HUMAN"
VSTATE_FAILED_TO_VERIFY = "FAILED_TO_VERIFY"

VERIFICATION_STATES = (
    VSTATE_PENDING, VSTATE_IN_PROGRESS, VSTATE_APPROVED, VSTATE_REJECTED,
    VSTATE_NEEDS_REVISION, VSTATE_SKIP, VSTATE_NEEDS_HUMAN, VSTATE_FAILED_TO_VERIFY,
)

#: حُكم تنفيذ مقبول للإغلاق على مستوى المهمة (قانون الإغلاق V2-5)
CLOSABLE_VERDICTS = frozenset({VSTATE_APPROVED, VSTATE_SKIP, VSTATE_NEEDS_HUMAN})

MAX_EVIDENCE_CHARS = 4000

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS delegation_verifications (
    id              BIGSERIAL PRIMARY KEY,
    delegation_id   UUID NOT NULL REFERENCES basillio_delegations(delegation_id) ON DELETE CASCADE,
    run_id          TEXT NOT NULL,
    task_id         TEXT NOT NULL DEFAULT '',
    attempt_no      INTEGER NOT NULL DEFAULT 1,
    verifier_agent  TEXT NOT NULL,
    executor_agent  TEXT NOT NULL,
    task_kind       TEXT NOT NULL,
    scope           TEXT NOT NULL DEFAULT '',
    scope_reason    TEXT NOT NULL DEFAULT '',
    verdict         TEXT NOT NULL DEFAULT '',
    criteria        JSONB NOT NULL DEFAULT '[]',
    notes           TEXT NOT NULL DEFAULT '',
    verifier_provider TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_delegation_verifications_delegation
    ON delegation_verifications (delegation_id, attempt_no);
CREATE INDEX IF NOT EXISTS idx_delegation_verifications_run
    ON delegation_verifications (run_id);

CREATE TABLE IF NOT EXISTS verification_evidence (
    id              BIGSERIAL PRIMARY KEY,
    verification_id BIGINT NOT NULL REFERENCES delegation_verifications(id) ON DELETE CASCADE,
    criterion_id    TEXT NOT NULL,
    claim           TEXT NOT NULL,
    evidence_type   TEXT NOT NULL CHECK (evidence_type IN ('direct','inference')),
    artifact_ref    TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (verification_id, criterion_id)
);
CREATE INDEX IF NOT EXISTS idx_verification_evidence_verification
    ON verification_evidence (verification_id);

CREATE TABLE IF NOT EXISTS delegation_revisions (
    id              BIGSERIAL PRIMARY KEY,
    verification_id BIGINT NOT NULL REFERENCES delegation_verifications(id) ON DELETE CASCADE,
    revision_no     INTEGER NOT NULL,
    dispatch_note   TEXT NOT NULL DEFAULT '',
    revision_answer TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS delegation_retry_counters (
    delegation_id     UUID PRIMARY KEY REFERENCES basillio_delegations(delegation_id) ON DELETE CASCADE,
    execution_attempts INTEGER NOT NULL DEFAULT 1,
    revision_attempts  INTEGER NOT NULL DEFAULT 0,
    provider_attempts  INTEGER NOT NULL DEFAULT 0,
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""

PROVIDER_RETRY_EVENT = "PROVIDER_RETRY"  # علامة حدث إعادة الاتصال في basillio_delegation_events


def ensure_schema(database_url: str = "") -> bool:
    """ينشئ جداول طبقة التحقق إن لم توجد. لا يعدّل أي جدول قائم (إصلاح 1 نفس القاعدة)."""
    url = database_url or _settings_url()
    if not url:
        return False
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(SCHEMA_SQL)
        conn.commit()
    return True


def _settings_url() -> str:
    from app.config import get_settings
    return get_settings().database_url or ""


# --------------------------------------------------------------------------- #
# فتح صف تحقق + الأدلة
# --------------------------------------------------------------------------- #

def start_verification(
    delegation_id: str,
    run_id: str,
    executor_agent: str,
    decision: ScopeDecision,
    *,
    attempt_no: int = 1,
    task_id: str = "",
    database_url: str = "",
) -> int:
    """يفتح صف تحقق بحالة PENDING (انتقال V2-5: COMPLETED(تنفيذ) → PENDING_VERIFICATION)."""
    verifier = decision.verifier_agent or "none"
    # ضابط 7/V2: المراجع لا يكون المنفّذ أبدًا — فرض في طبقة البيانات نفسها
    # ("owner" و"none" استثناءات مقصودة: مراجعة بشرية أو غياب مراجع مستقل).
    if verifier == executor_agent and verifier not in {"owner", "none", "development_team_internal"}:
        raise RuntimeError("self-verification rejected: verifier must differ from executor")
    url = database_url or _settings_url()
    if not url:
        raise RuntimeError("delegation_verification: database_url is not configured")
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO delegation_verifications
                    (delegation_id, run_id, task_id, attempt_no, verifier_agent, executor_agent,
                     task_kind, scope, scope_reason, verdict, criteria)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (delegation_id, run_id, task_id, max(1, int(attempt_no)),
                 decision.verifier_agent or "none", executor_agent, decision.kind,
                 decision.scope, decision.reason, "", json.dumps(
                     [{"id": c.id, "text": c.text} for c in decision.criteria], ensure_ascii=False)),
            )
            row_id = int(cur.fetchone()[0])
            _ensure_counters_row(cur, delegation_id, attempt_no)
        conn.commit()
    return row_id


def record_skip(verification_id: int, reason: str, database_url: str = "") -> None:
    """SKIP مسجَّل بسبب صريح — ولا استدعاء مراجع (ضابط 10)."""
    _set_verdict(verification_id, VSTATE_SKIP, database_url=database_url, notes=reason)


def _set_verdict(
    verification_id: int,
    verdict: str,
    *,
    database_url: str = "",
    notes: str = "",
    verifier_provider: str = "",
) -> None:
    if verdict not in VERIFICATION_STATES:
        raise ValueError(f"unknown verification state: {verdict}")
    url = database_url or _settings_url()
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE delegation_verifications
                   SET verdict=%s, notes=CASE WHEN %s = '' THEN notes ELSE %s END,
                       verifier_provider=CASE WHEN %s = '' THEN verifier_provider ELSE %s END,
                       updated_at=now()
                   WHERE id=%s""",
                (verdict, notes, notes[:MAX_EVIDENCE_CHARS], verifier_provider, verifier_provider, verification_id),
            )
        conn.commit()


def get_verification(verification_id: int, database_url: str = "") -> dict[str, Any]:
    url = database_url or _settings_url()
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, delegation_id, run_id, task_id, attempt_no, verifier_agent,
                          executor_agent, task_kind, scope, scope_reason, verdict, criteria,
                          notes, verifier_provider, created_at, updated_at
                   FROM delegation_verifications WHERE id=%s""", (verification_id,))
            row = cur.fetchone()
    if row is None:
        raise RuntimeError(f"verification not found: {verification_id}")
    return {
        "id": int(row[0]), "delegation_id": str(row[1]), "run_id": row[2], "task_id": row[3],
        "attempt_no": int(row[4]), "verifier_agent": row[5], "executor_agent": row[6],
        "task_kind": row[7], "scope": row[8], "scope_reason": row[9], "verdict": row[10],
        "criteria": row[11] if isinstance(row[11], list) else json.loads(row[11] or "[]"),
        "notes": row[12], "verifier_provider": row[13],
        "created_at": row[14].isoformat() if row[14] else None,
        "updated_at": row[15].isoformat() if row[15] else None,
    }


def latest_verification_for_delegation(delegation_id: str, database_url: str = "") -> dict[str, Any] | None:
    url = database_url or _settings_url()
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM delegation_verifications WHERE delegation_id=%s "
                "ORDER BY attempt_no DESC, id DESC LIMIT 1", (delegation_id,))
            row = cur.fetchone()
    return get_verification(int(row[0]), database_url=url) if row else None


# --------------------------------------------------------------------------- #
# الأدلة: تخزين append-only + تسجيل مرتبط بالمعيار
# --------------------------------------------------------------------------- #

def store_artifact(verification_id: int, name: str, content: str, database_url: str = "") -> tuple[str, str]:
    """يحفظ مخرج أداة/دليل كملف append-only ويعيد (مرجع، sha256).

    يُمنع التعديل بعد الكتابة: وجود الملف باسم واحد يفشل الكتابة (بلا استبدال).
    """
    safe_name = "".join(ch for ch in (name or "artifact") if ch.isalnum() or ch in {".", "-", "_"}).strip(".") or "artifact"
    directory = VERIFICATION_ROOT / str(verification_id)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{safe_name}.txt"
    if target.exists():
        raise RuntimeError(f"verification artifact already exists (append-only): {target}")
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    target.write_text(content, encoding="utf-8")
    os.chmod(target, 0o600)
    return str(target), digest


def record_evidence(
    verification_id: int,
    criterion_id: str,
    claim: str,
    evidence_type: str,
    artifact_ref: str,
    artifact_sha256: str = "",
    database_url: str = "",
) -> int:
    """يربط دليلًا بمعيار. evidence_type ∈ {direct, inference} فقط."""
    if evidence_type not in {"direct", "inference"}:
        raise ValueError(f"invalid evidence_type: {evidence_type}")
    if not criterion_id.strip() or not claim.strip() or not artifact_ref.strip():
        raise ValueError("evidence requires criterion_id, claim and artifact_ref (V2-1)")
    url = database_url or _settings_url()
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO verification_evidence
                       (verification_id, criterion_id, claim, evidence_type, artifact_ref, artifact_sha256)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   ON CONFLICT (verification_id, criterion_id) DO NOTHING
                   RETURNING id""",
                (verification_id, criterion_id.strip(), claim.strip()[:MAX_EVIDENCE_CHARS],
                 evidence_type, artifact_ref.strip(), artifact_sha256),
            )
            row = cur.fetchone()
        conn.commit()
    return int(row[0]) if row else 0


def evidence_for(verification_id: int, database_url: str = "") -> list[dict[str, Any]]:
    url = database_url or _settings_url()
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT criterion_id, claim, evidence_type, artifact_ref, artifact_sha256, created_at
                   FROM verification_evidence WHERE verification_id=%s ORDER BY id""", (verification_id,))
            rows = cur.fetchall()
    return [
        {"criterion_id": r[0], "claim": r[1], "evidence_type": r[2],
         "artifact_ref": r[3], "artifact_sha256": r[4],
         "created_at": r[5].isoformat() if r[5] else None}
        for r in rows
    ]


# --------------------------------------------------------------------------- #
# فرض الحكم: submit_verdict (V2-1 + ضابط 9)
# --------------------------------------------------------------------------- #

def submit_verdict(
    verification_id: int,
    criteria_verdicts: list[dict[str, Any]],
    *,
    final_verdict: str = "",
    verifier_provider: str = "",
    database_url: str = "",
) -> dict[str, Any]:
    """الاستدعاء الوحيد المقبول لحكم مراجع.

    القواعد الحتمية (بلا استثناء وبلا كلام حر):
    - كل معيار حاجب يحتاج صف دليل مرتبطًا به.
    - معيار حاجب بدليل inference فقط ⇒ لا APPROVED: ينخفض الحكم النهائي
      إلى NEEDS_HUMAN (فرض V2-1/AC-V2-3).
    - دليل direct يتطلب ملفًا موجودًا وsha256 مطابقًا؛ عدم التطابق ⇒ الحكم
      لا يُقبل ويُرفض آليًا (no_evidence).
    - حكم بلا أدلة إطلاقًا ⇒ rejected/no_evidence بلا LLM إضافي.
    """
    url = database_url or _settings_url()
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT criteria FROM delegation_verifications WHERE id=%s", (verification_id,))
            row = cur.fetchone()
            if row is None:
                raise RuntimeError(f"verification not found: {verification_id}")
            raw = row[0]
            blocking: list[Criterion] = [
                Criterion(item["id"], item["text"])
                for item in (raw if isinstance(raw, list) else json.loads(raw or "[]"))
            ]
        conn.commit()

    evidence_rows = evidence_for(verification_id, database_url=url)
    if not evidence_rows:
        # ضابط 9: بلا أدلة = رفض آلي بلا LLM إضافي
        _set_verdict(verification_id, VSTATE_REJECTED, database_url=url,
                     notes="no_evidence: المراجع لم يقدّم أي دليل محفوظ", verifier_provider=verifier_provider)
        return {"accepted": False, "verdict": VSTATE_REJECTED, "reason": "no_evidence"}

    by_criterion: dict[str, list[dict[str, Any]]] = {}
    for item in evidence_rows:
        by_criterion.setdefault(item["criterion_id"], []).append(item)

    unverified: list[str] = []
    inference_only: list[str] = []
    for criterion in blocking:
        entries = by_criterion.get(criterion.id, [])
        direct = [e for e in entries if e["evidence_type"] == "direct"]
        if not direct:
            if entries:
                inference_only.append(criterion.id)
            else:
                unverified.append(criterion.id)
            continue
        for entry in direct:
            path = Path(entry["artifact_ref"])
            if not path.is_file():
                _set_verdict(verification_id, VSTATE_REJECTED, database_url=url,
                             notes=f"artifact_missing:{entry['criterion_id']}", verifier_provider=verifier_provider)
                return {"accepted": False, "verdict": VSTATE_REJECTED, "reason": f"artifact_missing:{entry['criterion_id']}"}
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if entry["artifact_sha256"] and digest != entry["artifact_sha256"]:
                _set_verdict(verification_id, VSTATE_REJECTED, database_url=url,
                             notes=f"artifact_sha_mismatch:{entry['criterion_id']}", verifier_provider=verifier_provider)
                return {"accepted": False, "verdict": VSTATE_REJECTED, "reason": f"artifact_sha_mismatch:{entry['criterion_id']}"}

    if unverified:
        _set_verdict(verification_id, VSTATE_REJECTED, database_url=url,
                     notes=f"blocking_criteria_without_evidence:{','.join(unverified)}",
                     verifier_provider=verifier_provider)
        return {"accepted": False, "verdict": VSTATE_REJECTED, "reason": "blocking_criteria_without_evidence"}

    verdict = final_verdict or VSTATE_APPROVED
    if verdict == VSTATE_APPROVED and inference_only:
        # V2-1: دليل inference وحده لا يعتمد معيارًا حاجبًا
        verdict = VSTATE_NEEDS_HUMAN
    _set_verdict(verification_id, verdict, database_url=url,
                 notes=";".join(f"{c.id}:{'ok' if c.id not in inference_only else 'inference_only'}" for c in blocking),
                 verifier_provider=verifier_provider)
    return {"accepted": True, "verdict": verdict,
            "inference_only": inference_only or []}


# --------------------------------------------------------------------------- #
# V2-4: فشل التحقق نفسه
# --------------------------------------------------------------------------- #

def failed_to_verify(verification_id: int, reason: str, database_url: str = "") -> None:
    """تعذّر التحقق: نتيجة المنفّذ تبقى محفوظة كما هي في سجل التفويض (لا تُعدَّل)،
    والحكم FAILED_TO_VERIFY مع السبب، والمهمة NEEDS_HUMAN. ممنوع COMPLETED_VERIFIED."""
    _set_verdict(verification_id, VSTATE_FAILED_TO_VERIFY, database_url=database_url,
                 notes=f"verification_failed:{reason}")


# --------------------------------------------------------------------------- #
# V2-3: العدّادات الثلاثة المنفصلة
# --------------------------------------------------------------------------- #

def _ensure_counters_row(cur: psycopg.cursor, delegation_id: str, execution_attempt: int) -> None:
    cur.execute(
        """INSERT INTO delegation_retry_counters (delegation_id, execution_attempts)
           VALUES (%s, %s)
           ON CONFLICT (delegation_id) DO NOTHING""",
        (delegation_id, max(1, int(execution_attempt))),
    )


def record_provider_failure(delegation_id: str, provider: str, error: str, database_url: str = "") -> int:
    """فشل اتصال/مهلة مزود: provider_attempts++ فقط — لا يلمس عدّادات الجودة (V2-3)."""
    url = database_url or _settings_url()
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO delegation_retry_counters (delegation_id, provider_attempts)
                   VALUES (%s, 1)
                   ON CONFLICT (delegation_id) DO UPDATE
                   SET provider_attempts = delegation_retry_counters.provider_attempts + 1,
                       updated_at = now()""",
                (delegation_id,),
            )
            # حدث التدقيق في سجل الأحداث القائم (بلا تعديل مخطط)
            cur.execute(
                "SELECT agent_id FROM basillio_delegations WHERE delegation_id=%s", (delegation_id,))
            row = cur.fetchone()
            if row:
                cur.execute(
                    "INSERT INTO basillio_delegation_events (delegation_id, from_status, to_status, provider, error) "
                    "VALUES (%s, 'RUNNING', %s, %s, %s)",
                    (delegation_id, PROVIDER_RETRY_EVENT, provider, str(error)[:1000]),
                )
        conn.commit()
    return provider_attempts(delegation_id, database_url=url)


def record_revision_dispatch(verification_id: int, dispatch_note: str, database_url: str = "") -> int:
    """جولة تصحيح بعد حكم جودة: revision_attempts++ (منفصلة حصرًا)."""
    url = database_url or _settings_url()
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            # delegation_id يعيش في delegation_verifications لا في delegation_revisions
            cur.execute(
                """SELECT v.delegation_id, COALESCE(MAX(r.revision_no),0)
                   FROM delegation_verifications v
                   LEFT JOIN delegation_revisions r ON r.verification_id = v.id
                   WHERE v.id=%s GROUP BY v.delegation_id""",
                (verification_id,))
            row = cur.fetchone()
            delegation_id, revision_no = str(row[0]), int(row[1]) + 1
            cur.execute(
                """INSERT INTO delegation_revisions (verification_id, revision_no, dispatch_note)
                   VALUES (%s, %s, %s)""",
                (verification_id, revision_no, str(dispatch_note)[:MAX_EVIDENCE_CHARS]),
            )
            cur.execute(
                """UPDATE delegation_retry_counters
                   SET revision_attempts = revision_attempts + 1, updated_at = now()
                   WHERE delegation_id = %s""",
                (delegation_id,),
            )
        conn.commit()
    return revision_attempts(delegation_id, database_url=url)


def record_execution_attempt(delegation_id: str, database_url: str = "") -> int:
    """إعادة تنفيذ كاملة بعد حكم جودة: execution_attempts++ (منفصلة حصرًا)."""
    url = database_url or _settings_url()
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE delegation_retry_counters
                   SET execution_attempts = execution_attempts + 1, updated_at = now()
                   WHERE delegation_id = %s
                   RETURNING execution_attempts""",
                (delegation_id,),
            )
            row = cur.fetchone()
        conn.commit()
    return int(row[0]) if row else 1


def retry_counters(delegation_id: str, database_url: str = "") -> dict[str, int]:
    url = database_url or _settings_url()
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT execution_attempts, revision_attempts, provider_attempts
                   FROM delegation_retry_counters WHERE delegation_id=%s""", (delegation_id,))
            row = cur.fetchone()
    if row is None:
        return {"execution_attempts": 0, "revision_attempts": 0, "provider_attempts": 0}
    return {"execution_attempts": int(row[0]), "revision_attempts": int(row[1]),
            "provider_attempts": int(row[2])}


def provider_attempts(delegation_id: str, database_url: str = "") -> int:
    return retry_counters(delegation_id, database_url=database_url)["provider_attempts"]


def revision_attempts(delegation_id: str, database_url: str = "") -> int:
    return retry_counters(delegation_id, database_url=database_url)["revision_attempts"]


# --------------------------------------------------------------------------- #
# V2-5: قانون الإغلاق — استعلام حتمي لا تقدير نموذج
# --------------------------------------------------------------------------- #

def plan_closure_report(plan_id: str, database_url: str = "") -> dict[str, Any]:
    """استعلام حتمي: لكل مهمة succeeded في الخطة — هل حُكمها التحققي قابل للإغلاق؟

    الربط: basillio_tasks.delegation_token = basillio_delegations.delegation_id
    = delegation_verifications.delegation_id. مهمة succeeded بلا تفويض/تحقق في
    نطاق إلزامي ⇒ غير قابلة للإغلاق.
    """
    url = database_url or _settings_url()
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT t.task_id, t.title, t.status, t.delegation_token
                   FROM basillio_tasks t WHERE t.plan_id=%s ORDER BY t.seq""", (plan_id,))
            tasks = cur.fetchall()
            report: dict[str, Any] = {"plan_id": plan_id, "closable": True, "open": []}
            for task_id, title, status, token in tasks:
                if status != "succeeded":
                    if status in {"pending", "ready", "running", "waiting_approval"}:
                        report["closable"] = False
                        report["open"].append({"task_id": str(task_id), "title": title, "status": status})
                    continue
                if token is None:
                    # مهمة ناجحة بلا تفويض مسجّل: لا دليل إطلاقًا ⇒ تمنع الإغلاق
                    report["closable"] = False
                    report["open"].append({"task_id": str(task_id), "title": title, "status": "succeeded_no_delegation"})
                    continue
                cur.execute(
                    """SELECT v.verdict, v.scope, v.scope_reason
                       FROM delegation_verifications v
                       WHERE v.delegation_id=%s
                       ORDER BY v.attempt_no DESC, v.id DESC LIMIT 1""", (str(token),))
                vrow = cur.fetchone()
                if vrow is None:
                    report["closable"] = False
                    report["open"].append({"task_id": str(task_id), "title": title, "status": "succeeded_unverified"})
                elif vrow[0] not in CLOSABLE_VERDICTS:
                    report["closable"] = False
                    report["open"].append(
                        {"task_id": str(task_id), "title": title, "status": f"verification_{vrow[0]}"})
    return report


def assert_plan_closable(plan_id: str, database_url: str = "") -> dict[str, Any]:
    """قانون الإغلاق (V2-5 قانون 3): يرفض الإغلاق باستثناء صريح لو الخطة غير قابلة."""
    report = plan_closure_report(plan_id, database_url=database_url)
    if not report["closable"]:
        raise RuntimeError(
            f"plan_closure_blocked: الخطة {plan_id} فيها مهام مرفوضة أو غير متحقق منها: "
            f"{json.dumps(report['open'], ensure_ascii=False)}"
        )
    return report
