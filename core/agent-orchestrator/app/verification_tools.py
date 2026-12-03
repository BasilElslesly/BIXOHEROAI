"""طبقة التحقق المستقل V2 — التنسيق بعد التنفيذ (معتمدة من المالك 2026-11-29).

التقسيم المعتمد بين الوكلاء (تنسيق 2026-11-29):
- طبقة البيانات المرجعية: ``verification_matrix.py`` + ``verification_rules.py``
  + ``delegation_verification.py`` (الجداول/الأدلة/الحكم/العدّادات/قانون الإغلاق).
- هذه الوحدة: دورة التحقق (تصنيف → SKIP → فاحص حتمي → مراجع مستقل → حلقة
  التصحيح → انتقال حالة التفويض) + ربطها بـbasillio_runtime.

المبادئ المطبقة كودًا:
- المراجع لا يكون المنفّذ أبدًا (ضابط 7) — لا اعتماد ذاتي بأي شكل.
- كل معيار حاجب بدليل direct محفوظ (V2-1)؛ الاستدلال وحده لا يعتمد.
- المال حتمي: ``verification_rules.financial_verdict`` يحكم قبل أي LLM (V2-2)،
  والحساس دائمًا للمالك.
- فشل التحقق لا يتحول إلى نجاح: FAILED_TO_VERIFY → NEEDS_HUMAN (V2-4).
- فشل اتصال المزود ليس رفض جودة ولا يستهلك عدّادات الجودة (V2-3).
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Awaitable, Callable

from app import delegation_ledger as dl
from app import delegation_verification as dv
from app.verification_matrix import (
    SCOPE_FULL,
    SCOPE_REDUCED,
    SCOPE_SKIP,
    Criterion,
    decide_scope,
)
from app.verification_rules import financial_verdict

logger = logging.getLogger("bixo.verification")

#: حد جولات التصحيح بعد حكم المراجع (V2-3: عدّاد مستقل)
MAX_REVISION_ROUNDS = 1
#: مهلة تشغيل المراجع — صمت التحقق ليس موافقة
VERIFIER_TIMEOUT_SECONDS = 180.0

#: أدوات الدليل المسموحة لكل نوع (يمنع اختراع فحوص خارجها)
ALLOWED_EVIDENCE_TOOLS: dict[str, tuple[str, ...]] = {
    "coding": ("run_bixo_project_check", "git_status", "git_diff_check",
               "development_team_internal_review"),
    "accounting": ("fino_deterministic_check",),
    "research": ("ask_sira_knowledge", "web_search"),
    "security": ("read_file", "list_directory"),
    "trading": ("tiro_market_snapshot",),
    "marketing": (),
    "content_design": ("list_directory",),
}

_VERIFIER_PROMPT = (
    "أنت مراجع مستقل لنتيجة وكيل آخر. مهمته كانت:\n{task}\n\n"
    "رد المنفّذ:\n{answer}\n\n"
    "معايير القبول التي تحكم عليها:\n{criteria}\n\n"
    "الأدوات المسموحة لك لهذا النوع: {tools}\n"
    "تحقق بالأدلة من أدواتك الفعلية فقط — لا تدّعي فحصًا لم تنفّذه، "
    "والدليل المباشر من مخرَج أداة فقط (الاستدلال لا يعتمد معيارًا حاجبًا).\n"
    "أخرج حكمك في كتلة JSON واحدة بالصيغة:\n"
    '{{"criteria":[{{"criterion_id":"...","verdict":"pass|fail",'
    '"evidence_tool":"اسم الأداة التي استدعيتها فعلًا","claim":"الادعاء الذي يثبته",'
    '"evidence_text":"مخرَج الأداة المثل"}}],"notes":"ملاحظات للمنفّذ","provider":"..."}}'
)

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


class VerifierOutcome:
    """حكم مهيكل من مراجع + ملاحظات + سجل استدعاءات الأدوات الفعلي للمراجع."""

    def __init__(self, criterion_verdicts: list[dict[str, Any]], notes: str = "",
                 provider: str = "", tool_log: Any = None):
        self.criterion_verdicts = criterion_verdicts
        self.notes = notes
        self.provider = provider
        self.tool_log = tool_log  # ToolCallLog | None (app.tool_call_log)


def parse_verifier_verdict(answer: str) -> VerifierOutcome | None:
    """يستخرج حكمًا مهيكلًا من رد المراجع — بلا حكم مهيكل ⇒ لا حكم (طبقة آمنة)."""
    text = answer or ""
    candidates: list[str] = []
    m = _JSON_BLOCK_RE.search(text)
    if m:
        candidates.append(m.group(1))
    start = text.find("{")
    if start != -1:
        candidates.append(text[start:])
    for raw in candidates:
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get("criteria"), list):
            continue
        verdicts: list[dict[str, Any]] = []
        for item in data["criteria"]:
            if not isinstance(item, dict):
                continue
            verdicts.append({
                "criterion_id": str(item.get("criterion_id", "")).strip(),
                "verdict": str(item.get("verdict", "")).strip().lower(),
                "evidence_tool": str(item.get("evidence_tool", "")).strip(),
                "claim": str(item.get("claim", "")).strip(),
                "evidence_text": str(item.get("evidence_text", "")).strip(),
            })
        return VerifierOutcome(
            criterion_verdicts=verdicts,
            notes=str(data.get("notes", "")).strip(),
            provider=str(data.get("provider", "")).strip(),
        )
    return None


def build_verifier_prompt(task: str, answer: str, criteria: tuple[Criterion, ...],
                          allowed_tools: tuple[str, ...]) -> str:
    return _VERIFIER_PROMPT.format(
        task=task[:4000], answer=answer[:6000],
        criteria="\n".join(f"- {c.id}: {c.text}" for c in criteria) or "- (لا معايير)",
        tools=", ".join(allowed_tools) or "(none)",
    )


async def run_verification(
    delegation_id: str,
    run_id: str,
    executor_agent: str,
    domain: str,
    task: str,
    answer: str,
    provider: str = "",
    *,
    database_url: str = "",
    internal_evidence_available: bool = False,
    verifier_runner: Callable[[str, str, str, tuple[str, ...]], Awaitable[VerifierOutcome | None]] | None = None,
    executor_rerun: Callable[[str], Awaitable[Any]] | None = None,
    max_revision_rounds: int = MAX_REVISION_ROUNDS,
) -> dict[str, Any]:
    """دورة التحقق الكاملة لتفويض واحد — تعيد الحالة النهائية للتفويض.

    verifier_runner(verifier_agent, task, answer, allowed_tools) => VerifierOutcome | None
    executor_rerun(notes) => مخرَج المنفّذ بعد التصحيح (نفس مسار التنفيذ الأصلي).
    """
    if not database_url:
        database_url = dl._settings_url()
    if not database_url:
        raise RuntimeError("verification: database_url is not configured")
    dv.ensure_schema(database_url)

    from app.config import get_settings
    settings = get_settings()

    decision = decide_scope(
        executor_agent, domain, task, output_answer=answer,
        internal_evidence_available=internal_evidence_available,
        reduced_llm_enabled=getattr(settings, "verification_reduced_llm_enabled", False),
    )

    # 1) بوابة حتمية للبحث قبل SKIP: نتيجة بحث بلا مصادر لا تُقبل «بحثًا مكتملًا»
    # (AC-R6) — فحص كود نقي بلا LLM حتى مع تعطيل المراجع المخففة.
    if decision.scope == SCOPE_SKIP and decision.kind == "research":
        from app.verification_rules import research_sources_gate
        gate = research_sources_gate(answer)
        if gate is not None and not all(r.passed for r in gate):
            from dataclasses import replace
            decision = replace(decision, criteria=(Criterion(
                "sources_documented", "كل معلومة جوهرية بمصدر موثق (رابط+تاريخ)"),))
            verification_id = dv.start_verification(
                delegation_id, run_id, executor_agent, decision, database_url=database_url,
            )
            for rule in gate:
                _store_rule_evidence(verification_id, rule, database_url)
            dv.submit_verdict(verification_id, [], final_verdict=dv.VSTATE_NEEDS_REVISION,
                              verifier_provider="deterministic_rules",
                              database_url=database_url)
            return _apply_verification_verdict(delegation_id, verification_id,
                                               {"accepted": True,
                                                "verdict": dv.VSTATE_NEEDS_REVISION,
                                                "reason": "research_without_sources"},
                                               database_url=database_url)
    # 2) SKIP: بلا معيار عامل — يُسجَّل بسبب ولا استدعاء مراجع (ضابط 10)
    if decision.scope == SCOPE_SKIP:
        verification_id = dv.start_verification(
            delegation_id, run_id, executor_agent, decision, database_url=database_url,
        )
        dv.record_skip(verification_id, decision.reason, database_url=database_url)
        return {"status": dl.STATUS_COMPLETED, "verdict": dv.VSTATE_SKIP,
                "reason": decision.reason, "needs_human": False}

    verification_id = dv.start_verification(
        delegation_id, run_id, executor_agent, decision, database_url=database_url,
    )

    # 2) المال الحساس: المالك دائمًا (V2-2) — القرار الحتمي يُخزَّن كدليل
    if decision.sensitive_financial:
        for rule in financial_verdict(answer)[1]:
            _store_rule_evidence(verification_id, rule, database_url)
        dv.submit_verdict(verification_id, [], final_verdict=dv.VSTATE_NEEDS_HUMAN,
                          verifier_provider="deterministic_rules",
                          database_url=database_url)
        dl.transition(delegation_id, dl.STATUS_NEEDS_HUMAN,
                      error="verification:sensitive_financial_owner_only",
                      database_url=database_url)
        return {"status": dl.STATUS_NEEDS_HUMAN, "verdict": dv.VSTATE_NEEDS_HUMAN,
                "reason": "sensitive_financial_owner_only", "needs_human": True}

    # 3) أدلة التنفيذ الداخلية (development_team) — لا مراجع LLM إضافي (AC-V2-9)
    if decision.internal_evidence:
        ref, digest = dv.store_artifact(
            verification_id, "development_team_internal_review", answer[:20000],
            database_url=database_url,
        )
        for criterion in decision.criteria:
            dv.record_evidence(
                verification_id, criterion.id, criterion.text, "direct",
                ref, digest, database_url=database_url,
            )
        result = dv.submit_verdict(verification_id, [], database_url=database_url)
        return _apply_verification_verdict(delegation_id, verification_id, result,
                                           database_url=database_url)

    # 4) FINO حتمي: الحَكم كود خالص — لا LLM للقبول المالي (V2-2)
    if decision.kind == "accounting":
        verdict, rules = financial_verdict(answer)
        for rule in rules:
            _store_rule_evidence(verification_id, rule, database_url)
        # ترجمة مفردات القواعد الحتمية لمفردات التحقق (V2-2):
        # REJECTED الحتمي = فشل معيار ⇒ NEEDS_REVISION (إعادة للتصحيح)؛
        # FAILED_TO_VERIFY يبقى كما هو (لا اعتماد على صمت الحساب)؛
        # APPROVED يبقى كما هو بأدلة الحساب نفسها.
        mapped = {"APPROVED": dv.VSTATE_APPROVED, "REJECTED": dv.VSTATE_NEEDS_REVISION,
                  "FAILED_TO_VERIFY": dv.VSTATE_FAILED_TO_VERIFY}.get(verdict, verdict)
        dv.submit_verdict(verification_id, [], final_verdict=mapped,
                          verifier_provider="deterministic_rules",
                          database_url=database_url)
        return _apply_verification_verdict(delegation_id, verification_id,
                                           {"accepted": True, "verdict": mapped},
                                           database_url=database_url)

    # 5) مراجع مغاير إلزامي — وغيابه فشل تحقق لا اعتماد ذاتي (V2-4)
    if not decision.verifier_agent:
        return await _fail_to_verify(delegation_id, verification_id,
                                     "no_independent_verifier_available", database_url)

    allowed_tools = ALLOWED_EVIDENCE_TOOLS.get(decision.kind, ())
    current_answer = answer
    revision_rounds = 0
    while True:
        try:
            import asyncio

            outcome = await asyncio.wait_for(
                verifier_runner(decision.verifier_agent, task, current_answer, allowed_tools),
                timeout=VERIFIER_TIMEOUT_SECONDS,
            ) if verifier_runner is not None else None
        except Exception as exc:  # فشل التحقق نفسه (V2-4)
            logger.warning("verifier runner failed verification=%s: %s", verification_id, exc)
            return await _fail_to_verify(delegation_id, verification_id,
                                         f"verifier_error:{exc}", database_url)

        evidence_by_criterion = _store_verifier_evidence(
            verification_id, outcome, allowed_tools, decision.criteria, database_url)

        criterion_verdicts = []
        if outcome is not None:
            for cv in outcome.criterion_verdicts:
                criterion_verdicts.append({
                    "criterion_id": cv["criterion_id"], "verdict": cv["verdict"],
                    "evidence_ids": evidence_by_criterion.get(cv["criterion_id"], []),
                })
        if not criterion_verdicts and outcome is None:
            # لا حكم مهيكل ولا أدلة ⇒ رفض آلي no_evidence (بلا LLM إضافي — ضابط 9)
            result = dv.submit_verdict(verification_id, [], database_url=database_url)
            return _apply_verification_verdict(delegation_id, verification_id, result,
                                               database_url=database_url)
        # الحكم النهائي مشتق من أحكام المعايير (لا من كلام حر): أي fail ⇒
        # NEEDS_REVISION؛ والكل pass مدعوم بدليل direct ⇒ APPROVED (V2-1).
        has_fail = any(cv["verdict"] == "fail" for cv in criterion_verdicts)
        failed_ids = ",".join(cv["criterion_id"] for cv in criterion_verdicts
                              if cv["verdict"] == "fail")
        reason = (f"criteria_failed:{failed_ids}" if has_fail else "approved")
        result = dv.submit_verdict(
            verification_id, criterion_verdicts,
            final_verdict=dv.VSTATE_NEEDS_REVISION if has_fail else dv.VSTATE_APPROVED,
            verifier_provider=outcome.provider if outcome else "",
            database_url=database_url,
        )
        result["reason"] = reason
        if (result["verdict"] == dv.VSTATE_NEEDS_REVISION
                and executor_rerun is not None
                and revision_rounds < max_revision_rounds):
            revision_rounds += 1
            dv.record_revision_dispatch(
                verification_id,
                (outcome.notes if outcome else "") + f" [{result['reason']}]",
                database_url=database_url,
            )
            from app.delegation_reliability import retry_guard_note
            rerun_output = await executor_rerun(
                retry_guard_note(revision_rounds)
                + f" سبب المراجعة: {result['reason']}. "
                f"ملاحظات المراجع: {(outcome.notes if outcome else '')[:1500]}"
            )
            current_answer = str(getattr(rerun_output, "answer", "") or rerun_output)
            # جولة تحقق جديدة على النتيجة المصححة: محاولة جديدة attempt_no+
            # — حكم NEEDS_REVISION السابق يبقى تاريخًا في سجله، والأخير هو المرجع.
            verification_id = dv.start_verification(
                delegation_id, run_id, executor_agent, decision,
                attempt_no=revision_rounds + 1, database_url=database_url,
            )
            try:
                dv.store_artifact(verification_id, "executor_revised_answer",
                                  current_answer[:20000], database_url=database_url)
            except RuntimeError:
                pass  # الأرشيف append-only؛ جولة مكررة لا تكسر الدورة
            continue
        return _apply_verification_verdict(delegation_id, verification_id, result,
                                           database_url=database_url)


def _store_rule_evidence(verification_id: int, rule, database_url: str) -> None:
    """يخزن مخرَج قاعدة حتمية كدليل direct (المخرج الحسابي نفسه هو الدليل)."""
    ref, digest = dv.store_artifact(
        verification_id, f"rule_{rule.rule}", json.dumps(
            {"rule": rule.rule, "passed": rule.passed, "detail": rule.detail,
             "evidence": rule.evidence}, ensure_ascii=False),
        database_url=database_url,
    )
    dv.record_evidence(
        verification_id, _criterion_for_rule(rule.rule),
        f"قاعدة حتمية: {rule.rule} — {rule.detail}", "direct", ref, digest,
        database_url=database_url,
    )


_CRITERION_FOR_RULE = {
    "journal_balance": "arithmetic_deterministic",
    "invoice_vat": "arithmetic_deterministic",
    "numeric_content": "arithmetic_deterministic",
}


def _criterion_for_rule(rule_name: str) -> str:
    return _CRITERION_FOR_RULE.get(rule_name, "arithmetic_deterministic")


def _store_verifier_evidence(
    verification_id: int,
    outcome: VerifierOutcome | None,
    allowed_tools: tuple[str, ...],
    criteria: tuple[Criterion, ...],
    database_url: str,
) -> dict[str, list[int]]:
    """يخزن أدلة المراجع المسموحة فقط ويربطها بمعاييرها — خارج القائمة يُهمل."""
    evidence_ids: dict[str, list[int]] = {}
    if outcome is None:
        return evidence_ids
    valid_criteria = {c.id for c in criteria}
    # سجل استدعاءات الأدوات الفعلي (شرط المالك، المرحلة 4): دليل direct يتطلب
    # أداة استُدعيت فعلًا في نفس التشغيل ومخرَجًا مطابقًا لما أوردَه المراجع؛
    # غير ذلك يُخزَّن inference ولا يعتمد معيارًا حاجبًا (V2-1/AC-V2-3).
    from app.tool_call_log import ToolCallLog
    tool_log = outcome.tool_log if isinstance(outcome.tool_log, ToolCallLog) else None
    for cv in outcome.criterion_verdicts:
        cid = cv["criterion_id"]
        tool = cv.get("evidence_tool", "")
        text = cv.get("evidence_text", "")
        claim = cv.get("claim") or ""
        if cid not in valid_criteria:
            continue
        if not tool or tool not in allowed_tools or not text or not claim:
            continue  # بلا أداة مسموحة بمخرَج وادعاء ⇒ لا دليل direct (V2-1)
        evidence_type = "direct"
        if tool_log is not None:
            if tool_log.has_output(tool, text) is None:
                logger.warning(
                    "evidence tool mismatch verification=%s criterion=%s tool=%s "
                    "(not found in live tool call log)", verification_id, cid, tool)
                evidence_type = "inference"
        try:
            ref, digest = dv.store_artifact(verification_id, f"evidence_{cid}", text,
                                            database_url=database_url)
            ev_id = dv.record_evidence(
                verification_id, cid, claim,
                evidence_type, ref, digest, database_url=database_url,
            )
            if ev_id:
                evidence_ids.setdefault(cid, []).append(ev_id)
        except RuntimeError as exc:
            logger.warning("evidence store rejected verification=%s criterion=%s: %s",
                           verification_id, cid, exc)
    return evidence_ids


def _apply_verification_verdict(delegation_id: str, verification_id: int,
                                result: dict[str, Any], *, database_url: str) -> dict[str, Any]:
    """ترجمة حكم التحقق إلى انتقال حالة التفويض (باتجاه واحد: verification → delegation)."""
    verdict = result.get("verdict", "")
    if verdict == dv.VSTATE_APPROVED:
        dl.transition(delegation_id, dl.STATUS_COMPLETED_VERIFIED, database_url=database_url)
        return {"status": dl.STATUS_COMPLETED_VERIFIED, "verdict": verdict,
                "reason": result.get("reason", "approved"), "needs_human": False}
    if verdict in (dv.VSTATE_SKIP, dv.VSTATE_REJECTED) and result.get("reason") == "no_evidence":
        # رفض آلي لعدم نزاهة الحكم: نتيجة المنفّذ تبقى غير موثقة، لا فشل زائف لها
        dl.transition(delegation_id, dl.STATUS_NEEDS_HUMAN,
                      error="verification:no_evidence_verdict_rejected",
                      database_url=database_url)
        return {"status": dl.STATUS_NEEDS_HUMAN, "verdict": verdict,
                "reason": "no_evidence", "needs_human": True}
    if verdict == dv.VSTATE_NEEDS_HUMAN:
        dl.transition(delegation_id, dl.STATUS_NEEDS_HUMAN, database_url=database_url)
        return {"status": dl.STATUS_NEEDS_HUMAN, "verdict": verdict,
                "reason": result.get("reason", "needs_human"), "needs_human": True}
    if verdict == dv.VSTATE_FAILED_TO_VERIFY:
        dl.transition(delegation_id, dl.STATUS_NEEDS_HUMAN,
                      error="verification_failed", database_url=database_url)
        return {"status": dl.STATUS_NEEDS_HUMAN, "verdict": verdict,
                "reason": result.get("reason", "failed_to_verify"), "needs_human": True}
    if verdict == dv.VSTATE_SKIP:
        return {"status": dl.STATUS_COMPLETED, "verdict": verdict,
                "reason": result.get("reason", "skip"), "needs_human": False}
    # NEEDS_REVISION بعد استنفاد الجولات ⇒ NEEDS_HUMAN (بلا اعتماد صامت)
    dl.transition(delegation_id, dl.STATUS_NEEDS_HUMAN,
                  error=f"verification:{result.get('reason', verdict)}",
                  database_url=database_url)
    return {"status": dl.STATUS_NEEDS_HUMAN, "verdict": verdict,
            "reason": result.get("reason", verdict), "needs_human": True}


async def _fail_to_verify(delegation_id: str, verification_id: int, reason: str,
                          database_url: str) -> dict[str, Any]:
    """V2-4: فشل التحقق — نتيجة المنفّذ تبقى محفوظة حرفيًا، والمهمة NEEDS_HUMAN."""
    dv.failed_to_verify(verification_id, reason, database_url=database_url)
    dl.transition(delegation_id, dl.STATUS_NEEDS_HUMAN, error=f"verification_failed:{reason}",
                  database_url=database_url)
    return {"status": dl.STATUS_NEEDS_HUMAN, "verdict": dv.VSTATE_FAILED_TO_VERIFY,
            "reason": reason, "needs_human": True}


CLOSABLE_FINAL_STATUSES = frozenset({dl.STATUS_COMPLETED_VERIFIED, dl.STATUS_NEEDS_HUMAN, dl.STATUS_BLOCKED})


def assert_container_closable(entries: list[dict[str, Any]], database_url: str = "") -> None:
    """حارس الإغلاق V2-5 على مستوى مجموعة تفويضات (خطة/حاوية) — استعلام حتمي.

    كل عنصر: {"delegation_id", "status"}. المقبول: COMPLETED_VERIFIED /
    NEEDS_HUMAN / BLOCKED، أو COMPLETED بآخر حكم SKIP. REJECTED أو
    NEEDS_REVISION أو غير متحققة تمنع الإغلاق بخطأ يسمّي المعوّقات.
    """
    if not database_url:
        database_url = dl._settings_url()
    blockers: list[str] = []
    for entry in entries:
        delegation_id = str(entry.get("delegation_id", ""))
        status = str(entry.get("status", ""))
        if status in CLOSABLE_FINAL_STATUSES:
            continue
        latest = dv.latest_verification_for_delegation(delegation_id, database_url=database_url)
        verdict = (latest or {}).get("verdict", "")
        if status == dl.STATUS_COMPLETED and verdict == dv.VSTATE_SKIP:
            continue
        blockers.append(f"{delegation_id}:{status or 'unknown'}:{verdict or 'unverified'}")
    if blockers:
        raise RuntimeError(
            "closure_guard: container cannot close; unresolved tasks: " + "; ".join(blockers[:20])
        )


def get_verification_summary(
    delegation_id: str = "",
    run_id: str = "",
    database_url: str = "",
) -> dict[str, Any]:
    """ملخّص التحقق للمالك (قراءة فقط — لا أداة اعتماد بأي يد)."""
    if not database_url:
        database_url = dl._settings_url()
    if not database_url:
        return {"error": "database_url_not_configured"}
    dv.ensure_schema(database_url)
    import psycopg

    query = (
        "SELECT id, delegation_id, run_id, task_id, attempt_no, verifier_agent, "
        "executor_agent, task_kind, scope, scope_reason, verdict, notes, created_at "
        "FROM delegation_verifications "
    )
    params: list[Any] = []
    if delegation_id:
        query += "WHERE delegation_id = %s "
        params.append(delegation_id)
    elif run_id:
        query += "WHERE run_id = %s "
        params.append(run_id)
    else:
        return {"error": "delegation_id_or_run_id_required"}
    query += "ORDER BY created_at LIMIT 50"
    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()
    return {"count": len(rows), "verifications": [
        {"id": int(r[0]), "delegation_id": str(r[1]), "run_id": r[2], "task_id": r[3],
         "attempt_no": int(r[4]), "verifier_agent": r[5], "executor_agent": r[6],
         "task_kind": r[7], "scope": r[8], "scope_reason": r[9], "verdict": r[10],
         "notes": r[11], "created_at": r[12].isoformat() if r[12] else None}
        for r in rows
    ]}
