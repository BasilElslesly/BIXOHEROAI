"""اختبارات القبول AC1–AC32 لمحرك TaskPlan/DAG لBASILLIO.

كلها تعمل على قاعدة PostgreSQL حقيقية في مخطط مخصص (basillio_test) بلا أي
مساس بالمخطط الإنتاجي. AC19 يثبت أن القفل التسلسلي لم يُلمس.
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

TEST_DSN = os.getenv(
    "BIXO_TEST_DATABASE_URL",
    "postgresql:///bixo_planner_test?user=basil",
)

pytestmark = pytest.mark.skipif(
    not os.path.exists("/var/run/postgresql") and "BIXO_TEST_DATABASE_URL" not in os.environ,
    reason="لا قاعدة PostgreSQL للاختبار",
)





async def _setup_schema():
    """قاعدة تجريبية معزولة؛ إنشاء/حذف القاعدة باتصال sync عادي (autocommit)."""
    import psycopg

    admin = "host=/var/run/postgresql user=basil dbname=postgres"
    try:
        with psycopg.connect(admin, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("DROP DATABASE IF EXISTS bixo_planner_test")
                cur.execute("CREATE DATABASE bixo_planner_test OWNER basil")
    except Exception as exc:  # noqa: BLE001
        print("test db bootstrap failed:", type(exc).__name__, str(exc)[:200])
    dsn = TEST_DSN
    from app import basillio_planner_schema as schema
    from app import basillio_planner as planner

    await schema.ensure_basillio_plan_schema(dsn)
    planner.set_dsn(dsn)
    return dsn


def _plan_spec(title: str, seqs: list[tuple[int, str, str, list[int]]]) -> list:
    from app.basillio_planner import TaskSpec

    return [TaskSpec(seq=s, title=t, agent_id=a, domain="coding", depends_on_seq=d)
            for s, t, a, d in seqs]


_SETUP_DONE = False


@pytest.fixture()
async def dsn():
    """قاعدة تجريبية معزولة تُهيأ مرة واحدة لكل جلسة اختبار."""
    global _SETUP_DONE
    if not _SETUP_DONE:
        await _setup_schema()
        _SETUP_DONE = True
    return TEST_DSN


@pytest.fixture()
async def thread_id(dsn):
    return f"basillio:basil:supervisor:test-{uuid.uuid4()}"


# ───────────────────────── AC1/AC2/AC27–AC29: المخطط والنسخ ─────────────────────────

@pytest.mark.asyncio
async def test_ac1_schema_idempotent(dsn):
    dsn = TEST_DSN
    from app.basillio_planner_schema import ensure_basillio_plan_schema

    first = await ensure_basillio_plan_schema(dsn)
    second = await ensure_basillio_plan_schema(dsn)
    assert all(v == "already_applied" for v in second.values())
    assert set(first) == set(second)


@pytest.mark.asyncio
async def test_ac27_version_recorded(dsn):
    import psycopg

    async with await psycopg.AsyncConnection.connect(TEST_DSN) as conn:
        cur = conn.cursor()
        await cur.execute("SELECT version FROM basillio_schema_migrations")
        assert any("V1__basillio_taskplan" == r[0] for r in await cur.fetchall())


@pytest.mark.asyncio
async def test_ac28_schema_older_fails(dsn):
    import psycopg

    from app.basillio_planner_schema import verify_schema_compatibility

    async with await psycopg.AsyncConnection.connect(TEST_DSN) as conn:
        await conn.execute("DELETE FROM basillio_schema_migrations")
        await conn.commit()
    with pytest.raises(RuntimeError, match="schema غير مهيأ|شغّل ensure"):
        await verify_schema_compatibility(TEST_DSN)
    # إعادة التطبيق للبقية
    from app.basillio_planner_schema import ensure_basillio_plan_schema

    await ensure_basillio_plan_schema(TEST_DSN)


@pytest.mark.asyncio
async def test_ac2_field_constraints(dsn):
    import psycopg

    async with await psycopg.AsyncConnection.connect(TEST_DSN) as conn:
        cur = conn.cursor()
        await conn.execute("BEGIN")
        with pytest.raises(psycopg.errors.CheckViolation):
            await cur.execute(
                """INSERT INTO basillio_tasks(plan_id, seq, title, agent_id, domain, idempotency_key)
                   VALUES (gen_random_uuid(), 1, 'x', 'nonexistent_agent', 'x', 'k1')"""
            )
        await conn.execute("ROLLBACK")


# ───────────────────────── AC3–AC5: دورة الحياة والحجز ─────────────────────────

@pytest.mark.asyncio
async def test_ac3_illegal_transition_rejected(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة انتقال", _plan_spec("خطة", [(1, "م1", "bixo", [])]))
    state = await pl.plan_state(str(plan["plan_id"]))
    task_id = state["tasks"][0]["task_id"]
    # نتيجة على مهمة pending (لم تُحجز) تُرفض كstale_result_rejected
    result = await pl.record_result(task_id, "wrong", "succeeded", "لا شيء")
    assert result["status"] == "stale_result_rejected"
    # وtask_id مجهول يرفع خطأ صريحًا
    with pytest.raises(pl.PlannerError, match="غير موجود"):
        await pl.record_result(str(uuid.uuid4()), "wrong", "succeeded", "لا شيء")


@pytest.mark.asyncio
async def test_ac4_full_lifecycle_completes_plan(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC4", _plan_spec("خطة", [(1, "م1", "bixo", [])]))
    pid = str(plan["plan_id"])
    await pl.mark_ready(pid)
    claim = await pl.claim_ready(pid)
    result = await pl.record_result(claim["task_id"], claim["delegation_token"], "succeeded", "تم")
    assert result["status"] == "succeeded"
    state = await pl.plan_state(pid)
    assert state["status"] == "completed"
    assert state["tasks"][0]["status"] == "succeeded"


@pytest.mark.asyncio
async def test_ac5_claim_race_only_one_wins(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC5",
                                _plan_spec("خطة", [(1, "م1", "bixo", []), (2, "م2", "bixo", [])]))
    pid = str(plan["plan_id"])
    await pl.mark_ready(pid)
    results = await asyncio.gather(pl.claim_ready(pid), pl.claim_ready(pid))
    claims = [r for r in results if r.get("status") == "claimed"]
    assert len(claims) == 2  # مهمتا ready مستقلتان
    assert len({c["delegation_token"] for c in claims}) == 2
    # مهمة واحدة فقط: سباق حقيقي
    plan2 = await pl.create_plan(thread_id + "-b", "طلب", "خطة AC5-b", _plan_spec("خطة", [(1, "م", "bixo", [])]))
    await pl.mark_ready(str(plan2["plan_id"]))
    race = await asyncio.gather(pl.claim_ready(str(plan2["plan_id"])), pl.claim_ready(str(plan2["plan_id"])))
    winners = [r for r in race if r.get("status") == "claimed"]
    assert len(winners) == 1


# ───────────────────────── AC6–AC12: DAG ─────────────────────────

@pytest.mark.asyncio
async def test_ac6_linear_dag_order(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC6",
                                _plan_spec("خطة", [(1, "A", "bixo", []),
                                                   (2, "B", "bixo", [1]),
                                                   (3, "C", "bixo", [2])]))
    pid = str(plan["plan_id"])
    ready = await pl.mark_ready(pid)
    assert len(ready) == 1  # A فقط
    claim = await pl.claim_ready(pid)
    await pl.record_result(claim["task_id"], claim["delegation_token"], "succeeded")
    state_mid = await pl.plan_state(pid)
    assert state_mid["tasks"][1]["status"] == "ready"  # B جاهزة تلقائيًا بعد نجاح A
    claim2 = await pl.claim_ready(pid)
    await pl.record_result(claim2["task_id"], claim2["delegation_token"], "succeeded")
    state_mid2 = await pl.plan_state(pid)
    assert state_mid2["tasks"][2]["status"] == "ready"  # C جاهزة تلقائيًا
    claim3 = await pl.claim_ready(pid)
    await pl.record_result(claim3["task_id"], claim3["delegation_token"], "succeeded")
    state = await pl.plan_state(pid)
    assert state["status"] == "completed"


@pytest.mark.asyncio
async def test_ac8_cycle_rejected(thread_id, dsn):
    from app import basillio_planner as pl

    with pytest.raises(pl.PlannerError, match="دورة|اعتمادية"):
        await pl.create_plan(thread_id, "طلب", "خطة دورة",
                             _plan_spec("خطة", [(1, "A", "bixo", [3]),
                                                (2, "B", "bixo", [1]),
                                                (3, "C", "bixo", [2])]))


@pytest.mark.asyncio
async def test_ac9_self_dependency_rejected(thread_id, dsn):
    from app import basillio_planner as pl

    with pytest.raises(pl.PlannerError, match="دورة|اعتمادية"):
        await pl.create_plan(thread_id, "طلب", "خطة ذاتية",
                             _plan_spec("خطة", [(1, "A", "bixo", [1])]))


@pytest.mark.asyncio
async def test_ac10_cross_plan_rejected(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC10", _plan_spec("خطة", [(1, "A", "bixo", [])]))
    other = await pl.create_plan(thread_id + "-b", "طلب", "خطة AC10-b", _plan_spec("خطة", [(1, "B", "bixo", [])]))
    import psycopg

    async with await psycopg.AsyncConnection.connect(TEST_DSN) as conn:
        cur = conn.cursor()
        await cur.execute("SELECT task_id FROM basillio_tasks WHERE plan_id=%s", (str(other["plan_id"]),))
        other_task = str((await cur.fetchone())[0])
        with pytest.raises(Exception):
            await cur.execute(
                "INSERT INTO basillio_task_deps(plan_id, task_id, depends_on) VALUES (%s,%s,%s)",
                (str(plan["plan_id"]), str(plan["plan_id"]), other_task),
            )


@pytest.mark.asyncio
async def test_ac11_upstream_failure_cancels_dependents(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC11",
                                _plan_spec("خطة", [(1, "A", "bixo", []),
                                                   (2, "B", "bixo", [1])]))
    pid = str(plan["plan_id"])
    await pl.mark_ready(pid)
    # أول فشل ⇒ إعادة محاولة (pending)؛ ثاني فشل ⇒ failed نهائي مع إلغاء التابعين
    for expected_status in ("succeeded", "succeeded"):
        state_before = await pl.plan_state(pid)
        task_a = state_before["tasks"][0]
        assert task_a["status"] in ("pending", "ready")
        await pl.mark_ready(pid)
        claim = await pl.claim_ready(pid)
        await pl.record_result(claim["task_id"], claim["delegation_token"], "failed", "سقط")
    state = await pl.plan_state(pid)
    statuses = {t["title"]: t["status"] for t in state["tasks"]}
    assert statuses["A"] == "failed"       # فشل نهائي بعد استنفاد المحاولات
    assert statuses["B"] == "cancelled"    # التابع أُلغي
    assert state["status"] == "failed"


@pytest.mark.asyncio
async def test_ac12_retry_within_max_attempts(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC12",
                                _plan_spec("خطة", [(1, "A", "bixo", [])]))
    pid = str(plan["plan_id"])
    await pl.mark_ready(pid)
    claim = await pl.claim_ready(pid)
    result = await pl.record_result(claim["task_id"], claim["delegation_token"], "failed", "فشل أول")
    state = await pl.plan_state(pid)
    assert state["tasks"][0]["attempt"] == 1
    # attempt < max_attempts (2) ⇒ يُعاد pending ويُنجز ثانيًا
    await pl.mark_ready(pid)
    claim2 = await pl.claim_ready(pid)
    assert claim2.get("status") == "claimed"
    assert claim2["task_id"] == claim["task_id"]
    await pl.record_result(claim2["task_id"], claim2["delegation_token"], "succeeded", "نجح ثاني")
    state = await pl.plan_state(pid)
    assert state["status"] == "completed"


# ───────────────────────── AC13–AC15: Idempotency ─────────────────────────

@pytest.mark.asyncio
async def test_ac13_duplicate_plan_same_id(thread_id, dsn):
    from app import basillio_planner as pl

    first = await pl.create_plan(thread_id, "طلب", "خطة AC13", _plan_spec("خطة", [(1, "A", "bixo", [])]))
    second = await pl.create_plan(thread_id, "طلب", "خطة AC13", _plan_spec("خطة", [(1, "A", "bixo", [])]))
    assert second["status"] == "existing"
    assert second["plan_id"] == first["plan_id"]


@pytest.mark.asyncio
async def test_ac14_stale_result_rejected(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC14", _plan_spec("خطة", [(1, "A", "bixo", [])]))
    pid = str(plan["plan_id"])
    await pl.mark_ready(pid)
    claim = await pl.claim_ready(pid)
    bad = await pl.record_result(claim["task_id"], "token-خاطئ", "succeeded", "لا شيء")
    assert bad["status"] == "stale_result_rejected"


@pytest.mark.asyncio
async def test_ac15_idempotency_key_unique(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC15",
                                _plan_spec("خطة", [(1, "A", "bixo", []), (2, "B", "bixo", [])]))
    keys = {pl.idempotency_key(str(plan["plan_id"]), s, t, a) for s, t, a, _ in
            [(1, "A", "bixo", []), (2, "B", "bixo", [])]}
    assert len(keys) == 2


# ───────────────────────── AC19–AC20: التكامل الحالي ─────────────────────────

def test_ac19_serial_lock_untouched():
    """القفل التسلسلي في basillio_runtime يبقى كما هو."""
    from pathlib import Path

    source = (ROOT / "core/agent-orchestrator/app/basillio_runtime.py").read_text(encoding="utf-8")
    assert "async with lock:" in source
    assert "calls[\"count\"]>=5" in source
    assert "MAX_DELEGATIONS" not in source.split("def register_basillio_tools")[1][:600]


@pytest.mark.asyncio
async def test_ac20_legacy_tasks_still_work(thread_id, dsn):
    """الوضع القديم (تفويض بلا خطة) لا يتأثر."""
    from app import basillio_planner as pl

    # بلا خطة: claim يرجع none_ready بلا خطأ
    pid = str(uuid.uuid4())
    result = await pl.claim_ready(pid)
    assert result["status"] == "none_ready"


# ───────────────────────── AC21–AC24: Lease Recovery ─────────────────────────

@pytest.mark.asyncio
async def test_ac21_lease_recovery(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC21", _plan_spec("خطة", [(1, "A", "bixo", [])]))
    pid = str(plan["plan_id"])
    await pl.mark_ready(pid)
    claim = await pl.claim_ready(pid)
    # مهلة 0 ثانية: فورًا مستحقة
    result = await pl.recover_interrupted(lease_timeout_seconds=0)
    assert result["recovered_count"] >= 1
    state = await pl.plan_state(pid)
    assert state["tasks"][0]["status"] == "pending"


@pytest.mark.asyncio
async def test_ac22_old_token_invalid_after_recovery(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC22", _plan_spec("خطة", [(1, "A", "bixo", [])]))
    pid = str(plan["plan_id"])
    await pl.mark_ready(pid)
    claim = await pl.claim_ready(pid)
    await pl.recover_interrupted(lease_timeout_seconds=0)
    # النتيجة القديمة بالtoken القديم تُرفض
    result = await pl.record_result(claim["task_id"], claim["delegation_token"], "succeeded", "متأخرة")
    assert result["status"] == "stale_result_rejected"


@pytest.mark.asyncio
async def test_ac23_lease_timeout_configurable(thread_id, dsn):
    from app import basillio_planner as pl

    assert pl.DEFAULT_LEASE_TIMEOUT_SECONDS == 900
    # مهلة كبيرة: لا recovery فوري
    plan = await pl.create_plan(thread_id, "طلب", "خطة AC23", _plan_spec("خطة", [(1, "A", "bixo", [])]))
    await pl.mark_ready(str(plan["plan_id"]))
    await pl.claim_ready(str(plan["plan_id"]))
    result = await pl.recover_interrupted(lease_timeout_seconds=999999)
    assert result["recovered_count"] == 0


@pytest.mark.asyncio
async def test_ac24_result_on_non_running_rejected(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC24", _plan_spec("خطة", [(1, "A", "bixo", [])]))
    pid = str(plan["plan_id"])
    await pl.mark_ready(pid)
    claim = await pl.claim_ready(pid)
    await pl.record_result(claim["task_id"], claim["delegation_token"], "succeeded", "أولًا")
    # النتيجة الثانية بعد النجاح تُرفض
    second = await pl.record_result(claim["task_id"], claim["delegation_token"], "failed", "ثانيًا")
    assert second["status"] == "stale_result_rejected"


# ───────────────────────── AC25–AC26: السقوف ─────────────────────────

@pytest.mark.asyncio
async def test_ac25_max_tasks_per_plan(thread_id, dsn):
    from app import basillio_planner as pl

    tasks = _plan_spec("خطة", [(i, f"م{i}", "bixo", []) for i in range(1, 102)])
    with pytest.raises(pl.PlannerError, match="سقف الخطة"):
        await pl.create_plan(thread_id, "طلب", "خطة AC25", tasks)


def test_ac26_caps_independent():
    from app import basillio_planner as pl

    assert pl.MAX_TASKS_PER_PLAN == 100
    assert pl.MAX_DELEGATIONS_PER_CYCLE == 5
    assert pl.MAX_TASKS_PER_PLAN != pl.MAX_DELEGATIONS_PER_CYCLE


# ───────────────────────── AC30–AC32: التزامن والاستمرارية ─────────────────────────

@pytest.mark.asyncio
async def test_ac30_concurrent_results_one_wins(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC30", _plan_spec("خطة", [(1, "A", "bixo", [])]))
    pid = str(plan["plan_id"])
    await pl.mark_ready(pid)
    claim = await pl.claim_ready(pid)
    first = await pl.record_result(claim["task_id"], claim["delegation_token"], "succeeded", "الأول")
    second = await pl.record_result(claim["task_id"], claim["delegation_token"], "succeeded", "الثاني")
    assert first["status"] == "succeeded"
    assert second["status"] == "stale_result_rejected"


@pytest.mark.asyncio
async def test_ac31_claim_blocked_by_open_deps(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC31",
                                _plan_spec("خطة", [(1, "A", "bixo", []), (2, "B", "bixo", [1])]))
    pid = str(plan["plan_id"])
    # claim أول → A يبدأ؛ B لا تزال pending (لا ready)
    await pl.mark_ready(pid)      # A جاهزة، B تبعياتها غير مكتملة
    claim = await pl.claim_ready(pid)
    assert claim.get("status") == "claimed", claim
    assert claim["agent_id"] == "bixo"
    state = await pl.plan_state(pid)
    statuses = {t["title"]: t["status"] for t in state["tasks"]}
    assert statuses["A"] == "running"
    assert statuses["B"] == "pending", statuses  # لا ready قبل اكتمال A
    # claim ثاني: لا شيء جاهز لأن B تبعياتها غير مكتملة
    result = await pl.claim_ready(pid)
    assert result["status"] == "none_ready"


@pytest.mark.asyncio
async def test_ac32_plan_survives_restart(thread_id, dsn):
    """AC32: الخطة وهاويتها تبقى بعد إعادة تشغيل الخدمة — اختبار محاكاة restart."""
    from app import basillio_planner as pl
    from app.basillio_planner_schema import ensure_basillio_plan_schema

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC32",
                                _plan_spec("خطة", [(1, "A", "bixo", []), (2, "B", "bixo", [1])]))
    pid = str(plan["plan_id"])
    await pl.mark_ready(pid)
    claim = await pl.claim_ready(pid)
    before = await pl.plan_state(pid)
    # محاكاة إقلاع جديد: استدعاء ensure + verify (كيف يحدث عند كل إقلاع)
    await ensure_basillio_plan_schema(TEST_DSN)
    from app.basillio_planner_schema import verify_schema_compatibility

    await verify_schema_compatibility(TEST_DSN)
    after = await pl.plan_state(pid)
    assert before["plan_id"] == after["plan_id"] == pid
    assert before["status"] == after["status"]
    assert [t["status"] for t in before["tasks"]] == [t["status"] for t in after["tasks"]]


# ───────────────────────── AC33–AC37: ضبط الخطة من المالك ─────────────────────────

@pytest.mark.asyncio
async def test_ac33_pause_resume_plan(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC33", _plan_spec("خطة", [(1, "A", "bixo", [])]))
    pid = str(plan["plan_id"])
    await pl.mark_ready(pid)
    await pl.claim_ready(pid)
    assert await pl.pause_plan(pid) == "paused"
    # paused ترفض claim إضافي (الحالة صارمة)
    result = await pl.claim_ready(pid)
    assert result["status"] == "none_ready" or result.get("plan_paused")
    assert await pl.resume_plan(pid) == "executing"


@pytest.mark.asyncio
async def test_ac34_cancel_plan_cancels_open_tasks(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC34",
                                _plan_spec("خطة", [(1, "A", "bixo", []), (2, "B", "bixo", [1])]))
    pid = str(plan["plan_id"])
    await pl.mark_ready(pid)
    assert await pl.cancel_plan(pid) == "cancelled"
    state = await pl.plan_state(pid)
    statuses = {t["status"] for t in state["tasks"]}
    assert statuses == {"cancelled"}
    assert state["status"] == "cancelled"
    # خطة منتهية لا تُلغى (انتقال صارم)
    with pytest.raises(pl.PlannerError):
        await pl.cancel_plan(pid)


@pytest.mark.asyncio
async def test_ac35_list_plans_filters_status(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", f"خطة AC35-{uuid.uuid4().hex[:6]}",
                                _plan_spec("خطة", [(1, "A", "bixo", [])]))
    listed = await pl.list_plans()
    assert any(p["plan_id"] == str(plan["plan_id"]) for p in listed)
    cancelled = await pl.list_plans(status="cancelled")
    assert all(p["status"] == "cancelled" for p in cancelled)
    with pytest.raises(pl.PlannerError):
        await pl.list_plans(status="nope")


@pytest.mark.asyncio
async def test_ac36_heartbeat_only_on_running(thread_id, dsn):
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC36", _plan_spec("خطة", [(1, "A", "bixo", [])]))
    pid = str(plan["plan_id"])
    state = await pl.plan_state(pid)
    task_id = state["tasks"][0]["task_id"]
    with pytest.raises(pl.PlannerError, match="غير running"):
        await pl.heartbeat(task_id)
    await pl.mark_ready(pid)
    claim = await pl.claim_ready(pid)
    assert await pl.heartbeat(claim["task_id"]) == "ok"
    # مع TaskSpec خاطئ: task_id مجهول
    with pytest.raises(pl.PlannerError, match="غير موجود"):
        await pl.heartbeat(str(uuid.uuid4()))


@pytest.mark.asyncio
async def test_ac37_waiting_approval_then_resume(thread_id, dsn):
    """AC7 مكمّل: waiting_approval → claim مرة أخرى بعد ما تُعاد ready."""
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC37", _plan_spec("خطة", [(1, "A", "bixo", [])]))
    pid = str(plan["plan_id"])
    await pl.mark_ready(pid)
    claim = await pl.claim_ready(pid)
    result = await pl.record_result(claim["task_id"], claim["delegation_token"], "waiting_approval")
    assert result["status"] == "waiting_approval"
    state = await pl.plan_state(pid)
    assert state["tasks"][0]["status"] == "waiting_approval"
    # موافقة المالك تعيدها ready ثم تُحجز وتنجح
    assert await pl.resume_task(claim["task_id"]) == "ready"
    claim2 = await pl.claim_ready(pid)
    assert claim2["task_id"] == claim["task_id"]
    final = await pl.record_result(claim2["task_id"], claim2["delegation_token"], "succeeded")
    assert final["status"] == "succeeded"


# ─────────────────── AC7 / AC16 / AC29 / AC38: الفراغات المحددة من مراجعة المالك ───────────────────

@pytest.mark.asyncio
async def test_ac7_independent_node_ready_immediately(thread_id, dsn):
    """AC7: عقدة مستقلة تصل ready فورًا حتى لو غيرها منتظر اعتماديات."""
    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC7",
                                _plan_spec("خطة", [(1, "مستقلة", "bixo", []),
                                                   (2, "سابقة", "bixo", []),
                                                   (3, "منتظرة", "bixo", [2])]))
    pid = str(plan["plan_id"])
    ready = await pl.mark_ready(pid)
    state = await pl.plan_state(pid)
    statuses = {t["title"]: t["status"] for t in state["tasks"]}
    assert statuses["مستقلة"] == "ready"
    assert statuses["سابقة"] == "ready"
    assert statuses["منتظرة"] == "pending"  # تبعياتها غير مكتملة
    assert len(ready) == 2


@pytest.mark.asyncio
async def test_ac16_flowplan_failure_does_not_fail_the_plan(thread_id, dsn):
    """AC16: فشل المرآة لا يفشل الخطة؛ flowplan_plan_id يبقى NULL في PostgreSQL."""
    from app import basillio_planner as pl
    from app import basillio_plan_mirror as mirror

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC16", _plan_spec("خطة", [(1, "A", "bixo", [])]))
    pid = str(plan["plan_id"])
    await pl.mark_ready(pid)
    claim = await pl.claim_ready(pid)
    await pl.record_result(claim["task_id"], claim["delegation_token"], "succeeded")

    async def _boom(*args, **kwargs):
        raise RuntimeError("فشل FlowPlan محاكى")

    import app.flowplan_bridge as bridge
    original = bridge.create_flowplan_plan
    bridge.create_flowplan_plan = _boom
    try:
        result = await mirror.mirror_plan_to_flowplan(pid)
    finally:
        bridge.create_flowplan_plan = original
    assert result["status"] == "flowplan_rejected"
    # الخطة لم تتأثر إطلاقًا
    state = await pl.plan_state(pid)
    assert state["status"] == "completed"
    assert state["flowplan_plan_id"] is None


@pytest.mark.asyncio
async def test_ac29_newer_schema_than_code_fails(dsn):
    """AC29: DB بها نسخة أحدث من الكود ⇒ فشل صريح «schema أحدث من الكود»."""
    import psycopg

    from app.basillio_planner_schema import ensure_basillio_plan_schema, verify_schema_compatibility

    async with await psycopg.AsyncConnection.connect(TEST_DSN) as conn:
        cur = conn.cursor()
        await cur.execute(
            "INSERT INTO basillio_schema_migrations(version, description) "
            "VALUES ('V99__future', 'نسخة مستقبلية محاكاة')"
        )
        await conn.commit()
    try:
        with pytest.raises(RuntimeError, match="أحدث من الكود"):
            await verify_schema_compatibility(TEST_DSN)
    finally:
        async with await psycopg.AsyncConnection.connect(TEST_DSN) as conn:
            await conn.execute("DELETE FROM basillio_schema_migrations WHERE version='V99__future'")
            await conn.commit()
        await ensure_basillio_plan_schema(TEST_DSN)


@pytest.mark.asyncio
async def test_ac38_retry_does_not_duplicate_execution_effects(thread_id, dsn):
    """AC38 (طلب المالك): إعادة المحاولة لا تنتج تنفيذًا مكررًا —
    كل محاولة لها execution_claimed واحد، ونتيجة واحدة نهائية، والعداد يتزايد بلا إعادة تصفير."""
    import psycopg

    from app import basillio_planner as pl

    plan = await pl.create_plan(thread_id, "طلب", "خطة AC38",
                                _plan_spec("خطة", [(1, "A", "bixo", [])]))
    pid = str(plan["plan_id"])
    task_id: str | None = None
    for round_no in range(2):
        await pl.mark_ready(pid)
        claim = await pl.claim_ready(pid)
        assert claim["status"] == "claimed", claim
        task_id = claim["task_id"]
        status = "failed" if round_no == 0 else "succeeded"
        result = await pl.record_result(task_id, claim["delegation_token"], status, f"محاولة {round_no + 1}")
        assert result["status"] in (status, "failed" if round_no == 0 else None)
    state = await pl.plan_state(pid)
    assert state["tasks"][0]["attempt"] == 2      # عداد المحاولات تصاعد الحقيقي
    async with await psycopg.AsyncConnection.connect(TEST_DSN) as conn:
        cur = conn.cursor()
        await cur.execute(
            """SELECT event, count(*) FROM basillio_task_events
               WHERE task_id=%s GROUP BY event""", (task_id,),
        )
        counts = {r[0]: r[1] for r in await cur.fetchall()}
    assert counts.get("execution_claimed") == 2   # محاولة واحدة = حجز واحد
    assert counts.get("task_failed") == 1          # فشل واحد
    assert counts.get("task_retried") == 1         # إعادة واحدة
    assert counts.get("task_succeeded") == 1       # نجاح واحد نهائي — بلا تكرار
    assert counts.get("stale_result_rejected", 0) in (0, 1)
