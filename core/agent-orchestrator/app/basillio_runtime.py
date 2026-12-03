"""BASILLIO supervisor tools: controlled delegation into the eight BIXO specialists."""
from __future__ import annotations
import asyncio,json
import logging
import os
from contextvars import ContextVar, Token
from typing import Literal
_MEMORY_CONTEXT: ContextVar[str] = ContextVar("basillio_memory_context", default="")

# Every real delegation is recorded here so the owner-facing endpoint can verify a
# claim instead of trusting the supervisor's wording. A small model happily writes
# "قمت بتفويض المهمة" without ever calling the tool, which would otherwise look like
# work was done.
_DELEGATIONS: ContextVar[list[dict] | None] = ContextVar("basillio_delegations", default=None)

# The delegation budget belongs to one supervisor run, never to the lifetime of
# the process. The agent object (and its tools) is built once at startup, so a
# plain closure counter silently exhausts after the first N owner requests.
# ``BIXO_CYCLE_MAX_DELEGATIONS`` is the documented owner control; the default is
# deliberately generous because the active chat providers are free.
DEFAULT_MAX_DELEGATIONS_PER_RUN = 50
_DELEGATION_ATTEMPTS: ContextVar[int] = ContextVar("basillio_delegation_attempts", default=0)


def max_delegations_per_run() -> int:
    try:
        value = int(os.getenv("BIXO_CYCLE_MAX_DELEGATIONS", str(DEFAULT_MAX_DELEGATIONS_PER_RUN)))
    except (TypeError, ValueError, OverflowError):
        value = DEFAULT_MAX_DELEGATIONS_PER_RUN
    return max(1, min(value, 1000))


def begin_delegation_scope() -> Token:
    _DELEGATION_ATTEMPTS.set(0)
    return _DELEGATIONS.set([])


def end_delegation_scope(token: Token) -> list[dict]:
    recorded = list(_DELEGATIONS.get() or [])
    _DELEGATIONS.reset(token)
    _DELEGATION_ATTEMPTS.set(0)
    return recorded


def delegation_records() -> list[dict]:
    return list(_DELEGATIONS.get() or [])


#: هوية دورة BASILLIO الحالية: تربط كل تفويض في الـContextVar بصفّه الدائم.
_RUN_ID: ContextVar[str] = ContextVar("basillio_run_id", default="")


def bind_run_id(run_id: str) -> Token[str]:
    return _RUN_ID.set(str(run_id or ""))


def reset_run_id(token: Token[str]) -> None:
    _RUN_ID.reset(token)


def current_run_id() -> str:
    return _RUN_ID.get()
def bind_memory_context(value: str) -> Token[str]: return _MEMORY_CONTEXT.set(value)
def reset_memory_context(token: Token[str]) -> None: _MEMORY_CONTEXT.reset(token)
# توزيع المالك 2026-11-30: FINO ليس وكيلًا مستقلًا ولا يُفوَّض؛ مهامه تمر عبر WAVICA.
AGENT_DOMAIN={"bixo":"coding","niro":"niro","vira":"vira","sira":"sira","diva":"content_design","wavica":"accounting","tiro":"trading"}
DELEGABLE_AGENTS=("bixo","niro","vira","sira","diva","wavica","tiro")
def register_basillio_tools(agent,factory) -> None:
    lock=asyncio.Lock()
    @agent.tool_plain
    async def delegate_to_specialist(agent_id:Literal["bixo","niro","vira","sira","diva","wavica","tiro"],task:str,reason:str)->str:
        """Delegate one bounded owner task to a specialist and return its result."""
        from app.control_plane import get_estop_state
        from app.approval_policy import must_require_approval
        async with lock:
            attempts=_DELEGATION_ATTEMPTS.get()
            limit=max_delegations_per_run()
            if attempts>=limit:
                return json.dumps({"status":"limit_reached","message":f"حد التفويضات في دورة BASILLIO الواحدة هو {limit}."},ensure_ascii=False)
            _DELEGATION_ATTEMPTS.set(attempts+1)
        stop=get_estop_state()
        if stop["enabled"]:return json.dumps({"status":"stopped","reason":stop["reason"]},ensure_ascii=False)
        if not task.strip() or len(task)>8000:return json.dumps({"status":"invalid_task"},ensure_ascii=False)
        domain=AGENT_DOMAIN[agent_id]
        if must_require_approval(task,domain,agent_id):
            return json.dumps({"status":"owner_approval_required","agent":agent_id,"domain":domain,"reason":"المهمة تحتاج موافقة المالك؛ لم يتم تشغيل الوكيل."},ensure_ascii=False)
        memory_context=_MEMORY_CONTEXT.get()
        _p_hint = _primary_provider(factory, agent_id, "coding" if agent_id=="bixo" else domain)
        if agent_id=="niro": output=await _reliable(lambda: factory.run_niro(task,memory_context), agent_id, task, domain, provider_hint=_p_hint)
        elif agent_id=="bixo":
            from app.development_team import run_development_team
            output=await _reliable(lambda: run_development_team(factory,task,memory_context,assistant="bixo",user_id="basil"), agent_id, task, domain, provider_hint=_p_hint)
        else: output=await _reliable(lambda: factory.run(domain,task,memory_context,assistant=agent_id,user_id="basil",allow_cloud_memory=True), agent_id, task, domain, provider_hint=_p_hint)
        if isinstance(output,str):
            # فشل موثوقية صادق (مهلة/انقطاع): لا نتيجة ولا ادعاء نجاح — الرد
            # يفصح بالفشل والسبب، ولا صف COMPLETED زائف في السجل.
            return output
        records=_DELEGATIONS.get()
        if records is not None:
            records.append({"agent":agent_id,"domain":domain,"provider":output.provider,"chars":len(output.answer)})
        delegation_id = await _ledger_record(agent_id, domain, task, output, reason)
        await _verification_pass(delegation_id, agent_id, domain, task, output, factory)
        return json.dumps({"status":"completed","agent":agent_id,"domain":domain,"reason":reason[:500],"provider":output.provider,"answer":output.answer[:16000],"requires_approval":output.requires_approval,"approval_reason":output.approval_reason},ensure_ascii=False)
    @agent.tool_plain
    async def delegate_to_hermes(task: str, mode: Literal["review", "research", "architecture"] = "review") -> str:
        """Delegate a bounded, read-only independent review/research task to the full Hermes runtime."""
        from app.control_plane import get_estop_state
        stop = get_estop_state()
        if stop["enabled"]:
            return json.dumps({"status": "stopped", "reason": stop["reason"]}, ensure_ascii=False)
        if not task.strip() or len(task) > 8000:
            return json.dumps({"status": "invalid_task"}, ensure_ascii=False)
        from app.hermes_bridge import run_hermes_task
        result = await run_hermes_task(task, mode=mode)
        if result.get("status") == "completed":
            records = _DELEGATIONS.get()
            if records is not None:
                records.append({"agent": "hermes", "domain": mode, "provider": result.get("provider", ""), "chars": len(result.get("answer", ""))})
        return json.dumps(result, ensure_ascii=False)

    @agent.tool_plain
    def list_specialists()->str:
        """List the specialist agents and their exclusive responsibilities."""
        return json.dumps([{"agent":"bixo","domain":"coding","role":"the only implementation agent: software, technical automation, workflows, APIs, webhooks, MCP/connectors and end-to-end system integration; runs tests and attaches evidence"},{"agent":"vira","domain":"vira","role":"engineering and security authority: architecture, code/test review, auth, permissions, vulnerabilities; read-only, BIXO implements"},{"agent":"niro","domain":"niro","role":"growth and marketing: social accounts, campaigns, customer inbox, message/comment replies, marketing automation requirements and growth"},{"agent":"wavica","domain":"accounting","role":"financial and accounting authority; reviews FINO output and deterministic accounting rules"},{"agent":"sira","domain":"sira","role":"external and technical research: tools, open-source projects, APIs/MCP, documentation, licensing, compatibility, source verification and learning; hands implementation to BIXO"},{"agent":"diva","domain":"content_design","role":"image, video, audio and creative production"},{"agent":"tiro","domain":"trading","role":"markets and investment analysis; real orders remain approval-gated"},{"agent":"hermes","domain":"independent_review","role":"separate Hermes runtime under BASILLIO for read-only architecture review, code review and external research; BIXO remains the only implementation agent"}],ensure_ascii=False)


async def _ledger_record(agent_id: str, domain: str, task: str, output, reason: str) -> str:
    """يكتب التفويض في سجل Postgres الدائم بمراحل PENDING→RUNNING→نهائي.

    الفشل في التسجيل لا يُفشل التفويض نفسه، لكنه يُسجَّل في الـlog ولا يُعلن
    حفظًا ناجحًا: مصدر الحقيقة الدائم متاح قدر الإمكان.
    """
    run_id = _RUN_ID.get()
    if not run_id:
        return ""
    try:
        from app.delegation_ledger import (
            STATUS_COMPLETED, STATUS_FAILED, STATUS_RUNNING,
            ensure_event_schema, ensure_schema, load_run, start_delegation, transition,
        )

        def _write() -> str:
            ensure_schema()
            ensure_event_schema()
            existing = None
            try:
                from app.delegation_ledger import records_for_run_idempotent
                existing = records_for_run_idempotent(run_id, agent_id, task)
            except Exception:  # noqa: BLE001 - منع التكرار تحسين لا شرط
                existing = None
            row_id = existing or start_delegation(
                run_id=run_id, thread_id=f"basillio:basil:supervisor:{run_id}",
                agent_id=agent_id, domain=domain, task=task,
            )
            transition(row_id, STATUS_RUNNING)
            if getattr(output, "requires_approval", False):
                from app.delegation_ledger import STATUS_BLOCKED
                transition(row_id, STATUS_BLOCKED,
                            provider=str(getattr(output, "provider", "") or ""),
                            model=str(getattr(output, "model", "") or ""),
                            error=_clean(str(getattr(output, "approval_reason", "") or ""), 1000))
            else:
                transition(row_id, STATUS_COMPLETED,
                           provider=str(getattr(output, "provider", "") or ""),
                           model=str(getattr(output, "model", "") or ""),
                           result_answer=str(getattr(output, "answer", "") or ""))
            return str(row_id)
        permanent_id = await asyncio.to_thread(_write)
        return permanent_id
    except Exception:  # noqa: BLE001 - التسجيل الدائم لا يُفشل الدورة
        logging.getLogger("bixo.delegation_ledger").exception(
            "delegation ledger write failed run_id=%s agent=%s", run_id, agent_id
        )
        return ""


def _primary_provider(factory, agent_id: str, domain: str) -> str:
    """المزود الأولي لوكيل التفويض (يُعرف قبل التنفيذ) لضبط مهلة run_with_deadline.

    هذا تصحيح بند provider="" (تقرير التدقيق 2026-12-01): المهلة تُحسب على
    المزود الأول للسلسلة؛ المحاولة الفعلية قد تتحول لمزود آخر والاسم الفعلي
    يُسجل في bixo_run_usage/basillio_delegations من مسار التنفيذ نفسه.
    """
    try:
        if agent_id == "niro":
            chain = factory._niro_chain_cached()
        else:
            chain = factory.provider_chains.get(domain) or []
        return str(chain[0][0]) if chain else ""
    except Exception:  # noqa: BLE001 — غياب التلميح لا يفشل التفويض
        return ""


async def _reliable(execute, agent_id: str, task: str, domain: str, provider_hint: str = ""):
    """غلاف الموثوقية (B): مهلة مزود + إعادة اتصال محدودة + deadline إجمالي.

    يعمل فقط داخل دورة BASILLIO المسجّلة (run_id مُربوط واتصال قاعدة) —
    الاختبارات المباشرة بلا سجل لا تتأثر والقفل التسلسلي لا يُمس.
    صف التفويض يُفتح قبل التنفيذ حتى تُسجّل كل محاولة اتصال في Postgres؛
    فشل الاتصال يزيد provider_attempts فقط (V2-3)؛ تجاوز الـdeadline يُنهي
    المهمة TIMED_OUT بلا نتيجة، والرد يفصح بالفشل الصادق (AC-R9).
    """
    from app.delegation_ledger import (
        STATUS_RUNNING, STATUS_TIMED_OUT, _settings_url, records_for_run_idempotent,
        start_delegation, transition,
    )
    run_id = _RUN_ID.get()
    if not run_id or not _settings_url():
        return await execute()

    def _open_row() -> str:
        existing = records_for_run_idempotent(run_id, agent_id, task)
        did = existing or start_delegation(
            run_id=run_id, thread_id=f"basillio:basil:supervisor:{run_id}",
            agent_id=agent_id, domain=domain, task=task,
        )
        transition(did, STATUS_RUNNING)
        return did

    def _record_provider_failure(delegation_id: str, provider: str, error: str) -> None:
        try:
            from app import delegation_verification as dv
            dv.record_provider_failure(delegation_id, provider, error)
        except Exception:  # noqa: BLE001 — عدّاد الموثوقية لا يفشل التفويض
            logging.getLogger("bixo.reliability").warning(
                "provider failure recording failed delegation=%s", delegation_id)

    try:
        delegation_id = await asyncio.to_thread(_open_row)
    except Exception:  # noqa: BLE001 — السجل غير متاح: تنفيذ مباشر بلا غلاف
        logging.getLogger("bixo.reliability").warning("ledger unavailable; executing without reliability wrapper")
        return await execute()

    from app.delegation_reliability import DelegationDeadlineExceeded, run_with_deadline
    try:
        return await run_with_deadline(
            execute,
            provider=provider_hint,
            delegation_id=delegation_id,
            record_provider_failure=(
                lambda did, prov, err: asyncio.to_thread(_record_provider_failure, did, prov, err)
            ),
        )
    except DelegationDeadlineExceeded as exc:
        try:
            def _write_fail() -> None:
                transition(delegation_id, STATUS_TIMED_OUT, error=str(exc)[:1000])
            await asyncio.to_thread(_write_fail)
        except Exception:  # noqa: BLE001
            logging.getLogger("bixo.reliability").exception(
                "failed to persist deadline failure delegation=%s", delegation_id)
        logging.getLogger("bixo.reliability").warning(
            "delegation deadline exceeded run_id=%s agent=%s: %s", run_id, agent_id, exc)
        return json.dumps({"status": "failed",
                           "reason": f"delegation_deadline_exceeded: {exc}"},
                          ensure_ascii=False)


async def _verification_pass(delegation_id: str, agent_id: str, domain: str, task: str, output, factory) -> None:
    """طبقة التحقق المستقل V2 بعد نجاح التنفيذ (معتمدة من المالك 2026-11-29).

    تعمل فقط حين يوجد سجل دائم (run_id مُربوط واتصال قاعدة) — بلا سجل
    لا تغيير في السلوك. فشل الطبقة نفسه لا يُفشل التفويض ولا يعلن
    اعتمادًا: النتيجة تبقى COMPLETED غير موثّقة، والسبب يُسجّل.
    """
    run_id = _RUN_ID.get()
    if not run_id or not delegation_id:
        return
    try:
        from app.config import get_settings
        settings = get_settings()
        if not getattr(settings, "verification_enabled", True):
            return
        from app.delegation_ledger import _settings_url
        if not _settings_url():
            return
        from app.verification_tools import build_verifier_prompt, run_verification

        from app.tool_call_log import bind_tool_call_log, reset_tool_call_log, snapshot_tool_calls

        async def verifier_runner(verifier_agent: str, v_task: str, v_answer: str, allowed_tools):
            from app.verification_tools import parse_verifier_verdict
            v_domain = AGENT_DOMAIN.get(verifier_agent, "niro")
            prompt = build_verifier_prompt(v_task, v_answer, (), allowed_tools)
            # سجل استدعاءات الأدوات الفعلي للمراجع (شرط المالك، المرحلة 4):
            # كل مخرَج أداة في هذا التشغيل يُسجّل ويربط حكمه بأدلة حقيقية.
            log_token = bind_tool_call_log()
            try:
                if verifier_agent == "niro":
                    v_output = await factory.run_niro(prompt, _MEMORY_CONTEXT.get())
                else:
                    v_output = await factory.run(v_domain, prompt, _MEMORY_CONTEXT.get(),
                                                 assistant=verifier_agent, user_id="basil",
                                                 allow_cloud_memory=True)
            finally:
                tool_log = snapshot_tool_calls()
                reset_tool_call_log(log_token)
            outcome = parse_verifier_verdict(str(getattr(v_output, "answer", "") or ""))
            if outcome is not None:
                outcome.tool_log = tool_log
            return outcome

        async def executor_rerun(notes: str) -> object:
            rerun_task = f"{task}\n\n[ملاحظات المراجع المستقل]:\n{notes[:2000]}"
            if agent_id == "niro":
                return await factory.run_niro(rerun_task, _MEMORY_CONTEXT.get())
            if agent_id == "bixo":
                from app.development_team import run_development_team
                return await run_development_team(factory, rerun_task, _MEMORY_CONTEXT.get(),
                                                  assistant="bixo", user_id="basil")
            return await factory.run(domain, rerun_task, _MEMORY_CONTEXT.get(),
                                     assistant=agent_id, user_id="basil", allow_cloud_memory=True)

        result = await run_verification(
            delegation_id=delegation_id, run_id=run_id,
            executor_agent=agent_id, domain=domain, task=task,
            answer=str(getattr(output, "answer", "") or ""),
            provider=str(getattr(output, "provider", "") or ""),
            internal_evidence_available=(agent_id == "bixo"),
            verifier_runner=verifier_runner,
            executor_rerun=executor_rerun,
        )
        logging.getLogger("bixo.verification").info(
            "verification result delegation=%s status=%s verdict=%s",
            delegation_id, result.get("status"), result.get("verdict"),
        )
    except Exception:  # noqa: BLE001 - فشل طبقة التحقق لا يُفشل التفويض ولا يعلن اعتمادًا
        logging.getLogger("bixo.verification").exception(
            "verification layer failed delegation=%s (result stays unverified)", delegation_id
        )
