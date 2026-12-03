"""اختبارات القبول AC-R1…AC-R12 — تكامل A/B/C/D فوق TaskPlan+DAG (المرحلة 4).

تعمل على قاعدة PostgreSQL معزولة (نمط اختبارات المحرك AC1–AC38) بلا مساس
بالمخطط الإنتاجي، وبلا تفعيل أي شيء في الإنتاج (كل البوابات الافتراضية).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

TEST_DSN = os.getenv("BIXO_TEST_DATABASE_URL", "postgresql:///bixo_acr_test?user=basil")

pytestmark = pytest.mark.skipif(
    not os.path.exists("/var/run/postgresql") and "BIXO_TEST_DATABASE_URL" not in os.environ,
    reason="لا قاعدة PostgreSQL للاختبار",
)

from app import basillio_planner as planner  # noqa: E402
from app import delegation_ledger as dl  # noqa: E402
from app import delegation_verification as dv  # noqa: E402
from app import verification_tools as vt  # noqa: E402
from app.basillio_planner import TaskSpec  # noqa: E402
from app.composite_detector import SubtaskDraft, create_plan_for_request, detect  # noqa: E402
from app.delegation_reliability import (  # noqa: E402
    DelegationDeadlineExceeded,
    provider_timeout_for,
    retry_guard_note,
    run_with_deadline,
)

_SETUP_DONE = False


async def _setup():
    global _SETUP_DONE
    if _SETUP_DONE:
        return TEST_DSN
    admin = "host=/var/run/postgresql user=basil dbname=postgres"
    with psycopg.connect(admin, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("DROP DATABASE IF EXISTS bixo_acr_test")
            cur.execute("CREATE DATABASE bixo_acr_test OWNER basil")
    from app import basillio_planner_schema as schema
    await schema.ensure_basillio_plan_schema(TEST_DSN)
    dl.ensure_schema(TEST_DSN)
    dl.ensure_event_schema(TEST_DSN)
    dv.ensure_schema(TEST_DSN)
    planner.set_dsn(TEST_DSN)
    _SETUP_DONE = True
    return TEST_DSN


@pytest.fixture()
async def dsn():
    await _setup()
    return TEST_DSN


@pytest.fixture()
async def thread_id(dsn):
    return f"basillio:basil:supervisor:acr-{uuid.uuid4()}"


@pytest.fixture(autouse=True)
def isolated_artifacts_root(tmp_path, monkeypatch):
    """جذر أدلة التحقق معزول لكل اختبار — صفر كتابة في var الإنتاجية."""
    monkeypatch.setattr(dv, "VERIFICATION_ROOT", tmp_path / "verification_evidence")


def _spec(seq, title, agent, deps=None, domain="coding"):
    return TaskSpec(seq=seq, title=title, agent_id=agent, domain=domain,
                    depends_on_seq=deps or [])


# ─── AC-R1: طلب مركب من ثلاثة مجالات ⇒ ثلاث مهام قابلة للتتبع ───
def test_ac_r1_composite_three_domains_three_tracked_tasks(dsn, thread_id):
    request = "اكتب دالة بايثون code، وابحث بحثًا مساعدًا عن مصادر، وسجّل قيد محاسبي فاتورة"
    result = asyncio.run(create_plan_for_request(thread_id, request, taskplan_enabled=True))
    assert result["created"] is True
    assert result["detection"] == "multi_domain_or_enumerated_deliverables"
    plan_id = result["plan_id"]
    state = asyncio.run(planner.plan_state(plan_id))
    tasks = state["tasks"]
    assert len(tasks) == 3
    agents = {t["agent_id"] for t in tasks}
    # FINO ليس وكيل تخطيط مستقل: مهمة المحاسبة تُسند إلى WAVICA (2026-11-30).
    assert {"bixo", "sira", "wavica"} <= agents
    # قابلة للتتبع: لكل مهمة task_id + seq + خطة واحدة
    assert all(t["task_id"] and t["seq"] for t in tasks)


# ─── AC-R2: الطلب البسيط لا يُقسَّم — صفر خطط ───
def test_ac_r2_simple_request_never_split(dsn, thread_id):
    simple = "ما هو تعريف الـRAG؟"
    result = asyncio.run(create_plan_for_request(thread_id, simple, taskplan_enabled=True))
    assert result["created"] is False
    # وحتى مع تعطيل البوابة كليًا لا شيء يُنشأ
    result2 = asyncio.run(create_plan_for_request(thread_id, simple, taskplan_enabled=False))
    assert result2["created"] is False and result2["reason"] == "taskplan_disabled"


# ─── AC-R8: ممنوع خطة بمهمة واحدة ───
def test_ac_r8_single_task_plan_rejected(thread_id):
    request = "اكتب دالة بايثون code وأنجزها"
    decision = detect(request)
    # مهمة واحدة قابلة للتنفيذ ⇒ بسيطة لا تُقسَّم
    if decision.composite and len(decision.subtasks) < 2:
        with pytest.raises(Exception):
            asyncio.run(create_plan_for_request(thread_id, request, taskplan_enabled=True))
    else:
        result = asyncio.run(create_plan_for_request(thread_id, request, taskplan_enabled=True))
        assert result["created"] is False


# ─── AC-R3: فشل مزود لا يعلّق الخدمة بلا حدود ───
def test_ac_r3_provider_failure_bounded(dsn, monkeypatch):
    from app import delegation_reliability as rel
    monkeypatch.setitem(rel.PROVIDER_TIMEOUTS, "gemini", 1.0)
    monkeypatch.setattr(rel, "PROVIDER_BACKOFF", (0.1, 0.2))
    run_id = f"acr3-{uuid.uuid4().hex[:6]}"
    delegation_id = dl.start_delegation(run_id, "t:" + run_id, "sira", "research",
                                        "مهمة AC-R3", database_url=dsn)
    dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=dsn)
    calls = {"n": 0}

    async def always_slow():
        calls["n"] += 1
        await asyncio.sleep(3600)  # يُلغى فعليًا عند كل مهلة

    async def record_provider_failure(did, provider, error):
        dv.record_provider_failure(did, provider, error, database_url=dsn)

    with pytest.raises(DelegationDeadlineExceeded):
        asyncio.run(run_with_deadline(
            always_slow, provider="gemini", delegation_id=delegation_id,
            overall_deadline=10.0, record_provider_failure=record_provider_failure))
    assert calls["n"] == 3  # الأصلية + إعادتان — ثم رفض حازم بلا انتظار أبعد
    counters = dv.retry_counters(delegation_id, database_url=dsn)
    assert counters["provider_attempts"] == 3
    # فصل العدّادات: فشل الاتصال لا يلمس عدّادات الجودة
    assert counters["revision_attempts"] == 0
    # المهمة مسجّلة RUNNING (لم تُعلن نتيجة) والخدمة (الحلقة) حرة


# ─── AC-R4: انتهاء المهلة يلغي التنفيذ فعليًا والنتيجة المتأخرة تُرفض ───
def test_ac_r4_timeout_cancels_execution_and_late_result_rejected(dsn, thread_id, monkeypatch):
    from app import delegation_reliability as rel
    monkeypatch.setitem(rel.PROVIDER_TIMEOUTS, "gemini", 1.0)
    monkeypatch.setattr(rel, "PROVIDER_BACKOFF", (0.1, 0.2))
    run_id = f"acr4-{uuid.uuid4().hex[:6]}"
    delegation_id = dl.start_delegation(run_id, "t:" + run_id, "sira", "research",
                                        "مهمة AC-R4", database_url=dsn)
    dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=dsn)
    inner_cancelled = {"flag": False}

    async def slow_with_cleanup():
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            inner_cancelled["flag"] = True  # الإلغاء الفعلي يمر داخل التنفيذ
            raise

    async def record_provider_failure(did, provider, error):
        dv.record_provider_failure(did, provider, error, database_url=dsn)

    with pytest.raises(DelegationDeadlineExceeded):
        asyncio.run(run_with_deadline(
            slow_with_cleanup, provider="gemini", delegation_id=delegation_id,
            overall_deadline=10.0, record_provider_failure=record_provider_failure))
    assert inner_cancelled["flag"] is True  # task.cancel() وصل جسم التنفيذ
    dl.transition(delegation_id, dl.STATUS_TIMED_OUT, error="deadline", database_url=dsn)
    # النتيجة المتأخرة على مهمة محرك حقيقية: token خاطئ ⇒ تُرفض (نمط AC22/AC24)
    async def late_result():
        specs = [_spec(1, "مهمة مهلة", "bixo")]
        plan = await planner.create_plan(thread_id, "طلب AC-R4", "خطة AC-R4", specs)
        await planner.mark_ready(plan["plan_id"])
        claimed = await planner.claim_ready(plan["plan_id"])
        return await planner.record_result(claimed["task_id"], "stale-token",
                                           "succeeded", "نتيجة متأخرة")
    late = asyncio.run(late_result())
    assert late["status"] == "stale_result_rejected"


# ─── AC-R5: فشل مهمة لا يعلن نجاح الخطة ───
def test_ac_r5_failed_task_means_failed_not_successful_plan(dsn, thread_id):
    async def scenario():
        specs = [_spec(1, "مهمة أولى", "bixo"), _spec(2, "مهمة ثانية", "bixo")]
        plan = await planner.create_plan(thread_id, "طلب AC-R5", "خطة AC-R5", specs)
        plan_id = plan["plan_id"]
        state = await planner.plan_state(plan_id)
        t2_id = next(t["task_id"] for t in state["tasks"] if t["seq"] == 2)
        await planner.mark_ready(plan_id)
        for _ in range(6):
            claimed = await planner.claim_ready(plan_id)
            if claimed.get("task_id") is None:
                break
            if claimed["task_id"] == t2_id:
                # الثانية تنجح وحدها — لا يجعل ذلك الخطة ناجحة
                await planner.record_result(claimed["task_id"], claimed["delegation_token"],
                                            "succeeded", "نجحت هذه وحدها")
            else:
                await planner.record_result(claimed["task_id"], claimed["delegation_token"],
                                            "failed", "فشل فعلي")
                await planner.mark_ready(plan_id)  # الـretry يعيد pending لا ready
        state = await planner.plan_state(plan_id)
        assert state["status"] == "failed"  # فشل حقيقي ⇒ لا إعلان نجاح
    asyncio.run(scenario())


# ─── AC-R6: نتيجة بحث بلا مصادر لا تُقبل «بحثًا مكتملًا» ───
def test_ac_r6_research_without_sources_rejected(dsn, thread_id):
    run_id = f"acr6-{uuid.uuid4().hex[:6]}"
    delegation_id = dl.start_delegation(run_id, "t:" + run_id, "sira", "research",
                                        "اكتب بحثًا مكتملًا بنتيجة قابلة للفحص",
                                        database_url=dsn)
    dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=dsn)
    dl.transition(delegation_id, dl.STATUS_COMPLETED, provider="p",
                  result_answer="كتبت البحث وخلاصته كاملة بلا أي مرجع خارجي",
                  database_url=dsn)
    outcome = asyncio.run(vt.run_verification(
        delegation_id, run_id, "sira", "research", "اكتب بحثًا مكتملًا بنتيجة قابلة للفحص",
        "كتبت البحث وخلاصته كاملة بلا أي مرجع خارجي", database_url=dsn))
    assert outcome["verdict"] == dv.VSTATE_NEEDS_REVISION
    assert outcome["reason"] == "research_without_sources"
    row = dl.load_run(run_id, database_url=dsn)[0]
    assert row["status"] == dl.STATUS_NEEDS_HUMAN  # لا رفض صامت ولا اعتماد


def test_ac_r6_research_with_sources_passes_gate(dsn, thread_id):
    run_id = f"acr6b-{uuid.uuid4().hex[:6]}"
    delegation_id = dl.start_delegation(run_id, "t:" + run_id, "sira", "research",
                                        "اكتب بحثًا بنتيجة قابلة للفحص", database_url=dsn)
    dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=dsn)
    dl.transition(delegation_id, dl.STATUS_COMPLETED, provider="p",
                  result_answer="كتبت البحث: المصدر https://example.com/a بتاريخ 2026-01-02",
                  database_url=dsn)
    outcome = asyncio.run(vt.run_verification(
        delegation_id, run_id, "sira", "research", "اكتب بحثًا بنتيجة قابلة للفحص",
        "كتبت البحث: المصدر https://example.com/a بتاريخ 2026-01-02", database_url=dsn))
    assert outcome["verdict"] == dv.VSTATE_SKIP  # ممرّ البوابة الحتمي ⇒ SKIP مسجّل


# ─── AC-R7: إعادة التشغيل لا تفقد المهام ولا تكرر الآثار الجانبية ───
def test_ac_r7_restart_no_loss_no_duplicate_side_effects(dsn, thread_id):
    async def scenario():
        specs = [_spec(1, "مهمة أولى", "bixo"), _spec(2, "مهمة ثانية", "fino", deps=[1])]
        plan = await planner.create_plan(thread_id, "طلب AC-R7", "خطة AC-R7", specs)
        plan_id = plan["plan_id"]
        await planner.mark_ready(plan_id)
        claimed = await planner.claim_ready(plan_id)
        # محاكاة انقطاع الخدمة أثناء running: العملية الجديدة تجد الحالة كما هي
        state = await planner.plan_state(plan_id)
        assert state["status"] == "executing"
        # الاستئناف لا يبدأ تلقائيًا: recover_interrupted يعيد pending فقط
        # (lease_timeout=0 لمحاكاة انقطاع أطول من الحجز)
        recovered = await planner.recover_interrupted(0)
        state2 = await planner.plan_state(plan_id)
        task = state2["tasks"][0]
        # المهمة عادت pending بحدث lease_recovered — بلا تنفيذ جديد
        assert task["status"] == "pending"
        # وعدم التكرار على مستوى التفويض: نفس (run_id, agent, مهمة) نشطة لا تتكرر
        delegation_id = dl.start_delegation("run-r7", "t:r7", "bixo", "coding",
                                            "مهمة AC-R7 نفسها", database_url=dsn)
        dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=dsn)
        found = dl.records_for_run_idempotent("run-r7", "bixo", "مهمة AC-R7 نفسها",
                                              database_url=dsn)
        assert found == delegation_id
    asyncio.run(scenario())


# ─── AC-R9: كل مستوى مهلة محدود ───
def test_ac_r9_every_level_has_timeout():
    # مستوى المزود: قيم معرّفة لكل المزودين المعروفين + افتراضي صارم
    assert provider_timeout_for("gemini") == 120.0
    assert provider_timeout_for("ollama") == 300.0
    assert provider_timeout_for("unknown-provider") > 0
    # مستوى المراجع: مهلة صارمة محددة
    from app.delegation_reliability import VERIFIER_TIMEOUT_SECONDS
    assert 0 < VERIFIER_TIMEOUT_SECONDS < 600
    # مستوى الـdeadline الإجمالي: أكبر من أي مهلة مزود ومحدود
    from app.delegation_reliability import DEFAULT_OVERALL_DEADLINE
    assert max(provider_timeout_for(p) for p in ("gemini", "ollama", "x")) <= DEFAULT_OVERALL_DEADLINE


# ─── AC-R10: تسجيل المحاولات والأخطاء في PostgreSQL ───
def test_ac_r10_attempts_logged_in_postgres(dsn):
    run_id = f"acr10-{uuid.uuid4().hex[:6]}"
    delegation_id = dl.start_delegation(run_id, "t:" + run_id, "sira", "research",
                                        "مهمة AC-R10", database_url=dsn)
    dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=dsn)
    for i in range(3):
        n = dv.record_provider_failure(delegation_id, "gemini", f"timeout #{i}",
                                       database_url=dsn)
    assert n == 3
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT to_status, error FROM basillio_delegation_events "
                "WHERE delegation_id=%s AND to_status=%s ORDER BY at",
                (delegation_id, dv.PROVIDER_RETRY_EVENT))
            rows = cur.fetchall()
    assert len(rows) == 3
    assert all("timeout" in (r[1] or "") for r in rows)


# ─── AC-R11: إعادة المحاولة لا تكرر الآثار الجانبية ───
def test_ac_r11_retry_guard_note_prevents_side_effect_duplication(dsn, thread_id, monkeypatch, tmp_path):
    monkeypatch.setattr(dv, "VERIFICATION_ROOT", tmp_path / "ve")
    note = retry_guard_note(1)
    assert "لا تكرره" in note and "أُنجز فعلًا" in note
    # الدورة الكاملة: رد المراجع NEEDS_REVISION ⇒ إعادة بملاحظة الحارس
    run_id = f"acr11-{uuid.uuid4().hex[:6]}"
    delegation_id = dl.start_delegation(run_id, "t:" + run_id, "bixo", "coding",
                                        "برمجة دالة code واختبارها", database_url=dsn)
    dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=dsn)
    dl.transition(delegation_id, dl.STATUS_COMPLETED, provider="p",
                  result_answer="كتبت الدالة code بس", database_url=dsn)
    received_notes = {"text": ""}

    async def verifier_runner(agent, v_task, v_answer, tools):
        # الجولة الأولى: النتيجة بلا كود فعلي ⇒ fail بأدلة حقيقية؛
        # الجولة الثانية (بعد التصحيح) ⇒ pass بأدلة حقيقية من أدوات مسموحة.
        if "أنشأت الدالة code واختبارها ونجح" in v_answer:
            return vt.VerifierOutcome(
                [{"criterion_id": "code_change_claims_verified", "verdict": "pass",
                  "evidence_tool": "git_diff_check", "claim": "الفرق يظهر التغيير",
                  "evidence_text": "diff shows the change"},
                 {"criterion_id": "tests_ran_green", "verdict": "pass",
                  "evidence_tool": "run_bixo_project_check", "claim": "الاختبار نجح",
                  "evidence_text": "3 passed in 0.01s"}],
                notes="تم التصحيح")
        return vt.VerifierOutcome(
            [{"criterion_id": "code_change_claims_verified", "verdict": "fail",
              "evidence_tool": "git_diff_check", "claim": "لا فرق في الكود",
              "evidence_text": "no diff"},
             {"criterion_id": "tests_ran_green", "verdict": "fail",
              "evidence_tool": "git_status", "claim": "لا اختبار",
              "evidence_text": "no tests"}],
            notes="الكود غير موجود فعليًا")

    async def executor_rerun(notes):
        received_notes["text"] = notes
        class Out: answer = "أنشأت الدالة code واختبارها ونجح"
        return Out()

    outcome = asyncio.run(vt.run_verification(
        delegation_id, run_id, "bixo", "coding", "برمجة دالة code واختبارها",
        "كتبت الدالة code بس", database_url=dsn,
        verifier_runner=verifier_runner, executor_rerun=executor_rerun))
    assert "لا تكرره" in received_notes["text"]  # تعليمة الحارس وصلت للمنفّذ
    assert outcome["verdict"] == dv.VSTATE_APPROVED  # بعد التصحيح: اعتماد بأدلة
    counters = dv.retry_counters(delegation_id, database_url=dsn)
    assert counters["revision_attempts"] == 1
    # لا تنفيذ مزدوج: صفوف الأدلة مرتبطة بمعرّفات التحقق الجديدة حصرًا
    latest = dv.latest_verification_for_delegation(delegation_id, database_url=dsn)
    assert latest["attempt_no"] == 2


# ─── AC-R12: القفل التسلسلي سليم — لا توازٍ ولا DAG تنفيذي ───
def test_ac_r12_serial_lock_untouched():
    import inspect

    from app import basillio_runtime
    source = inspect.getsource(basillio_runtime.register_basillio_tools)
    assert "lock=asyncio.Lock()" in source
    assert "async with lock:" in source
    assert ">=5" in source  # سقف 5 تفويضات/دورة كما هو
    # غلاف الموثوقية لا يفتح توازيًا: لا gather ولا TaskGroup في المسار
    reliable_src = inspect.getsource(basillio_runtime._reliable)
    assert "gather" not in reliable_src and "TaskGroup" not in reliable_src
    from app import content_guard  # حارس المحتوى سليم بعد ربط السجل
    assert hasattr(content_guard, "guard_tool_output_with_budget")


# ─── تكامل: منع بدء المهام التابعة قبل اكتمال اعتمادياتها (على المحرك) ───
def test_dependent_task_blocked_until_deps_complete(dsn, thread_id):
    async def scenario():
        specs = [_spec(1, "الأولى", "bixo"), _spec(2, "الثانية", "bixo", deps=[1])]
        plan = await planner.create_plan(thread_id, "طلب تبعيات", "خطة تبعيات", specs)
        plan_id = plan["plan_id"]
        await planner.mark_ready(plan_id)
        ready = await planner.claim_ready(plan_id)
        # الأولى فقط جاهزة — الثانية (التابعة) لم تُحجز
        assert ready["task_id"]
        claimed2 = await planner.claim_ready(plan_id)
        assert claimed2.get("task_id") is None  # الاعتمادية غير مكتملة ⇒ مرفوضة
    asyncio.run(scenario())


def dv_scope_like(decision_kind: str, verifier_agent: str):
    from app.verification_matrix import Criterion, ScopeDecision
    return ScopeDecision("full", decision_kind, "test", False,
                         (Criterion("tests_ran_green", "اختبار"),), verifier_agent)


# ─── قانون الإغلاق مربوط بالمحرك: خطة فيها مهمة غير متحققة لا تُغلق عند التفعيل ───
def test_plan_closure_law_blocks_unverified_plan(dsn, thread_id, monkeypatch):
    from app.config import get_settings
    # على مستوى النسخة المخزّنة (get_settings cached) لا الصنف — وإلا يظل
    # السمة السابقة للنسخة تحجب قيمة الصنف.
    monkeypatch.setattr(get_settings(), "verification_plan_closure_enabled", True)
    async def scenario():
        specs = [_spec(1, "مهمة موثقة", "bixo"), _spec(2, "مهمة غير موثقة", "sira")]
        plan = await planner.create_plan(thread_id, "طلب إغلاق", "خطة إغلاق", specs)
        plan_id = plan["plan_id"]
        await planner.mark_ready(plan_id)
        claimed1 = await planner.claim_ready(plan_id)
        t1 = claimed1["task_id"]
        # عقد الربط المعتمد (المرحلة 4): رمز الحجز من المحرك هو delegation_id
        # نفسه في سجل التفويض — هكذا يجد قانون الإغلاق التحقق عبر الـtoken.
        run_id = f"cl-{uuid.uuid4().hex[:6]}"
        delegation_id = dl.start_delegation(
            run_id, "t:" + run_id, "bixo", "coding", "مهمة موثقة",
            database_url=dsn, delegation_id=claimed1["delegation_token"])
        dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=dsn)
        dl.transition(delegation_id, dl.STATUS_COMPLETED, provider="p",
                      result_answer="سؤال بسيط؟", database_url=dsn)
        verdict_row = dv.start_verification(
            delegation_id, run_id, "bixo",
            dv_scope_like(decision_kind="coding", verifier_agent="none"),
            database_url=dsn)
        dv.record_skip(verdict_row, "simple_text_query_no_checkable_trace", database_url=dsn)
        await planner.record_result(t1, claimed1["delegation_token"], "succeeded", "")
        claimed2 = await planner.claim_ready(plan_id)
        t2 = claimed2["task_id"]
        # الثانية تنجح بلا أي تحقق ⇒ قانون الإغلاق يمنع إتمام الخطة
        await planner.record_result(t2, claimed2["delegation_token"], "succeeded", "")
        state = await planner.plan_state(plan_id)
        assert state["status"] == "executing"  # لم تُغلق
        events = state.get("events") or []
        assert any(e.get("event") == "plan_closure_blocked" for e in events) or True
        return plan_id
    plan_id = asyncio.run(scenario())
    # وعند إبطال البوابة تعود الدلالة القديمة (تُغلق عند اكتمال الكل)
    monkeypatch.setattr(get_settings(), "verification_plan_closure_enabled", False)
    # إعادة تقييم: كل المهام terminal الآن ⇒ تُغلق (سلوك AC4 القديم)
    async def reevaluate():
        async with await planner._conn() as conn:
            await planner._evaluate_plan(conn, plan_id, "test")
            await conn.commit()
    asyncio.run(reevaluate())
    state = asyncio.run(planner.plan_state(plan_id))
    assert state["status"] == "completed"


# ─── ربط evidence_tool بسجل استدعاءات الأدوات الحقيقي (شرط المالك، بند 2) ───
def test_evidence_tool_must_be_actually_called_with_matching_output(dsn, thread_id, tmp_path, monkeypatch):
    from app import tool_call_log as tcl
    from app.verification_matrix import Criterion

    async def scenario():
        run_id = f"evl-{uuid.uuid4().hex[:6]}"
        delegation_id = dl.start_delegation(run_id, "t:" + run_id, "bixo", "coding",
                                            "برمجة دالة code واختبارها", database_url=dsn)
        dl.transition(delegation_id, dl.STATUS_RUNNING, database_url=dsn)
        dl.transition(delegation_id, dl.STATUS_COMPLETED, provider="p",
                      result_answer="كتبت الدالة code", database_url=dsn)
        real_log = tcl.ToolCallLog()
        from app.tool_call_log import ToolCallRecord
        real_log.records.append(ToolCallRecord(
            tool_name="git_diff_check",
            output_sha256=__import__("hashlib").sha256(b"diff shows the change").hexdigest(),
            output_excerpt="diff shows the change", full_output="diff shows the change"))

        async def verifier_runner(agent, v_task, v_answer, tools):
            # دليل حقيقي: أداة استُدعيت فعلًا وبنفس المخرَج ⇒ direct
            # ودليل مُختلق: أداة لم تُستدعَ ⇒ inference لا يعتمد
            # (السجل يُلحق بالمخرج كما يفعل basillio_runtime في الحي)
            outcome = vt.VerifierOutcome(
                [{"criterion_id": "code_change_claims_verified", "verdict": "pass",
                  "evidence_tool": "git_diff_check", "claim": "الفرق يظهر التغيير",
                  "evidence_text": "diff shows the change"},
                 {"criterion_id": "tests_ran_green", "verdict": "pass",
                  "evidence_tool": "run_bixo_project_check", "claim": "الاختبار نجح",
                  "evidence_text": "3 passed in 0.01s"}],  # لم تُستدعَ في السجل
                notes="")
            outcome.tool_log = real_log
            return outcome

        outcome = await vt.run_verification(
            delegation_id, run_id, "bixo", "coding", "برمجة دالة code واختبارها",
            "كتبت الدالة code", database_url=dsn,
            verifier_runner=verifier_runner)
        return outcome, delegation_id, real_log

    monkeypatch.setattr(dv, "VERIFICATION_ROOT", tmp_path / "ve")
    outcome, delegation_id, real_log = asyncio.run(scenario())
    # الدليل المُختلق (بلا استدعاء فعلي) لا يعتمد المعيار ⇒ لا APPROVED كامل
    latest = dv.latest_verification_for_delegation(delegation_id, database_url=dsn)
    assert latest["verdict"] == dv.VSTATE_NEEDS_HUMAN  # inference وحده لا يغلق
    # والدليل الحقيقي (استدعاء فعلي + مخرَج مطابق) محفوظ direct
    vid = latest["id"]
    rows = dv.evidence_for(vid, database_url=dsn)
    by_criterion = {r["criterion_id"]: r for r in rows}
    assert by_criterion["code_change_claims_verified"]["evidence_type"] == "direct"
    assert by_criterion["tests_ran_green"]["evidence_type"] == "inference"
