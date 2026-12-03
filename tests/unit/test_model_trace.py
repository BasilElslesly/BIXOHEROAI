"""اختبارات ميزة تتبع تنفيذ النماذج (قرار المالك 2026-12-01).

كل اختبار على قاعدة PostgreSQL معزولة تُنشأ وتُمسح داخل الاختبار —
بلا أي مساس بقاعدة الإنتاج. السيناريوهات المطلوبة من المالك:
1) نموذج واحد  2) تفويض متعدد الوكلاء  3) fallback/تحويل مزود
4) فشل قبل تحديد المزود (unknown) + ربط معرف موحد + توسيع آمن.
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
from app import run_ledger as rl  # noqa: E402
from app.basillio_runtime import bind_run_id, current_run_id, reset_run_id  # noqa: E402

ADMIN_URL = "postgresql:///bixoheroai_orchestrator?user=basil"


class _Usage:
    def __init__(self, inp=100, out=50, total=150, calls=0):
        self.input_tokens = inp
        self.output_tokens = out
        self.total_tokens = total
        self.tool_calls = calls


@pytest.fixture(scope="module")
def db_url():
    dbname = f"model_trace_test_{uuid.uuid4().hex[:8]}"
    admin = psycopg.connect(ADMIN_URL, autocommit=True)
    with admin.cursor() as cur:
        cur.execute(f'CREATE DATABASE "{dbname}"')
    admin.close()
    url = f"postgresql:///{dbname}?user=basil"
    asyncio.run(rl.ensure_usage_schema(url))
    dl.ensure_schema(url)
    dl.ensure_event_schema(url)
    yield url
    admin = psycopg.connect(ADMIN_URL, autocommit=True)
    with admin.cursor() as cur:
        cur.execute(f'DROP DATABASE "{dbname}" WITH (FORCE)')
    admin.close()


def _rows(db, run_id):
    with psycopg.connect(db) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT agent_id,domain,provider,model,outcome,input_tokens,output_tokens,total_tokens,estimated_cost_usd"
                " FROM bixo_run_usage WHERE run_id=%s ORDER BY id",
                (run_id,),
            )
            return cur.fetchall()


async def test_single_model_records_actual_provider_and_model(db_url):
    rid = str(uuid.uuid4())
    token = bind_run_id(rid)
    try:
        assert current_run_id() == rid
        await rl.record_usage(db_url, "sira", "sira", "gemini", _Usage(), model="gemini-3.5-flash-lite")
    finally:
        reset_run_id(token)
    rows = _rows(db_url, rid)
    assert len(rows) == 1
    agent, domain, provider, model, outcome, inp, outp, tot, cost = rows[0]
    assert (agent, domain, provider, model, outcome) == ("sira", "sira", "gemini", "gemini-3.5-flash-lite", "ok")
    assert (inp, outp, tot) == (100, 50, 150)
    summary = await rl.model_trace_summary(db_url, rid)
    assert summary["calls"] == {"total_attempts": 1, "successful": 1, "provider_switches": 0}
    assert summary["basillio"] == {"provider": "gemini", "model": "gemini-3.5-flash-lite"}
    assert summary["final_composer"]["agent_id"] == "sira"
    assert summary["tokens"] == {"input": 100, "output": 50, "total": 150}


async def test_multi_agent_delegations_share_the_unified_run_id(db_url):
    rid = str(uuid.uuid4())
    token = bind_run_id(rid)
    try:
        await rl.record_usage(db_url, "basillio", "communications", "gemini", _Usage(), model="gemini-3.5-flash-lite")
        did = dl.start_delegation(run_id=rid, thread_id=f"t:{rid}", agent_id="sira", domain="sira", task="بحث", database_url=db_url)
        dl.transition(did, dl.STATUS_RUNNING, database_url=db_url)
        dl.transition(did, dl.STATUS_COMPLETED, provider="ollama", model="qwen3.5:9b", result_answer="نتيجة", database_url=db_url)
        await rl.record_usage(db_url, "sira", "sira", "ollama", _Usage(), model="qwen3.5:9b")
    finally:
        reset_run_id(token)
    rows = _rows(db_url, rid)
    assert len(rows) == 2
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT provider,model,status FROM basillio_delegations WHERE run_id=%s", (rid,))
            drow = cur.fetchone()
    assert drow == ("ollama", "qwen3.5:9b", dl.STATUS_COMPLETED)
    summary = await rl.model_trace_summary(db_url, rid)
    assert summary["calls"]["successful"] == 2
    assert [d["agent_id"] for d in summary["delegations"]] == ["sira"]
    # آخر نداء ناجح هو صائغ الرد النهائي (قاعدة موثقة في model_trace_summary)
    assert summary["final_composer"]["agent_id"] == "sira"
    assert summary["final_composer"]["model"] == "qwen3.5:9b"


async def test_fallback_records_provider_switch_without_cost(db_url):
    rid = str(uuid.uuid4())
    token = bind_run_id(rid)
    try:
        await rl.record_provider_attempt(db_url, "vira", "vira", "gemini", model="gemini-3.5-flash-lite", error="RateLimitError")
        await rl.record_usage(db_url, "vira", "vira", "ollama", _Usage(inp=200, out=100, total=300), model="qwen3.5:9b")
    finally:
        reset_run_id(token)
    rows = _rows(db_url, rid)
    assert [r[4] for r in rows] == ["provider_failed", "ok"]
    failed, ok = rows[0], rows[1]
    assert failed[2] == "gemini" and failed[3] == "gemini-3.5-flash-lite"
    assert failed[5] == 0 and failed[6] == 0 and failed[8] is None
    summary = await rl.model_trace_summary(db_url, rid)
    assert summary["calls"] == {"total_attempts": 2, "successful": 1, "provider_switches": 1}
    assert summary["switches"] == [{"agent_id": "vira", "provider": "gemini", "model": "gemini-3.5-flash-lite"}]
    assert summary["tokens"]["total"] == 300  # صفوف الفشل لا تُحتسب


async def test_failure_before_any_provider_selects_unknown_without_fabrication(db_url):
    rid = str(uuid.uuid4())
    token = bind_run_id(rid)
    try:
        await rl.record_provider_attempt(db_url, "bixo", "coding", "gemini", model="", error="ConnectError")
    finally:
        reset_run_id(token)
    summary = await rl.model_trace_summary(db_url, rid)
    # لا اختلاق: كل الأسماء الغائبة تظهر unknown وسببها في الملخص
    assert summary["basillio"]["provider"] == "unknown"
    assert summary["basillio"]["model"] == "unknown"
    assert summary["final_composer"]["reason"] == "no_usage_rows"
    assert summary["calls"]["successful"] == 0
    assert summary["switches"][0]["model"] == "unknown"
    assert summary["estimated_cost_usd"]["value"] == 0.0
    assert summary["estimated_cost_usd"]["fully_known"] is False


async def test_usage_outside_a_run_keeps_legacy_random_run_id(db_url):
    await rl.record_usage(db_url, "sira", "sira", "ollama", _Usage(), model="qwen3.5:9b")
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT run_id, model FROM bixo_run_usage WHERE agent_id='sira' ORDER BY id DESC LIMIT 1")
            run_id, model = cur.fetchone()
    assert model == "qwen3.5:9b"
    # run_id موجود (سلوك قديم محفوظ) لكنه ليس مرتبطًا بسياق — قيمة uuid صالحة
    uuid.UUID(str(run_id))


async def test_schema_extension_is_additive_and_preserves_rows(db_url):
    rid = str(uuid.uuid4())
    token = bind_run_id(rid)
    try:
        await rl.record_usage(db_url, "sira", "sira", "ollama", _Usage(), model="qwen3.5:9b")
    finally:
        reset_run_id(token)
    # إعادة التطبيق الفعلية: أعمدة موجودة، بيانات باقية (داخل حلقة الاختبار async)
    await rl.ensure_usage_schema(db_url)
    rows = _rows(db_url, rid)
    assert len(rows) == 1 and rows[0][3] == "qwen3.5:9b"
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name='bixo_run_usage'"
            )
            cols = {r[0] for r in cur.fetchall()}
            cur.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name='basillio_delegations'"
            )
            dcols = {r[0] for r in cur.fetchall()}
    assert {"model", "outcome"} <= cols
    assert "model" in dcols


async def test_primary_provider_hint_for_delegation_timeout():
    from app.basillio_runtime import _primary_provider

    class _Factory:
        provider_chains = {"coding": [("ollama", "agentA"), ("gemini", "agentB")], "sira": []}

        def _niro_chain_cached(self):
            return [("openrouter", "agentN")]

    f = _Factory()
    assert _primary_provider(f, "bixo", "coding") == "ollama"
    assert _primary_provider(f, "niro", "niro") == "openrouter"
    # سلسلة فارغة/خطأ ⇒ تلميح فارغ (unknown) بلا اختلاق
    assert _primary_provider(f, "sira", "sira") == ""
    assert _primary_provider(None, "x", "y") == ""
