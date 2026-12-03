"""Per-run token/cost ledger; stores usage metadata only, never prompts or secrets.

تتبع تنفيذ النماذج (قرار المالك 2026-12-01):
- run_id الموحد يربط bixo_run_usage مع basillio_delegations لنفس الطلب.
- model = اسم النموذج الفعلي المستخدم (من سلسلة المزودين) — وإن غاب يُترك فارغًا
  ولا يُختلق (العرض يترجمه إلى unknown مع السبب).
- outcome: ok / provider_failed — صفوف الفشل توثق التحويل بين المزودين ولا
  تُحتسب في الاستهلاك ولا في عدادات لوحة الاستخدام.
"""
from __future__ import annotations
import logging
from uuid import uuid4
import psycopg
log=logging.getLogger("bixo.run_ledger")

def classify_cost(provider: str) -> tuple[float|None,str]:
    p=(provider or "").casefold()
    if p.startswith(("ollama:","local:")) or p=="ollama": return 0.0,"local_no_model_api_charge_excludes_electricity"
    if ":free" in p or p.endswith("/free") or p=="openrouter:openrouter/free": return 0.0,"provider_free_model"
    if p.startswith(("groq:","cloudflare:")): return 0.0,"configured_free_tier_estimate"
    return None,"unknown_rate_not_assumed_free"

async def ensure_usage_schema(database_url: str) -> None:
    if not database_url:return
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        await conn.execute("""CREATE TABLE IF NOT EXISTS bixo_run_usage (id bigserial PRIMARY KEY,run_id uuid NOT NULL,agent_id text NOT NULL,domain text NOT NULL,provider text NOT NULL,input_tokens bigint NOT NULL DEFAULT 0,output_tokens bigint NOT NULL DEFAULT 0,total_tokens bigint NOT NULL DEFAULT 0,tool_calls bigint NOT NULL DEFAULT 0,estimated_cost_usd numeric(14,8),cost_basis text NOT NULL,created_at timestamptz NOT NULL DEFAULT now())""")
        # توسيع آمن غير مدمّر (قرار المالك 2026-12-01): عمودا التتبع فقط.
        await conn.execute("ALTER TABLE bixo_run_usage ADD COLUMN IF NOT EXISTS model text NOT NULL DEFAULT ''")
        await conn.execute("ALTER TABLE bixo_run_usage ADD COLUMN IF NOT EXISTS outcome text NOT NULL DEFAULT 'ok'")
        await conn.execute("CREATE INDEX IF NOT EXISTS bixo_run_usage_created_idx ON bixo_run_usage(created_at)")
        await conn.execute("CREATE INDEX IF NOT EXISTS bixo_run_usage_run_idx ON bixo_run_usage(run_id)")
        await conn.commit()

def _bound_run_id() -> str:
    """run_id الطلب الحالي من سياق BASILLIO إن وُجد — وإلا uuid جديد (سلوك قديم)."""
    try:
        from app.basillio_runtime import current_run_id
        rid=(current_run_id() or "").strip()
    except Exception:  # noqa: BLE001 — بلا سياق التشغيل يبقى السلوك القديم
        rid=""
    if rid:
        try:
            import uuid as _u
            _u.UUID(rid)
            return rid
        except ValueError:
            return str(uuid4())
    return str(uuid4())

async def record_usage(database_url: str,agent_id: str,domain: str,provider: str,usage,model: str="",outcome: str="ok") -> None:
    if not database_url or usage is None:return
    try:
        inp=int(getattr(usage,"input_tokens",0) or 0); out=int(getattr(usage,"output_tokens",0) or 0)
        total=int(getattr(usage,"total_tokens",0) or inp+out); calls=int(getattr(usage,"tool_calls",0) or 0)
        cost,basis=classify_cost(provider)
        async with await psycopg.AsyncConnection.connect(database_url) as conn:
            await conn.execute("""INSERT INTO bixo_run_usage(run_id,agent_id,domain,provider,input_tokens,output_tokens,total_tokens,tool_calls,estimated_cost_usd,cost_basis,model,outcome)
                                  VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (_bound_run_id(),agent_id,domain,provider,inp,out,total,calls,cost,basis,(model or "").strip(),outcome)); await conn.commit()
    except Exception as exc: log.warning("Usage ledger write failed error=%s",type(exc).__name__)

async def record_provider_attempt(database_url: str,agent_id: str,domain: str,provider: str,model: str="",error: str="") -> None:
    """توثيق محاولة فاشلة (fallback/تحويل مزود) — صفر tokens، بلا تكلفة.

    لا يُختلق اسم موديل: إن غاب يُسجل فارغًا والعرض يقول unknown.
    """
    if not database_url:return
    try:
        cost,basis=classify_cost(provider)
        async with await psycopg.AsyncConnection.connect(database_url) as conn:
            await conn.execute("""INSERT INTO bixo_run_usage(run_id,agent_id,domain,provider,input_tokens,output_tokens,total_tokens,tool_calls,estimated_cost_usd,cost_basis,model,outcome)
                                  VALUES (%s,%s,%s,%s,0,0,0,0,NULL,%s,%s,'provider_failed')""",
                (_bound_run_id(),agent_id,domain,provider,basis,(model or "").strip())); await conn.commit()
    except Exception as exc: log.warning("Provider attempt ledger write failed error=%s",type(exc).__name__)

def model_name_of(agent) -> str:
    """اسم النموذج الفعلي من وكيل pydantic-ai — فارغ إن غاب (لا اختلاق)."""
    try:
        m=getattr(agent,"model",None)
        return str(getattr(m,"model_name","") or "")
    except Exception:  # noqa: BLE001
        return ""

async def latest_run_id(database_url: str) -> str:
    """آخر run_id له صفوف تتبع (من أسطر الاستخدام والتفويض)."""
    if not database_url:return ""
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        cur=await conn.execute("SELECT run_id FROM bixo_run_usage ORDER BY created_at DESC LIMIT 1")
        row=await cur.fetchone()
        if row is None:
            cur2=await conn.execute("SELECT run_id FROM basillio_delegations ORDER BY created_at DESC LIMIT 1")
            row2=await cur2.fetchone()
            return str(row2[0]) if row2 else ""
        return str(row[0])

async def model_trace_summary(database_url: str, run_id: str) -> dict:
    """ملخص تتبع تنفيذ النماذج لطلب واحد (قراءة فقط، بلا اختلاق بيانات).

    يرجع: نماذج BASILLIO والوكلاء المفوضين ومن صاغ الرد النهائي، عدد
    الاستدعاءات والتحويلات، والاستهلاك للصفوف الناجحة فقط.
    """
    if not database_url or not run_id:return {}
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        cur=await conn.execute(
            """SELECT agent_id,domain,provider,model,outcome,input_tokens,output_tokens,total_tokens,estimated_cost_usd,created_at
               FROM bixo_run_usage WHERE run_id=%s ORDER BY created_at ASC,id ASC""",(run_id,))
        usage_rows=await cur.fetchall()
        cur=await conn.execute(
            """SELECT agent_id,domain,status,provider,model,attempt,updated_at
               FROM basillio_delegations WHERE run_id=%s ORDER BY created_at ASC,id ASC""",(run_id,))
        del_rows=await cur.fetchall()

    usage=[{"agent_id":r[0],"domain":r[1],"provider":r[2],"model":r[3],"outcome":r[4],
            "input_tokens":int(r[5] or 0),"output_tokens":int(r[6] or 0),"total_tokens":int(r[7] or 0),
            "estimated_cost_usd":(float(r[8]) if r[8] is not None else None),
            "cost_basis":None,"created_at":str(r[9])} for r in usage_rows]
    delegations=[{"agent_id":r[0],"domain":r[1],"status":r[2],"provider":r[3],"model":r[4],
                  "attempt":int(r[5] or 1),"updated_at":str(r[6])} for r in del_rows]
    ok=[u for u in usage if u["outcome"]=="ok"]
    failed=[u for u in usage if u["outcome"]=="provider_failed"]
    final_composer=ok[-1] if ok else None
    tokens_in=sum(u["input_tokens"] for u in ok); tokens_out=sum(u["output_tokens"] for u in ok)
    cost_rows=[u for u in ok if u["estimated_cost_usd"] is not None]
    cost_known=all(u["estimated_cost_usd"] is not None for u in ok) if ok else False

    def _fmt(v): return v if v else "unknown"
    return {
        "run_id":run_id,
        "basillio":({"provider":_fmt(final_composer["provider"]),"model":_fmt(final_composer["model"])}
                    if final_composer else {"provider":"unknown","model":"unknown","reason":"no_usage_rows"}),
        "delegations":delegations,
        "usage":[{k:u[k] for k in ("agent_id","domain","provider","model","outcome","input_tokens","output_tokens","total_tokens","estimated_cost_usd")} for u in usage],
        "calls":{"total_attempts":len(usage),"successful":len(ok),"provider_switches":len(failed)},
        "final_composer":({"agent_id":final_composer["agent_id"],"provider":_fmt(final_composer["provider"]),"model":_fmt(final_composer["model"])}
                          if final_composer else {"agent_id":"unknown","provider":"unknown","model":"unknown","reason":"no_usage_rows"}),
        "tokens":{"input":tokens_in,"output":tokens_out,"total":tokens_in+tokens_out},
        "estimated_cost_usd":{"value":round(sum(u["estimated_cost_usd"] for u in cost_rows),8) if cost_rows else 0.0,
                              "fully_known":cost_known,
                              "basis":"نجحت الصفوف فقط؛ القيم None تعني معدل غير معروف ولم يُفترض مجانًا"},
        "switches":[{"agent_id":u["agent_id"],"provider":_fmt(u["provider"]),"model":_fmt(u["model"])} for u in failed],
    }
