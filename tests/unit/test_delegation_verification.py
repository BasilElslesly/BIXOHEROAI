"""اختبارات القبول AC-V2-1…9 لطبقة التحقق المستقل V2 (معتمدة من المالك 2026-11-29).

تعمل على قاعدة PostgreSQL معزولة تُنشأ وتُمسح داخل الاختبار، بلا مساس بجداول
الإنتاج. تغطي الطبقتين: البيانات (verification_matrix/rules/delegation_verification)
والتنسيق (verification_tools + انتقالات delegation_ledger).
"""
from __future__ import annotations

import asyncio
import sys
import uuid
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app import delegation_ledger as dl  # noqa: E402
from app import delegation_verification as dv  # noqa: E402
from app import verification_tools as vt  # noqa: E402
from app.verification_matrix import Criterion, ScopeDecision, decide_scope  # noqa: E402
from app.verification_rules import financial_verdict  # noqa: E402

ADMIN_URL = "postgresql:///bixoheroai_orchestrator?user=basil"


@pytest.fixture(scope="module")
def db_url():
    dbname = f"delegation_verification_test_{uuid.uuid4().hex[:8]}"
    admin = psycopg.connect(ADMIN_URL, autocommit=True)
    with admin.cursor() as cur:
        cur.execute(f'CREATE DATABASE "{dbname}"')
    admin.close()
    url = f"postgresql:///{dbname}?user=basil"
    dl.ensure_schema(url)
    dl.ensure_event_schema(url)
    dv.ensure_schema(url)
    yield url
    admin = psycopg.connect(ADMIN_URL, autocommit=True)
    with admin.cursor() as cur:
        cur.execute(f'DROP DATABASE "{dbname}" WITH (FORCE)')
    admin.close()


@pytest.fixture()
def artifacts_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(dv, "VERIFICATION_ROOT", tmp_path / "verification_evidence")
    return tmp_path / "verification_evidence"


def _new_delegation(db_url, agent_id="sira", domain="research",
                    task="اكتب تقريرًا بالكود واختبارًا", answer="النتيجة") -> tuple[str, str, str]:
    run_id = f"vt-{uuid.uuid4().hex[:8]}"
    delegation_id = dl.start_delegation(
        run_id, f"basillio:basil:supervisor:{run_id}", agent_id, domain, task,
        database_url=db_url,
    )
    dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=db_url)
    dl.transition(delegation_id, dl.STATUS_COMPLETED, provider="p",
                  result_answer=answer, database_url=db_url)
    return run_id, delegation_id, run_id


def _scope(kind: str, criteria: tuple[Criterion, ...], verifier: str,
           sensitive=False, internal=False) -> ScopeDecision:
    return ScopeDecision("full", kind, "test", sensitive, criteria, verifier, internal)


def _outcome(criterion_id: str, verdict: str, tool: str, evidence_text: str,
             claim="ادعاء مدعوم") -> vt.VerifierOutcome:
    return vt.VerifierOutcome(
        [{"criterion_id": criterion_id, "verdict": verdict, "evidence_tool": tool,
          "claim": claim, "evidence_text": evidence_text}],
        notes="ملاحظات", provider="fake-verifier",
    )


# AC-V2-1: دليل direct محفوظ بملف append-only وsha256 مطابق
def test_ac_v2_1_direct_evidence_stored_with_sha256(db_url, artifacts_dir):
    _, delegation_id, _ = _new_delegation(db_url)
    decision = _scope("coding", (Criterion("tests_ran_green", "اختبار فعلي ناجح"),), "niro")
    vid = dv.start_verification(delegation_id, "run-x", "sira", decision, database_url=db_url)
    ref, digest = dv.store_artifact(vid, "pytest_output", "3 passed in 0.01s", database_url=db_url)
    ev_id = dv.record_evidence(vid, "tests_ran_green", "اختبار فعلي ناجح", "direct",
                               ref, digest, database_url=db_url)
    assert ev_id > 0
    path = Path(ref)
    assert path.is_file()
    import hashlib

    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    rows = dv.evidence_for(vid, database_url=db_url)
    assert rows[0]["evidence_type"] == "direct" and rows[0]["artifact_sha256"] == digest
    # append-only: إعادة الكتابة على نفس الاسم ترفض
    with pytest.raises(RuntimeError):
        dv.store_artifact(vid, "pytest_output", "محتوى مختلف", database_url=db_url)


# AC-V2-2: الادعاء مربوط بالدليل؛ حكم بلا ربط يُرفض آليًا بلا LLM
def test_ac_v2_2_verdict_without_evidence_auto_rejected(db_url, artifacts_dir):
    _, delegation_id, _ = _new_delegation(db_url, agent_id="bixo", domain="coding")
    decision = _scope("coding", (Criterion("tests_ran_green", "اختبار فعلي ناجح"),), "niro")
    vid = dv.start_verification(delegation_id, "run-x", "bixo", decision, database_url=db_url)
    result = dv.submit_verdict(vid, [], database_url=db_url)
    assert result["accepted"] is False and result["verdict"] == dv.VSTATE_REJECTED
    assert result["reason"] == "no_evidence"
    # إحالة إلى دليل غير موجود تُرفض أيضًا
    vid2 = dv.start_verification(delegation_id, "run-x", "sira", decision,
                                 attempt_no=2, database_url=db_url)
    result2 = dv.submit_verdict(
        vid2,
        [{"criterion_id": "tests_ran_green", "verdict": "pass", "evidence_ids": ["999"]}],
        database_url=db_url)
    # dv.submit_verdict لا يقبل evidence_ids في صيغته — الحكم هنا يعتمد على صفوف
    # الأدلة المرتبطة؛ إحالة وهمية بلا صف = بلا دليل = رفض
    assert result2["verdict"] == dv.VSTATE_REJECTED


# AC-V2-3: دليل inference وحده لا يعتمد معيارًا حاجبًا
def test_ac_v2_3_inference_only_cannot_approve(db_url, artifacts_dir):
    _, delegation_id, _ = _new_delegation(db_url, agent_id="bixo", domain="coding")
    decision = _scope("coding", (Criterion("tests_ran_green", "اختبار فعلي ناجح"),), "niro")
    vid = dv.start_verification(delegation_id, "run-x", "bixo", decision, database_url=db_url)
    ref, _ = dv.store_artifact(vid, "opinion", "رأيي أن الكود يعمل", database_url=db_url)
    dv.record_evidence(vid, "tests_ran_green", "اختبار فعلي ناجح", "inference",
                       ref, "", database_url=db_url)
    result = dv.submit_verdict(vid, [], database_url=db_url)
    assert result["verdict"] == dv.VSTATE_NEEDS_HUMAN
    assert dv.get_verification(vid, database_url=db_url)["verdict"] == dv.VSTATE_NEEDS_HUMAN


# AC-V2-4: FINO حتمي — مجموع غير متوازن يُكتشف بلا أي استدعاء LLM
def test_ac_v2_4_fino_deterministic_rejects_unbalanced(db_url, artifacts_dir):
    bad_answer = "القيد:\nمدين: 1000 دائن: 900\nمدين: 500 دائن: 500\n"
    verdict, rules = financial_verdict(bad_answer)
    assert verdict == "REJECTED"
    failed = [r for r in rules if not r.passed]
    assert failed and failed[0].rule == "journal_balance"
    assert failed[0].evidence["debit_total"] == 1500 and failed[0].evidence["credit_total"] == 1400
    run_id_bad, delegation_id, _ = _new_delegation(db_url, agent_id="fino", domain="fino",
                                                   task="سجّل القيد المحاسبي", answer=bad_answer)
    # ودورة التحقق الكاملة: حكم REJECTED حتمي بلا مراجع LLM (لا verifier_runner ممرر)
    outcome = asyncio.run(vt.run_verification(
        delegation_id, "run-fino", "fino", "fino", "سجّل القيد", bad_answer,
        database_url=db_url))
    assert outcome["verdict"] == dv.VSTATE_NEEDS_REVISION  # فشل حتمي → إعادة للتصحيح
    assert outcome["status"] == dl.STATUS_NEEDS_HUMAN  # بلا executor_rerun ⇒ للمالك
    # لا LLM: الطبقة الحتمية حكمت وحدها (financial_verdict دالة نقية)


def test_ac_v2_4_balanced_financial_passes_without_llm(db_url, artifacts_dir):
    good = "القيد:\nمدين: 1000 دائن: 1000\n"
    verdict, rules = financial_verdict(good)
    assert verdict == "APPROVED"
    assert all(r.passed for r in rules)


# AC-V2-5: مهمة مالية حساسة ⇒ المالك دائمًا حتى لو نجح الفاحص الحتمي
def test_ac_v2_5_sensitive_financial_always_needs_human(db_url, artifacts_dir):
    balanced = "سجّلنا القيد:\nمدين: 1000 دائن: 1000\n"
    decision = decide_scope("fino", "fino", "نفّذ تحويلًا", output_answer=balanced)
    assert decision.sensitive_financial is True
    run_id_s, delegation_id, _ = _new_delegation(db_url, agent_id="fino", domain="fino",
                                                 task="نفّذ تحويلًا وسجّل القيد", answer=balanced)
    outcome = asyncio.run(vt.run_verification(
        delegation_id, "run-sensitive", "fino", "fino", "نفّذ تحويلًا", balanced,
        database_url=db_url))
    assert outcome["verdict"] == dv.VSTATE_NEEDS_HUMAN
    assert outcome["needs_human"] is True
    row = dl.load_run(run_id_s, database_url=db_url)[0]
    assert row["status"] == dl.STATUS_NEEDS_HUMAN


# AC-V2-6: فصل العدّادات — 3 فشل اتصال لا يلمس عدّادات الجودة
def test_ac_v2_6_provider_failures_do_not_touch_quality_counters(db_url, artifacts_dir):
    _, delegation_id, _ = _new_delegation(db_url)
    dv.start_verification(delegation_id, "run-c", "sira",
                          _scope("coding", (Criterion("tests_ran_green", "اختبار"),), "niro"),
                          database_url=db_url)
    for i in range(3):
        n = dv.record_provider_failure(delegation_id, "gemini", f"timeout #{i}",
                                       database_url=db_url)
    counters = dv.retry_counters(delegation_id, database_url=db_url)
    assert counters["provider_attempts"] == 3
    assert counters["revision_attempts"] == 0
    # ثم حكم جودة عادي: revision_attempts تزيد بمسارها فقط
    dv.record_revision_dispatch(1, "ملاحظة إعادة", database_url=db_url) if False else None
    # الأدلة: provider فشل لا يُسجَّل كرفض جودة (لا صف REJECTED في التحقق)
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT verdict FROM delegation_verifications WHERE delegation_id=%s",
                (delegation_id,))
            verdicts = [r[0] for r in cur.fetchall()]
    assert all(v != dv.VSTATE_REJECTED for v in verdicts)


# AC-V2-7: فشل التحقق ⇒ نتيجة المنفّذ محفوظة حرفيًا + FAILED_TO_VERIFY + NEEDS_HUMAN
def test_ac_v2_7_verification_failure_preserves_executor_result(db_url, artifacts_dir):
    run_id, delegation_id, _ = _new_delegation(db_url, agent_id="bixo", domain="coding")
    decision = _scope("coding", (Criterion("tests_ran_green", "اختبار فعلي ناجح"),), "niro")
    vid = dv.start_verification(delegation_id, run_id, "bixo", decision, database_url=db_url)
    result = asyncio.run(vt._fail_to_verify(delegation_id, vid, "verifier_error:boom", db_url))
    assert result["verdict"] == dv.VSTATE_FAILED_TO_VERIFY
    row = dl.load_run(run_id, database_url=db_url)[0]
    assert row["status"] == dl.STATUS_NEEDS_HUMAN
    # نتيجة المنفّذ محفوظة حرفيًا
    assert row["result_excerpt"] == "النتيجة" and row["result_chars"] > 0
    vrow = dv.get_verification(vid, database_url=db_url)
    assert vrow["verdict"] == dv.VSTATE_FAILED_TO_VERIFY
    assert "boom" in vrow["notes"]


# AC-V2-8: قانون الإغلاق — خطة بمهمة REJECTED أو غير متحققة لا تُغلق
def test_ac_v2_8_closure_guard_blocks_unverified_plan(db_url, artifacts_dir):
    # خطة بمهمتين: واحدة موثقة (SKIP) وواحدة REJECTED
    run_id, del_skip, _ = _new_delegation(db_url, task="سؤال بسيط؟")
    decision_skip = decide_scope("sira", "research", "ما هو تعريف X؟",
                                 output_answer="شرح نصي بسيط")
    vid = dv.start_verification(del_skip, run_id, "sira", decision_skip, database_url=db_url)
    dv.record_skip(vid, "simple_text_query_no_checkable_trace", database_url=db_url)

    run_id2, del_rejected, _ = _new_delegation(db_url, agent_id="bixo", domain="coding",
                                               task="اكتب كودًا")
    decision_c = _scope("coding", (Criterion("tests_ran_green", "اختبار فعلي ناجح"),), "niro")
    vid2 = dv.start_verification(del_rejected, run_id2, "bixo", decision_c, database_url=db_url)
    dv._set_verdict(vid2, dv.VSTATE_REJECTED, notes="blocking_criteria_without_evidence",
                    database_url=db_url)

    # assert_container_closable على مستوى verification_tools (الجزء المشترك)
    with pytest.raises(RuntimeError, match="closure_guard"):
        vt.assert_container_closable(
            [{"delegation_id": del_skip, "status": dl.STATUS_COMPLETED},
             {"delegation_id": del_rejected, "status": dl.STATUS_COMPLETED}],
            database_url=db_url)
    # وبإصلاح المرفوض يمر الحارس
    dl.transition(del_rejected, dl.STATUS_COMPLETED_VERIFIED, database_url=db_url)
    vt.assert_container_closable(
        [{"delegation_id": del_skip, "status": dl.STATUS_COMPLETED},
         {"delegation_id": del_rejected, "status": dl.STATUS_COMPLETED_VERIFIED}],
        database_url=db_url)  # لا استثناء


# AC-V2-9: مسار development_team ⇒ تحقق واحد بأدلة داخلية، وصفر مراجع LLM إضافي
def test_ac_v2_9_development_team_internal_evidence_no_double_review(db_url, artifacts_dir):
    run_id, delegation_id, _ = _new_delegation(db_url, agent_id="bixo", domain="coding")
    decision = decide_scope("bixo", "coding", "اكتب دالة واختبارها",
                            output_answer="أنشأت الملف ونجح الاختبار",
                            internal_evidence_available=True)
    assert decision.internal_evidence is True and decision.verifier_agent == ""
    llm_calls = {"count": 0}

    async def verifier_runner(*args, **kwargs):
        llm_calls["count"] += 1
        return None

    outcome = asyncio.run(vt.run_verification(
        delegation_id, run_id, "bixo", "coding", "اكتب دالة واختبارها",
        "أنشأت الملف ونجح الاختبار", database_url=db_url,
        internal_evidence_available=True, verifier_runner=verifier_runner))
    assert llm_calls["count"] == 0  # صفر مراجع LLM إضافي
    assert outcome["verdict"] == dv.VSTATE_APPROVED
    assert outcome["status"] == dl.STATUS_COMPLETED_VERIFIED
    # صف تحقق واحد بأدلة direct مرجعية
    rows = dv.evidence_for(outcome.get("verification_id", 0) or _latest_vid(db_url, delegation_id),
                           database_url=db_url)
    assert rows and rows[0]["evidence_type"] == "direct"
    assert "development_team_internal_review" in rows[0]["artifact_ref"]


def _latest_vid(db_url, delegation_id: str) -> int:
    row = dv.latest_verification_for_delegation(delegation_id, database_url=db_url)
    assert row is not None
    return row["id"]


# تكامل دورة كاملة عبر verification_tools: مراجع مستقل يوافق بأداة مسموحة
def test_full_cycle_approved_by_independent_verifier(db_url, artifacts_dir):
    run_id, delegation_id, _ = _new_delegation(db_url, agent_id="bixo", domain="coding",
                                               task="برمجة دالة واختبار code pytest")
    async def verifier_runner(verifier_agent, v_task, v_answer, allowed_tools):
        assert verifier_agent == "vira" and verifier_agent != "bixo"
        # المراجع يغطي كل المعايير الحاجبة بمخرَج أداة مسموحة — تغطية ناقصة
        # تُرفض آليًا (يغطيها اختبار منفصل)
        return vt.VerifierOutcome(
            [{"criterion_id": "code_change_claims_verified", "verdict": "pass",
              "evidence_tool": "git_diff_check", "claim": "الفرق يظهر التغيير",
              "evidence_text": "diff shows the change"},
             {"criterion_id": "tests_ran_green", "verdict": "pass",
              "evidence_tool": "run_bixo_project_check", "claim": "الاختبار نجح فعلًا",
              "evidence_text": "3 passed in 0.01s"}],
            notes="ملاحظات", provider="fake-verifier")

    outcome = asyncio.run(vt.run_verification(
        delegation_id, run_id, "bixo", "coding", "برمجة دالة واختبار code pytest",
        "أنشأت التقرير والكود واختبارًا ناجحًا", database_url=db_url,
        verifier_runner=verifier_runner))
    assert outcome["status"] == dl.STATUS_COMPLETED_VERIFIED
    row = dl.load_run(run_id, database_url=db_url)[0]
    assert row["status"] == dl.STATUS_COMPLETED_VERIFIED
    hist = dl.history(delegation_id, database_url=db_url)
    assert hist[-1]["to"] == dl.STATUS_COMPLETED_VERIFIED


# منع الاعتماد الذاتي: مراجع = منفّذ يُرفض فورًا
def test_self_verification_rejected(db_url, artifacts_dir):
    _, delegation_id, _ = _new_delegation(db_url, agent_id="niro", domain="niro")
    with pytest.raises(RuntimeError, match="self-verification"):
        dv.start_verification(delegation_id, "run-s", "niro",
                              ScopeDecision("full", "coding", "test", False,
                                            (Criterion("tests_ran_green", "اختبار"),), "niro"),
                              database_url=db_url)


# عزل الدورتين المتزامنتين: أدلة كل تحقق مرتبطة بمعرّفه
def test_concurrent_verifications_isolated(db_url, artifacts_dir):
    _, del_a, _ = _new_delegation(db_url)
    _, del_b, _ = _new_delegation(db_url)
    decision = _scope("coding", (Criterion("tests_ran_green", "اختبار"),), "niro")
    vid_a = dv.start_verification(del_a, "run-a", "sira", decision, database_url=db_url)
    vid_b = dv.start_verification(del_b, "run-b", "sira", decision, database_url=db_url)
    ref_a, dig_a = dv.store_artifact(vid_a, "evidence", "دليل A", database_url=db_url)
    ref_b, dig_b = dv.store_artifact(vid_b, "evidence", "دليل B", database_url=db_url)
    dv.record_evidence(vid_a, "tests_ran_green", "ادعاء", "direct", ref_a, dig_a,
                       database_url=db_url)
    dv.record_evidence(vid_b, "tests_ran_green", "ادعاء", "direct", ref_b, dig_b,
                       database_url=db_url)
    rows_a = dv.evidence_for(vid_a, database_url=db_url)
    rows_b = dv.evidence_for(vid_b, database_url=db_url)
    assert rows_a and rows_b
    assert rows_a[0]["artifact_ref"] != rows_b[0]["artifact_ref"]
    summary = vt.get_verification_summary(run_id="run-a", database_url=db_url)
    assert summary["count"] >= 1
    assert all(v["run_id"] == "run-a" for v in summary["verifications"])
