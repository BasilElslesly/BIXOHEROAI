import asyncio
import contextlib
import hashlib
import hmac
import logging
import json
import re
import sys
from pathlib import Path
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command

from app import identity
from app.agent_registry import list_agents, resolve_agent_for_domain
from app.agents import AgentFactory, classify_domain
from app.config import Settings, get_settings
from app.control_plane import get_estop_state, set_estop
from app.mcp_health import inspect_mcp_health, probe_mcp_servers
from app.run_ledger import ensure_usage_schema, latest_run_id, model_trace_summary
from app.content_guard import ContentGuardCapability
from app.graph import build_graph, load_memory, persist_memory_background
from app.knowledge import ingest_document
from app import media as media_layer
from app.media_tools import save_incoming_media
from app.memory import save_memory
from app.schemas import (
    SiraCollectRequest,
    AgentRequest,
    AgentResponse,
    ApprovalRequest,
    BasillioRunRequest,
    BasillioRunResponse,
    ConversationImportRequest,
    CreateAccountRequest,
    FetchDecisionRequest,
    KnowledgeIngestRequest,
    KnowledgeIngestResponse,
    MemoryWriteRequest,
    TelegramLinkConfirmRequest,
)
from app.workspace_indexer import index_workspace
from app import skill_inventory
from app.browser_gateway import close_browser
from shared.sira import knowledge as sira_knowledge


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.active_agent_runs = set()
    settings = get_settings()
    _review_host = _bound_host_from_argv()
    app.state.auth_review_active = auth_review_mode_effective(settings, _review_host)
    if settings.auth_review_mode and not app.state.auth_review_active:
        logging.getLogger("bixoheroai.auth").critical(
            "AUTH REVIEW MODE requested but listener host=%r is not loopback; "
            "authentication stays ENFORCED.", _review_host,
        )
    elif app.state.auth_review_active:
        logging.getLogger("bixoheroai.auth").warning(
            "AUTH REVIEW MODE ACTIVE: owner API authentication is DISABLED on %s. "
            "Any local process can call owner routes. Revert before exposing the service.",
            _review_host,
        )
    if settings.database_url:
        try:
            await ensure_usage_schema(settings.database_url)
            await identity.ensure_tables(settings.database_url)
        except Exception:
            logger = logging.getLogger("bixoheroai.identity")
            logger.exception("Identity table setup failed; identity endpoints will fail closed.")
        # TaskPlan/DAG (ADR: خطّة BASILLIO): تهيئة المخطط + فحص التوافق + استرجاع المهام المنقطعة.
        # القفل التسلسلي في basillio_runtime يبقى كما هو؛ هذا الربط للحالة فقط.
        try:
            from app.basillio_planner_schema import (ensure_basillio_plan_schema,
                                                    verify_schema_compatibility)
            from app.basillio_planner import recover_interrupted, set_dsn
            set_dsn(None)  # المحرك يتبع settings.database_url في التشغيل الفعلي
            migration_info = await ensure_basillio_plan_schema(settings.database_url)
            await verify_schema_compatibility(settings.database_url)
            recovery = await recover_interrupted()
            logging.getLogger("bixoheroai.basillio.planner").info(
                "TaskPlan schema ready: %s | lease recovery: %s", migration_info, recovery,
            )
        except Exception:
            logger = logging.getLogger("bixoheroai.basillio.planner")
            logger.exception("TaskPlan schema/recovery failed; planner endpoints will fail closed.")
    factory = AgentFactory(settings)
    drift_task: asyncio.Task | None = None
    from app.service_watchdog import drift_watch_loop, watchdog_enabled
    from app.approval_notify import send_telegram_message

    if watchdog_enabled():
        async def _notify_owner(text: str) -> bool:
            return await send_telegram_message(
                settings.telegram_bot_token, settings.telegram_owner_chat_id, text, timeout=10.0
            )

        async def _watch() -> None:
            from app.service_watchdog import run_drift_watch
            import os as _os

            seconds = float(_os.getenv("BIXO_SERVICE_DRIFT_INTERVAL", "900"))
            await asyncio.sleep(float(_os.getenv("BIXO_SERVICE_DRIFT_STARTUP_DELAY", "45")))
            while True:
                try:
                    await run_drift_watch(notify=_notify_owner)
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - المراقبة لا تُسقط الخدمة
                    logging.getLogger("bixo.service_watchdog").exception("drift watch failed")
                await asyncio.sleep(max(60.0, seconds))

        drift_task = asyncio.create_task(_watch(), name="service-drift-watch")
    try:
        if settings.database_url:
            async with AsyncPostgresSaver.from_conn_string(settings.database_url) as saver:
                await saver.setup()
                app.state.graph = build_graph(factory, settings, saver)
                app.state.persistence = "postgres"
                app.state.factory = factory
                yield
        else:
            app.state.graph = build_graph(factory, settings, InMemorySaver())
            app.state.persistence = "memory"
            app.state.factory = factory
            yield
    finally:
        if drift_task is not None:
            drift_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await drift_task
        with contextlib.suppress(Exception):
            await close_browser()


from app.auth import (  # noqa: E402 - re-exported for existing callers and tests
    LOOPBACK_HOSTS,
    AgentPrincipal,
    _bound_host_from_argv,
    auth_review_mode_effective,
    require_agent_access,
    require_owner_access,
)


app = FastAPI(title="BIXO Agent Orchestrator", version="0.3.0", lifespan=lifespan)
from app import conversation_memory  # noqa: E402
from app.approval_routes import router as _approval_router  # noqa: E402
from app.dashboard_routes import router as _dashboard_router  # noqa: E402
from app.browser_routes import router as _browser_router  # noqa: E402
from app.capabilities_routes import router as _capabilities_router  # noqa: E402

app.include_router(_approval_router)
app.include_router(_dashboard_router)
app.include_router(_browser_router)
app.include_router(_capabilities_router)


@app.middleware("http")
async def track_and_interrupt_agent_runs(request: Request, call_next):
    """Track owner-facing agent HTTP runs so ESTOP can cancel in-flight graph/model/tool calls."""
    tracked_paths = {"/v1/agent/run", "/v1/basillio/run", "/v1/niro/run"}
    if request.method != "POST" or request.url.path not in tracked_paths:
        return await call_next(request)
    if get_estop_state()["enabled"]:
        return JSONResponse({"status":"stopped","reason":"BIXO ESTOP is active; no new run can start."},status_code=503)
    task=asyncio.current_task()
    active=getattr(request.app.state,"active_agent_runs",None)
    if active is None:
        active=set(); request.app.state.active_agent_runs=active
    if task is not None: active.add(task)
    try:
        return await call_next(request)
    except asyncio.CancelledError:
        return JSONResponse({"status":"stopped","reason":"The active agent run was interrupted by BIXO ESTOP."},status_code=503)
    finally:
        if task is not None: active.discard(task)


@app.get("/health")
async def health(request: Request):
    return {
        "service": "agent-orchestrator",
        "status": "ok",
        "persistence": getattr(request.app.state, "persistence", "starting"),
        "auth": "disabled_review_mode" if getattr(request.app.state, "auth_review_active", False) else "enforced",
        "content_guard": _content_guard_status(request),
        "estop": get_estop_state(),
        "mcp": inspect_mcp_health(get_settings().mcp_config_path, getattr(getattr(request.app.state, "factory", None), "toolsets_by_name", {})),
    }


def _content_guard_status(request: Request) -> dict:
    """Report how many live agents carry the BIXO content guard.

    The guard is attached to every agent at construction time, so a count
    below the number of constructed agents means a chain was built without it
    — visible in /health instead of silent.
    """
    factory = getattr(request.app.state, "factory", None)
    if factory is None:
        return {"status": "starting"}
    try:
        chains = [
            chain
            for mapping in (factory.provider_chains, factory.diva_provider_chains)
            for chain in mapping.values()
        ]
        agents = [agent for chain in chains for _provider, agent in chain]
        guarded = 0
        for agent in agents:
            if _has_content_guard(agent):
                guarded += 1
    except Exception:  # noqa: BLE001 - health must never fail on introspection
        return {"status": "unknown"}
    return {
        "status": "active" if agents and guarded == len(agents) else "degraded",
        "guarded_agents": guarded,
        "total_agents": len(agents),
    }


def _has_content_guard(agent) -> bool:
    """True when the agent's capability tree contains the content guard."""
    seen: set[int] = set()

    def walk(capability, depth: int = 0) -> bool:
        if capability is None or depth > 12 or id(capability) in seen:
            return False
        seen.add(id(capability))
        if isinstance(capability, ContentGuardCapability):
            return True
        for child in getattr(capability, "capabilities", ()) or ():
            if walk(child, depth + 1):
                return True
        return False

    try:
        return walk(agent.root_capability)
    except Exception:  # noqa: BLE001
        return False


@app.post("/v1/memory")
async def write_memory(data: MemoryWriteRequest, _: None = Depends(require_owner_access)):
    settings = get_settings()
    metadata = {
        **data.metadata,
        "source_label": data.source_label,
        "confidence": data.confidence,
        "verification_evidence": data.verification_evidence,
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    try:
        memory_id = await save_memory(
            settings, "basil", data.memory_type, data.title, data.content, metadata
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Memory write failed; inspect service logs.") from exc
    return {"status": "saved", "id": memory_id, "memory_type": data.memory_type}


@app.get("/v1/memory/profile")
async def memory_profile_endpoint(refresh: bool = False, _: None = Depends(require_owner_access)):
    """ملف المستخدم المشتق من Basil Memories (تفضيلات، أسلوب، حقائق، مشاريع)."""
    settings = get_settings()
    if not settings.database_url:
        raise HTTPException(status_code=503, detail="Memory database is not configured.")
    from shared import memory_profile as mp

    if refresh:
        profile = await mp.refresh_user_profile(settings.database_url)
    else:
        profile = await mp.load_user_profile(settings.database_url)
        if profile is None:
            profile = await mp.refresh_user_profile(settings.database_url)
    profile["note"] = (
        "الملف مشتق من Basil Memories عبر تجميع الذاكرة وتصعيد التعارضات؛ "
        "هو ملخص موجّه لا بديل عن التفاصيل المحفوظة."
    )
    return profile


@app.post("/v1/knowledge/index-workspace")
async def index_workspace_endpoint(_: None = Depends(require_owner_access)):
    """Incrementally index allowlisted BIXO source/docs/library files; owner-only."""
    try:
        return await index_workspace(get_settings())
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail="Workspace indexing failed; inspect service logs."
        ) from exc


@app.post("/v1/knowledge/ingest", response_model=KnowledgeIngestResponse)
async def ingest_knowledge(
    data: KnowledgeIngestRequest,
    _: None = Depends(require_owner_access),
):
    try:
        memory_ids = await ingest_document(
            get_settings(), data.title, data.content, data.source, data.metadata
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Knowledge ingestion failed; inspect service logs.") from exc
    return KnowledgeIngestResponse(
        document_title=data.title,
        chunks=len(memory_ids),
        memory_ids=memory_ids,
    )


@app.post("/v1/conversations/import")
async def import_chatgpt_conversation(
    data: ConversationImportRequest,
    _: None = Depends(require_owner_access),
):
    """Import an owner-authorized ChatGPT export into Basil's private semantic memory."""
    settings = get_settings()
    max_chunk_chars = 16000
    chunks: list[tuple[int, int, str, int]] = []
    current_lines: list[str] = []
    current_chars = 0
    chunk_start = 0
    chunk_end = 0
    chunk_messages = 0

    for index, message in enumerate(data.messages):
        content = message.content
        # Split exceptionally long messages while preserving role and timestamp.
        parts = [content[i:i + 10000] for i in range(0, len(content), 10000)]
        for part_index, part in enumerate(parts):
            header = f"[{message.role}]"
            if message.timestamp:
                header += f" [{message.timestamp}]"
            if len(parts) > 1:
                header += f" [part {part_index + 1}/{len(parts)}]"
            line = f"{header}: {part}"
            if current_lines and current_chars + len(line) + 1 > max_chunk_chars:
                chunks.append((chunk_start, chunk_end, "\n\n".join(current_lines), chunk_messages))
                current_lines = []
                current_chars = 0
                chunk_messages = 0
            if not current_lines:
                chunk_start = index
            current_lines.append(line)
            current_chars += len(line) + 1
            chunk_end = index
            chunk_messages += 1

    if current_lines:
        chunks.append((chunk_start, chunk_end, "\n\n".join(current_lines), chunk_messages))

    saved_ids: list[int] = []
    imported_at = datetime.now(UTC).isoformat()
    try:
        for chunk_index, (start_index, end_index, content, message_count) in enumerate(chunks):
            content_digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
            source_id = f"chatgpt:{data.conversation_id}:{chunk_index}:{content_digest}"
            memory_id = await save_memory(
                settings,
                "basil",
                "conversation",
                f"ChatGPT: {data.title} ({chunk_index + 1}/{len(chunks)})",
                content,
                {
                    "source": "chatgpt_export",
                    "source_id": source_id,
                    "conversation_id": data.conversation_id,
                    "chunk_index": chunk_index,
                    "message_start": start_index,
                    "message_end": end_index,
                    "message_count": message_count,
                    "imported_at": imported_at,
                },
            )
            saved_ids.append(memory_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Conversation import failed; inspect service logs.") from exc

    return {
        "status": "imported",
        "conversation_id": data.conversation_id,
        "chunks": len(saved_ids),
        "memory_ids": saved_ids,
        "owner_scope": "basil",
        "deduplication": "stable source_id per conversation chunk",
    }


def _agent_response(result: dict, thread_id: str, request: Request, status: str | None = None) -> AgentResponse:
    plan = result["plan"]
    interruptions = result.get("__interrupt__", ())
    if interruptions:
        interrupt_value = getattr(interruptions[0], "value", {}) or {}
        reason = interrupt_value.get("reason") or plan.approval_reason
        return AgentResponse(
            status="awaiting_approval",
            thread_id=thread_id,
            domain=plan.domain,
            answer="الطلب متوقف لحين موافقة المالك. لم يتم تشغيل الوكيل أو تنفيذ أي إجراء.",
            proposed_actions=[plan.summary] if plan.summary else [],
            requires_approval=True,
            approval_reason=reason or "موافقة المالك مطلوبة قبل التنفيذ.",
            provider="approval-gate",
            persistence=request.app.state.persistence,
            memory_loaded=False,
            memory_sent_to_model=False,
        )

    output = result["output"]
    return AgentResponse(
        status=status or ("rejected" if result.get("approval_denied") else "completed"),
        thread_id=thread_id,
        domain=plan.domain,
        answer=output.answer,
        proposed_actions=output.proposed_actions,
        requires_approval=False,
        approval_reason="",
        provider=output.provider,
        persistence=request.app.state.persistence,
        memory_loaded=bool(result.get("memory_context")),
        memory_sent_to_model=bool(result.get("memory_context")) and (
            output.provider.startswith("ollama:")
            or get_settings().model_provider.lower() == "ollama"
            or get_settings().cloud_include_memory
            or get_settings().openrouter_include_memory
            or bool(result.get("allow_cloud_memory"))
        ),
    )


@app.post("/v1/agent/run", response_model=AgentResponse)
async def run_agent(
    data: AgentRequest, request: Request,
    principal: AgentPrincipal = Depends(require_agent_access),
):
    # Namespace thread IDs by authenticated principal to prevent cross-account checkpoint access.
    client_thread_id = data.thread_id or str(uuid4())
    thread_id = f"{principal.assistant}:{principal.user_id}:{client_thread_id}"
    history_turns = (
        [{"role": turn.role, "text": turn.text} for turn in data.history] if data.history else []
    )
    # Continuity from the caller's own transcript, rendered as labelled reference
    # data. Defaults to no context when the channel sends none.
    speaker = "المستخدم" if principal.assistant == "diva" else "المالك"
    context = conversation_memory.build_context(thread_id, history_turns, speaker) if history_turns else ""
    message = f"{context}\n\n{data.message}" if context else data.message
    try:
        result = await request.app.state.graph.ainvoke(
            {
                "message": message,
                "approval_text": data.message,
                "user_id": principal.user_id,
                "memory_user_id": "basil",
                "assistant": principal.assistant,
                "agent_id": principal.assistant,
                "thread_id": thread_id,
                **({"domain": data.domain} if data.domain else {}),
                # Owner-authorized agents share the same context with the configured
                # cloud-first model gateway. Secondary DIVA accounts remain isolated.
                "allow_cloud_memory": principal.user_id == "basil",
            },
            config={"configurable": {"thread_id": thread_id}},
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Agent execution failed; inspect service logs.") from exc
    return _agent_response(result, thread_id, request)


@app.post("/v1/diva/media/inspect")
async def inspect_diva_media(
    file: UploadFile = File(...),
    kind: str = Form("auto"),
    language: str = Form("ar"),
    question: str = Form(""),
    principal: AgentPrincipal = Depends(require_agent_access),
):
    """Transcribe a voice note or describe an image for the authenticated DIVA account.

    The file is stored inside the caller's private media scope and analysed by the
    free-first media chain; nothing is written outside that scope.
    """
    if principal.assistant not in {"diva", "bixo"}:
        raise HTTPException(status_code=403, detail="Only DIVA accounts can ingest private media.")
    limit = 20 * 1024 * 1024
    payload = await file.read(limit + 1)
    if len(payload) > limit:
        raise HTTPException(status_code=413, detail="Attachment exceeds the 20MB limit.")
    if not payload:
        raise HTTPException(status_code=400, detail="Empty attachment.")
    try:
        path = save_incoming_media(principal.user_id, payload, file.filename or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    selected = kind if kind in {"audio", "image", "video"} else None
    suffix = path.suffix.lower()
    if selected is None:
        if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
            selected = "image"
        elif suffix in {".mp4", ".mov", ".webm", ".m4v"}:
            selected = "video"
        else:
            selected = "audio"
    try:
        if selected == "image":
            mime = file.content_type or "image/jpeg"
            text = await media_layer.describe_image(payload, mime, question)
            provider = "vision"
        elif selected == "video":
            mime = file.content_type or "video/mp4"
            text = await media_layer.describe_video(payload, mime, question)
            provider = "vision_video"
        else:
            transcript = await media_layer.transcribe_audio(payload, language or None)
            text = transcript.text
            provider = f"{transcript.provider} · {transcript.model}"
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Media analysis failed; check provider status.") from exc
    return {"status": "ok", "kind": selected, "path": str(path), "text": text, "provider": provider}




@app.get("/v1/system/estop")
async def system_estop_status(_: None = Depends(require_owner_access)):
    return get_estop_state()

@app.post("/v1/system/estop")
async def system_estop_update(data: dict, request: Request, _: None = Depends(require_owner_access)):
    enabled=data.get("enabled")
    if not isinstance(enabled,bool): raise HTTPException(status_code=400,detail="enabled must be a boolean")
    state=set_estop(enabled,str(data.get("reason",""))[:500])
    cancelled=0
    if enabled:
        current=asyncio.current_task()
        for task in tuple(getattr(request.app.state,"active_agent_runs",set())):
            if task is not current and not task.done():
                task.cancel(); cancelled+=1
    return {"scope":"BIXO orchestrator agent HTTP runs and new delegations","active_runs_cancel_requested":cancelled,**state}

@app.get("/v1/mcp/health")
async def mcp_health_endpoint(request: Request, _: None = Depends(require_owner_access)):
    preflight=inspect_mcp_health(get_settings().mcp_config_path,request.app.state.factory.toolsets_by_name)
    live=await probe_mcp_servers(get_settings().mcp_config_path)
    return {"preflight":preflight,"live_probe":live,"status":"ok" if preflight["status"]=="ok" and live["status"]=="ok" else "degraded"}

@app.post("/v1/identity/owner-otp/request")
async def owner_otp_request(
    _: None = Depends(require_owner_access),
) -> dict:
    """أرسل رمز إثبات هوية المالك إلى بريده. لا يُعاد الرمز في الاستجابة."""
    from app.owner_otp import request_code

    return request_code(channel="api")


@app.post("/v1/identity/owner-otp/verify")
async def owner_otp_verify(
    data: dict,
    _: None = Depends(require_owner_access),
) -> dict:
    """أكّد رمز البريد؛ النجاح يصدر تصريح صلاحيات مالك لمدة 30 دقيقة."""
    from app.owner_otp import verify_code

    code = str((data or {}).get("code") or "")
    if not code:
        raise HTTPException(status_code=422, detail="code مطلوب.")
    return verify_code(code, channel="api")


@app.get("/v1/identity/owner-otp/status")
async def owner_otp_status(
    _: None = Depends(require_owner_access),
) -> dict:
    """تشخيص قناة بريد المالك: جاهزة أم تحتاج خطوة (بلا أسرار)."""
    from app.owner_otp import mail_health

    return mail_health()


@app.post("/v1/identity/owner-otp/test-mail")
async def owner_otp_test_mail(
    _: None = Depends(require_owner_access),
) -> dict:
    """أرسل رسالة اختبار حقيقية إلى بريد المالك وأبلغ بالنتيجة الفعلية."""
    from app.owner_otp import send_test_mail

    return send_test_mail()


@app.get("/v1/system/privileged-status")
async def privileged_status(
    _: None = Depends(require_owner_access),
) -> dict:
    """حالة صلاحيات المالك الكاملة (قراءة فقط)."""
    from app.privileged_access import status

    return status()


@app.get("/v1/system/privileged-audit")
async def privileged_audit_read(
    limit: int = 100,
    action: str = "",
    decision: str = "",
    event: str = "",
    _: None = Depends(require_owner_access),
) -> dict:
    """قراءة سجل الامتيازات (للمالك فقط) — فلترة اختيارية بـaction/decision/event."""
    from app.privileged_access import read_audit

    return {
        "file": str(__import__("app.privileged_access", fromlist=["AUDIT_FILE"]).AUDIT_FILE),
        "rows": read_audit(limit=limit, action=action, decision=decision, event=event),
    }


@app.get("/v1/system/service-drift")
async def system_service_drift(
    _: None = Depends(require_owner_access),
) -> dict:
    """كشف الخدمات التي تُدار خارج systemd (قراءة فقط، بلا أي تحكم)."""
    from app.service_drift import detect_drift

    findings = detect_drift()
    return {
        "status": "drift" if findings else "clean",
        "count": len(findings),
        "findings": findings,
        "note": "قراءة فقط: systemctl --user show + ss + cgroup.procs.",
    }


@app.get("/v1/system/retention-policy")
async def retention_policy_endpoint(_: None = Depends(require_owner_access)):
    path=Path(__file__).resolve().parents[1]/"config"/"session_retention_policy.json"
    return json.loads(path.read_text(encoding="utf-8"))

@app.get("/v1/usage/runs")
async def usage_runs_endpoint(limit: int = 50, _: None = Depends(require_owner_access)):
    settings=get_settings()
    if not settings.database_url: raise HTTPException(status_code=503,detail="Usage ledger database is not configured.")
    import psycopg
    limit=max(1,min(int(limit),200))
    async with await psycopg.AsyncConnection.connect(settings.database_url) as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT run_id,agent_id,domain,provider,input_tokens,output_tokens,total_tokens,tool_calls,estimated_cost_usd,cost_basis,created_at FROM bixo_run_usage ORDER BY created_at DESC LIMIT %s",(limit,))
            rows=await cur.fetchall()
    return {"runs":[{"run_id":str(r[0]),"agent_id":r[1],"domain":r[2],"provider":r[3],"input_tokens":r[4],"output_tokens":r[5],"total_tokens":r[6],"tool_calls":r[7],"estimated_cost_usd":str(r[8]) if r[8] is not None else None,"cost_basis":r[9],"created_at":r[10].isoformat()} for r in rows]}


@app.get("/v1/usage/summary")
async def usage_summary_endpoint(_: None = Depends(require_owner_access)):
    settings=get_settings()
    if not settings.database_url: raise HTTPException(status_code=503,detail="Usage ledger database is not configured.")
    import psycopg
    async with await psycopg.AsyncConnection.connect(settings.database_url) as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT provider,count(*),coalesce(sum(input_tokens),0),coalesce(sum(output_tokens),0),coalesce(sum(total_tokens),0),coalesce(sum(estimated_cost_usd),0),count(*) FILTER (WHERE estimated_cost_usd IS NULL) FROM bixo_run_usage GROUP BY provider ORDER BY count(*) DESC")
            rows=await cur.fetchall()
    return {"rows":[{"provider":r[0],"runs":r[1],"input_tokens":r[2],"output_tokens":r[3],"total_tokens":r[4],"known_estimated_cost_usd":str(r[5]),"unknown_rate_runs":r[6]} for r in rows],"note":"Local/free API cost estimates are zero; unknown rates are never assumed free. Electricity and indirect costs are excluded."}


@app.post("/v1/sira/collect")
async def collect_sira_knowledge(
    data: SiraCollectRequest,
    _: None = Depends(require_owner_access),
):
    """Owner-authenticated trigger for SIRA's bounded source collection and RAG indexing."""
    from app.sira_tools import collect_sira_research

    try:
        result = await collect_sira_research(data.limit_per_query)
        return {"status": "completed", "result": json.loads(result)}
    except Exception as exc:
        logging.getLogger("bixoheroai.sira").exception("SIRA scheduled collection failed")
        raise HTTPException(status_code=502, detail="SIRA collection failed; inspect service logs.") from exc


@app.get("/v1/basillio/agents")
async def basillio_list_agents(_: None = Depends(require_owner_access)):
    """Owner-only view of the central supervisor and registered worker agents."""
    return {"supervisor": "BASILLIO", "agents": list_agents()}


# --------------------------------------------------------------------------- #
# نقاط تحكم المالك في خطط BASILLIO (TaskPlan/DAG) — PostgreSQL مصدر الحقيقة
# --------------------------------------------------------------------------- #

class BasillioPlanTask(BaseModel):
    seq: int
    title: str
    agent_id: str
    domain: str
    description: str = ""
    depends_on_seq: list[int] = []


class BasillioPlanCreate(BaseModel):
    thread_id: str
    owner_request: str
    title: str
    description: str = ""
    tasks: list[BasillioPlanTask]


class BasillioTaskResult(BaseModel):
    delegation_token: str
    status: Literal["succeeded", "failed", "waiting_approval"]
    result_summary: str = ""
    provider: str = ""
    failure_reason: str = ""


@app.post("/v1/basillio/plans")
async def basillio_create_plan(data: BasillioPlanCreate, _: None = Depends(require_owner_access)):
    """إنشاء خطة TaskPlan (نقطة مالك). المحرك يفرض السقوف وكشف الدورات."""
    from app.basillio_planner import PlannerError, TaskSpec, create_plan
    try:
        result = await create_plan(
            data.thread_id, data.owner_request, data.title,
            [TaskSpec(seq=t.seq, title=t.title, agent_id=t.agent_id, domain=t.domain,
                      description=t.description, depends_on_seq=t.depends_on_seq)
             for t in data.tasks],
            actor="basillio", description=data.description,
        )
        return result
    except PlannerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/v1/basillio/plans")
async def basillio_list_plans(status: str | None = None, limit: int = 50,
                              _: None = Depends(require_owner_access)):
    from app.basillio_planner import PlannerError, list_plans
    try:
        return {"plans": await list_plans(status, limit=max(1, min(limit, 200)))}
    except PlannerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/v1/basillio/plans/{plan_id}")
async def basillio_plan_state(plan_id: str, _: None = Depends(require_owner_access)):
    from app.basillio_planner import PlannerError, plan_state
    try:
        return await plan_state(plan_id)
    except PlannerError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/basillio/plans/{plan_id}/ready")
async def basillio_plan_ready(plan_id: str, _: None = Depends(require_owner_access)):
    """تنشيط الجاهزية: ينقل المهام المستوفية لready والخطة إلى executing."""
    from app.basillio_planner import PlannerError, mark_ready
    try:
        ready = await mark_ready(plan_id)
        return {"status": "ok", "ready_tasks": ready}
    except PlannerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/v1/basillio/plans/{plan_id}/pause")
async def basillio_plan_pause(plan_id: str, _: None = Depends(require_owner_access)):
    from app.basillio_planner import PlannerError, pause_plan
    try:
        return {"status": await pause_plan(plan_id)}
    except PlannerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/v1/basillio/plans/{plan_id}/resume")
async def basillio_plan_resume(plan_id: str, _: None = Depends(require_owner_access)):
    from app.basillio_planner import PlannerError, resume_plan
    try:
        return {"status": await resume_plan(plan_id)}
    except PlannerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/v1/basillio/plans/{plan_id}/cancel")
async def basillio_plan_cancel(plan_id: str, _: None = Depends(require_owner_access)):
    from app.basillio_planner import PlannerError, cancel_plan
    try:
        return {"status": await cancel_plan(plan_id)}
    except PlannerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/v1/basillio/plans/{plan_id}/claim")
async def basillio_plan_claim(plan_id: str, _: None = Depends(require_owner_access)):
    """حجز أول مهمة جاهزة (نقطة تنفيذ للمالك/الوكيل) — delegation_token لا يُسجّل."""
    from app.basillio_planner import PlannerError, claim_ready
    try:
        return await claim_ready(plan_id)
    except PlannerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/v1/basillio/tasks/{task_id}/result")
async def basillio_task_result(task_id: str, data: BasillioTaskResult,
                               _: None = Depends(require_owner_access)):
    """تسجيل نتيجة مهمة بحماية delegation_token (رفض النتائج القديمة تلقائيًا)."""
    from app.basillio_planner import PlannerError, record_result
    try:
        return await record_result(
            task_id, data.delegation_token, data.status,
            result_summary=data.result_summary, provider=data.provider,
        )
    except PlannerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/v1/basillio/tasks/{task_id}/resume")
async def basillio_task_resume(task_id: str, _: None = Depends(require_owner_access)):
    """موافقة المالك: waiting_approval → ready لتُحجز من جديد."""
    from app.basillio_planner import PlannerError, resume_task
    try:
        return {"status": await resume_task(task_id)}
    except PlannerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/v1/basillio/tasks/{task_id}/heartbeat")
async def basillio_task_heartbeat(task_id: str, _: None = Depends(require_owner_access)):
    from app.basillio_planner import PlannerError, heartbeat
    try:
        return {"status": await heartbeat(task_id)}
    except PlannerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/v1/basillio/plans/{plan_id}/mirror-flowplan")
async def basillio_plan_mirror(plan_id: str, _: None = Depends(require_owner_access)):
    """دفع الخطة إلى FlowPlan كمرآة استعراضية (أفضل جهد؛ لا يعدل PostgreSQL)."""
    from app.basillio_plan_mirror import mirror_plan_to_flowplan
    try:
        return await mirror_plan_to_flowplan(plan_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"فشل الرفع: {exc}") from exc


@app.post("/v1/basillio/planner/recover")
async def basillio_planner_recover(lease_timeout_seconds: int = 900,
                                   _: None = Depends(require_owner_access)):
    """استرجاع المهام running المنتهية مهلتها (Lease Recovery) يدويًا من المالك."""
    from app.basillio_planner import recover_interrupted
    return await recover_interrupted(lease_timeout_seconds=max(0, lease_timeout_seconds))


@app.get("/v1/agents/tool-manifest")
async def agent_tool_manifest(request: Request, _: None = Depends(require_owner_access)):
    """أدوات كل وكيل كما هي مسجَّلة فعليًا في الذاكرة (أسماء فقط، بلا أسرار).

    الغرض: التحقق من أن مهام الوكيل على الورق = أدواته في التشغيل، ومنع
    «مهارة موجودة في الكتالوج وغير موصولة».
    """
    factory = getattr(request.app.state, "factory", None)
    if factory is None:
        raise HTTPException(status_code=503, detail="Agent factory is not initialized.")
    def _tool_names(agent) -> list[str]:
        names: set[str] = set()
        direct = getattr(agent, "tools", None)
        if isinstance(direct, dict):
            names.update(direct)
        for toolset in getattr(agent, "_construction_toolsets", None) or []:
            tools = getattr(toolset, "tools", None)
            if hasattr(tools, "keys"):
                names.update(str(key) for key in tools.keys())
        return sorted(names)

    manifest: dict[str, list[str]] = {}
    for domain, agent in getattr(factory, "agents", {}).items():
        manifest[domain] = _tool_names(agent)
    for chain in getattr(factory, "diva_provider_chains", {}) or {}:
        agents_list = chain if isinstance(chain, list) else []
        if agents_list:
            manifest["content_design_diva"] = _tool_names(agents_list[0])
    return {
        "domains": len(manifest),
        "manifest": manifest,
        "process_tools_by_owner": {
            "bixo": ["start_background_process", "wait_for_process", "terminate_background_process",
                     "list_background_processes", "read_process_output"],
            "niro": ["list_background_processes", "read_process_output"],
        },
    }


_DIVA_TASK_ACTION_MARKERS = (
    "افتح", "اقرا", "اقرأ", "اكتب", "اكتبي", "نفذ", "شغل", "ابحث", "راجع",
    "حلل", "اعمل", "سجل", "احفظ", "ارسل", "ابعت", "احجز", "عدل", "احذف",
    "امسح", "ثبت", "حمل", "نزل", "شوف", "ابني", "طور", "صلح", "اختبر",
    "تحقق", "قارن", "open", "read", "write", "run", "execute", "search",
    "send", "delete", "create", "list", "check", "find", "download",
    "install", "update", "deploy", "fix", "build", "test", "edit", "move",
    "copy", "schedule", "book", "analyze", "compare",
)


def _has_diva_task_action(message: str) -> bool:
    """Return True when a general DIVA message asks for tool-backed work.

    The DIVA inbox answers ordinary conversation and creative work directly.
    Once the owner asks to open, read, send, change or execute something, the
    request must still enter BASILLIO's supervised tool path rather than being
    answered by a persona that lacks those tools.
    """
    text = message.casefold()
    return any(marker in text for marker in _DIVA_TASK_ACTION_MARKERS)


@app.post("/v1/basillio/run", response_model=BasillioRunResponse)
async def basillio_run(
    data: BasillioRunRequest,
    request: Request,
    _: None = Depends(require_owner_access),
):
    """Run an owner task through BASILLIO's multi-agent control plane.

    NIRO handles platform R&D; TIRO handles trading research and local paper
    trading only. Both are owner-authenticated specialists. Unconfigured specialists
    continue to fall back to BIXO. Existing BIXO and DIVA authentication contracts
    remain unchanged.
    """
    if get_estop_state()["enabled"]:
        raise HTTPException(status_code=503, detail="BIXO ESTOP is active; no new work can start.")
    task_hint = data.domain or classify_domain(data.message)
    request_id = str(uuid4())
    client_thread_id = data.thread_id or request_id
    # The owner's DIVA inbox is a user-facing persona, not a task router. General
    # conversation and creative work run in DIVA directly so her identity, voice,
    # model override and memory thread stay consistent. Every actual task domain
    # (coding, research, trading, mail, finance, ...) still enters BASILLIO below.
    direct_diva = data.entry_agent == "diva" and (
        task_hint == "content_design"
        or (task_hint == "general" and not _has_diva_task_action(data.message))
    )
    if direct_diva:
        thread_id = f"diva:basil:{client_thread_id}"
    else:
        thread_id = f"basillio:basil:supervisor:{client_thread_id}"
    history_turns = (
        [{"role": turn.role, "text": turn.text} for turn in data.history] if data.history else []
    )
    # Long conversations cannot be pasted in full: the rolling summary carries the
    # early turns, the newest ones stay verbatim.
    # The rolling summary is used even when the channel sends no transcript: that is
    # exactly the cross-session case ("contrast with what we discussed earlier").
    context_block = conversation_memory.build_context(thread_id, history_turns)
    history_block = f"\n\n{context_block}\n" if context_block else ""
    if direct_diva:
        direct_message = f"{data.message}{history_block}"
        try:
            result = await request.app.state.graph.ainvoke(
                {
                    "message": direct_message,
                    "approval_text": data.message,
                    "user_id": "basil",
                    "memory_user_id": "basil",
                    "assistant": "diva",
                    "agent_id": "diva",
                    "thread_id": thread_id,
                    "domain": "content_design",
                    "allow_cloud_memory": True,
                },
                config={"configurable": {"thread_id": thread_id}},
            )
        except Exception as exc:
            logging.getLogger("bixoheroai.diva").exception(
                "DIVA owner-channel run failed request_id=%s", request_id
            )
            raise HTTPException(
                status_code=502,
                detail="DIVA execution failed; inspect service logs.",
            ) from exc
        response = _agent_response(result, thread_id, request)
        if history_turns:
            asyncio.create_task(
                conversation_memory.update_after_turn(
                    getattr(request.app.state, "factory", None), thread_id, history_turns
                )
            )
        logging.getLogger("bixoheroai.diva").info(
            "DIVA owner-channel task completed request_id=%s status=%s provider=%s",
            request_id,
            response.status,
            response.provider,
        )
        return BasillioRunResponse(
            delegated_agent="diva",
            delegation_status="direct_diva",
            request_id=request_id,
            result=response,
        )
    supervisor_message = (
        f"Owner task (you are BASILLIO, the sole supervisor):\n{data.message}\n"
        f"{history_block}\n"
        f"Domain classifier hint (not a command): {task_hint}. Entry channel: {data.entry_agent or 'owner'}.\n"
        "If the task requires writing, editing, fixing or testing code, you MUST delegate it to bixo with "
        "delegate_to_specialist and report the delegated result; never paste code as the deliverable. "
        "Otherwise decide whether to answer directly or delegate to one or more specialists. Use delegate_to_specialist; "
        "inspect each result and synthesize one owner-facing answer. Never claim delegation without status=completed. "
        "If owner_approval_required, do not retry or bypass approval. Use list_specialists when role ownership is unclear."
    )
    from app.basillio_runtime import begin_delegation_scope, bind_run_id, end_delegation_scope, reset_run_id
    scope = begin_delegation_scope()
    run_token = bind_run_id(request_id)
    try:
        result = await request.app.state.graph.ainvoke(
            {"message":supervisor_message,"approval_text":data.message,"user_id":"basil","memory_user_id":"basil","assistant":"basillio",
             "agent_id":"basillio","thread_id":thread_id,"domain":"communications","allow_cloud_memory":True},
            config={"configurable":{"thread_id":thread_id}},
        )
    except Exception as exc:
        end_delegation_scope(scope)
        reset_run_id(run_token)
        logging.getLogger("bixoheroai.basillio").exception("BASILLIO supervisor run failed request_id=%s",request_id)
        raise HTTPException(status_code=502,detail="BASILLIO supervisor execution failed; inspect service logs.") from exc
    delegations = end_delegation_scope(scope)
    reset_run_id(run_token)

    if not delegations and task_hint in {"coding", "software_maintenance"}:
        # The supervisor described work instead of delegating it. For an explicit
        # implementation request that is not an answer, so route it to BIXO for real
        # and say so plainly rather than shipping a promise.
        logging.getLogger("bixoheroai.basillio").warning(
            "Supervisor claimed no delegation for an implementation task; routing to BIXO. request_id=%s", request_id
        )
        specialist_thread = f"bixo:basil:{request_id}"
        try:
            result = await request.app.state.graph.ainvoke(
                {"message":data.message,"approval_text":data.message,"user_id":"basil","memory_user_id":"basil","assistant":"bixo",
                 "agent_id":"bixo","thread_id":specialist_thread,"domain":task_hint,"allow_cloud_memory":True},
                config={"configurable":{"thread_id":specialist_thread}},
            )
            thread_id = specialist_thread
            supervisor_note = (
                "ملاحظة: BASILLIO لم ينفّذ تفويضًا فعليًا لهذا الطلب، فتم توجيهه تلقائيًا إلى BIXO "
                "لينفّذه بدل الاكتفاء بوصفه.\n\n"
            )
            if isinstance(result, dict) and result.get("output") is not None:
                result = dict(result)
                result["output"] = result["output"].model_copy(
                    update={"answer": supervisor_note + (result["output"].answer or "")}
                )
        except Exception:
            logging.getLogger("bixoheroai.basillio").exception(
                "Deterministic BIXO fallback failed request_id=%s", request_id
            )

    if history_turns:
        # Fire-and-forget: summarizing must never delay or break the owner's answer.
        asyncio.create_task(
            conversation_memory.update_after_turn(
                getattr(request.app.state, "factory", None), thread_id, history_turns
            )
        )

    response = _agent_response(result, thread_id, request)
    logging.getLogger("bixoheroai.basillio").info(
        "BASILLIO delegations verified request_id=%s count=%s", request_id, len(delegations)
    )
    logging.getLogger("bixoheroai.basillio").info(
        "BASILLIO supervisor task completed request_id=%s status=%s",
        request_id, response.status,
    )
    try:
        from app.delegation_ledger import load_run
        persistent_delegations = await asyncio.to_thread(load_run, request_id, "", 50)
    except Exception:  # noqa: BLE001 - القراءة لا تُفشل الرد
        persistent_delegations = []
        logging.getLogger("bixo.delegation_ledger").warning("delegation ledger read failed request_id=%s", request_id)

    # تتبع تنفيذ النماذج (قرار المالك 2026-12-01): بيانات وصفية اختيارية
    # لا تكسر العملاء الحاليين؛ بلا بيانات تعود unknown ولا يُختلق شيء.
    trace = None
    try:
        trace = await model_trace_summary(get_settings().database_url, request_id)
    except Exception:  # noqa: BLE001 - التتبع لا يُفشل الرد
        logging.getLogger("bixo.run_ledger").warning("model trace read failed request_id=%s", request_id)

    return BasillioRunResponse(
        delegated_agent="basillio",
        delegation_status="supervisor_runtime",
        request_id=request_id,
        result=response,
        model_trace=trace,
    )


@app.get("/v1/basillio/model-trace/{scope}")
async def basillio_model_trace(
    scope: str,
    _: None = Depends(require_owner_access),
):
    """تتبع تنفيذ النماذج لطلب: {scope} = run_id أو latest (آخر طلب له تتبع).

    للمالك فقط. بلا بيانات يرجع unknown مع السبب — لا اختلاق أسماء.
    """
    from app.config import get_settings
    settings = get_settings()
    run_id = scope
    if scope == "latest":
        run_id = await latest_run_id(settings.database_url)
        if not run_id:
            return {"run_id": "", "basillio": {"provider": "unknown", "model": "unknown", "reason": "no_traced_runs"}}
    try:
        trace = await model_trace_summary(settings.database_url, run_id)
    except Exception as exc:  # noqa: BLE001 - القراءة لا تُفشل الرد
        raise HTTPException(status_code=502, detail="model trace read failed; inspect service logs.") from exc
    if not trace:
        return {"run_id": run_id, "basillio": {"provider": "unknown", "model": "unknown", "reason": "no_usage_rows"}}
    return trace


#: المواضيع التي يجوز للمالك استئنافها بعد بوابة الموافقة.
#: BIXO للتنفيذ، وVIRA/NIRO للمراجعة القرائية التي قد تُحجب بسبب ألفاظ حساسة
#: في نص الطلب؛ بلا هذا الاستثناء تصبح المراجعة الأمنية طريقًا مسدودًا.
APPROVAL_RESUMABLE_PREFIXES = ("bixo:basil:", "vira:basil:", "niro:basil:", "basillio:basil:")


@app.post("/v1/agent/approve", response_model=AgentResponse)
async def approve_agent_run(
    data: ApprovalRequest,
    request: Request,
    _: None = Depends(require_owner_access),
):
    if not data.thread_id.startswith(APPROVAL_RESUMABLE_PREFIXES):
        raise HTTPException(
            status_code=403,
            detail="Only owner-scoped review/execution tasks can be approved.",
        )
    try:
        from app.privileged_access import link_approval
        link_approval(
            thread_id=data.thread_id,
            task_ref=str(getattr(data, "task_ref", "") or data.thread_id),
            decision="approved" if data.approved else "rejected",
            actor="owner",
            source="/v1/agent/approve",
        )
    except Exception:  # noqa: BLE001 — تسجيل الموافقة لا يمنع استكمالها
        logging.getLogger("bixo.privileged").warning("approval audit link failed thread=%s", data.thread_id)
    try:
        result = await request.app.state.graph.ainvoke(
            Command(resume=data.approved),
            config={"configurable": {"thread_id": data.thread_id}},
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Approval continuation failed; inspect service logs.") from exc
    return _agent_response(result, data.thread_id, request, status="completed" if data.approved else "rejected")


# --------------------------------------------------------------------------
# Account identity endpoints (owner-token protected, server-side rules only).
# --------------------------------------------------------------------------

def _identity_database_url(settings: Settings) -> str:
    return settings.database_url or "postgresql:///bixoheroai_orchestrator?user=basil"


@app.get("/v1/sira/claims/pending")
async def list_sira_pending_claims(
    limit: int = 20,
    _: None = Depends(require_owner_access),
):
    """Owner-only list of all pending SIRA knowledge reviews, including already-notified cards."""
    try:
        claims = await sira_knowledge.list_pending_review_claims(
            _identity_database_url(get_settings()), limit=limit
        )
        return {"count": len(claims), "claims": claims}
    except Exception as exc:
        logging.getLogger("bixoheroai.sira").exception("Could not list pending SIRA review claims")
        raise HTTPException(status_code=503, detail="SIRA review queue is unavailable.") from exc


@app.post("/v1/sira/claims/{claim_id}/decision")
async def decide_sira_claim_endpoint(
    claim_id: int,
    data: dict,
    _: None = Depends(require_owner_access),
):
    """Owner-only per-claim decision from the private BIXO Telegram bot."""
    decision = str(data.get("decision") or "")
    settings = get_settings()
    try:
        return await sira_knowledge.decide_review_claim(
            _identity_database_url(settings), claim_id, decision
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="SIRA claim not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="SIRA decision could not be persisted.") from exc


@app.post("/v1/sira/tasks/{task_id}/decision")
async def decide_sira_task_endpoint(
    task_id: int,
    data: dict,
    request: Request,
    _: None = Depends(require_owner_access),
):
    """Owner approval gate for the SIRA development queue; approved tasks are consumed once."""
    decision = str(data.get("decision") or "")
    if decision not in {"approved", "rejected"}:
        raise HTTPException(status_code=400, detail="decision must be approved or rejected")
    settings = get_settings()
    db = _identity_database_url(settings)
    try:
        async with await __import__("psycopg").AsyncConnection.connect(db) as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT status,metadata,title FROM sira_tasks WHERE id=%s FOR UPDATE", (task_id,))
                row = await cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="SIRA task not found")
                meta = row[1] if isinstance(row[1], dict) else {}
                current_state = meta.get("workflow_state")
                if row[0] != "open" or current_state not in {"awaiting_owner_approval", "awaiting_secondary_approval"}:
                    raise HTTPException(status_code=409, detail="Task is no longer awaiting an owner decision")
                secondary = current_state == "awaiting_secondary_approval"
                meta.update({"owner_decision": decision, "owner_decided_at": datetime.now(UTC).isoformat()})
                if decision == "rejected":
                    meta["workflow_state"] = "rejected"
                    status = "rejected"
                elif secondary:
                    meta["workflow_state"] = "resuming_after_owner_approval"
                    status = "in_progress"
                else:
                    meta["workflow_state"] = "approved"
                    status = "open"
                await cur.execute("UPDATE sira_tasks SET status=%s,metadata=%s::jsonb,updated_at=now() WHERE id=%s",
                                  (status, json.dumps(meta, ensure_ascii=False), task_id))
                await conn.commit()
        if decision == "approved":
            from app.task_pipeline import execute_approved_task, resume_approved_task
            if secondary:
                asyncio.create_task(resume_approved_task(request, task_id, meta.get("result_thread_id", "")), name=f"sira-task-resume-{task_id}")
            else:
                asyncio.create_task(execute_approved_task(request, task_id), name=f"sira-task-{task_id}")
        return {"task_id": task_id, "title": row[2], "decision": decision,
                "status": status, "execution_started": decision == "approved", "secondary_approval": secondary}
    except HTTPException:
        raise
    except Exception as exc:
        logging.getLogger("bixoheroai.sira").exception("SIRA task approval failed task_id=%s", task_id)
        raise HTTPException(status_code=503, detail="SIRA task decision could not be saved") from exc


@app.get("/v1/basillio/delegations/{run_id}")
async def basillio_delegations_endpoint(run_id: str, _: None = Depends(require_owner_access)):
    """استرجاع تفويضات دورة BASILLIO من السجل الدائم (بعد restart أيضًا)."""
    from app.delegation_ledger import load_run

    rows = await asyncio.to_thread(load_run, run_id, "", 200)
    return {"run_id": run_id, "count": len(rows), "delegations": rows}


@app.get("/v1/capabilities/audit")
async def capability_audit_endpoint(limit: int = 50, _: None = Depends(require_owner_access)):
    """Owner-only: append-only audit trail for capability and inventory ownership decisions."""
    limit = max(1, min(int(limit or 50), 2000))
    from app import capability_review

    records = capability_review.audit_records(limit)
    return {"count": len(records), "records": records}


@app.get("/v1/inventory/review")
async def inventory_review_endpoint(
    items: int = 0,
    limit: int = 0,
    offset: int = 0,
    _: None = Depends(require_owner_access),
):
    """Owner-only: unified inventory of every capability tied to an agent."""
    inventory = await asyncio.to_thread(skill_inventory.build_inventory)
    rows = inventory["items"]
    start = max(0, int(offset or 0))
    if limit and limit > 0:
        rows = rows[start : start + limit]
    else:
        rows = rows[start:]
    return {
        "generated_at": inventory["generated_at"],
        "total": inventory["total"],
        "counts": inventory["counts"],
        "agents": inventory["agents"],
        "returned": len(rows),
        "items": rows if items else [],
    }


@app.post("/v1/inventory/{seq}/assign")
async def inventory_assign_endpoint(
    seq: int,
    data: dict,
    _: None = Depends(require_owner_access),
):
    """Owner choice of the most suitable agent for one capability (ownership only)."""
    result = await asyncio.to_thread(
        skill_inventory.assign,
        seq,
        str(data.get("agent") or ""),
        version=str(data.get("version") or ""),
        channel=str(data.get("channel") or "telegram"),
    )
    status = result.get("status")
    if status == "invalid_agent":
        raise HTTPException(status_code=400, detail="unknown agent")
    if status == "not_found":
        raise HTTPException(status_code=404, detail="inventory item not found")
    if status in {"stale", "immutable", "failed", "already_owner"}:
        return JSONResponse(status_code=409, content=result)
    return result


@app.post("/v1/identity/telegram/link")
async def confirm_telegram_link_endpoint(
    data: TelegramLinkConfirmRequest,
    _: None = Depends(require_owner_access),
):
    """Confirm a one-time link code on behalf of the allowlisted owner bot.

    The Telegram adapter passes the owner's user ID only after the bot itself
    verified the sender; ownership additionally requires the account email to
    match the configured owner email and the Telegram ID to match the
    configured owner Telegram ID.
    """
    settings = get_settings()
    if not settings.owner_web_email or not settings.telegram_owner_id:
        raise HTTPException(
            status_code=503,
            detail="Owner identity allowlist is not configured (owner_web_email / telegram_owner_id).",
        )
    try:
        account = await identity.confirm_telegram_link(
            _identity_database_url(settings),
            data.code,
            data.telegram_user_id,
            data.telegram_username,
            settings.owner_web_email,
            settings.telegram_owner_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Identity linking failed; inspect service logs.") from exc
    return {
        "status": "linked",
        "account_email_masked": _mask_email(account.email),
        "role": account.role,
        "telegram_user_id": account.telegram_user_id,
    }


@app.post("/v1/identity/accounts")
async def create_diva_account_endpoint(
    data: CreateAccountRequest,
    _: None = Depends(require_owner_access),
):
    """Owner creates a family (DIVA) web account. Owner role is never created here."""
    settings = get_settings()
    try:
        account = await identity.create_account(
            _identity_database_url(settings), data.email, data.password, data.role
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Account creation failed; inspect service logs.") from exc
    return {
        "status": "created",
        "account_email_masked": _mask_email(account.email),
        "role": account.role,
    }


@app.get("/v1/identity/accounts")
async def list_accounts_endpoint(_: None = Depends(require_owner_access)):
    settings = get_settings()
    rows = await identity.list_accounts(_identity_database_url(settings))
    return {
        "count": len(rows),
        "accounts": [
            {
                "email_masked": _mask_email(row["email"]),
                "role": row["role"],
                "telegram_linked": row["telegram_user_id"] is not None,
                "disabled": row["disabled"],
            }
            for row in rows
        ],
    }


@app.get("/v1/identity/fetch/requests")
async def list_fetch_requests_endpoint(_: None = Depends(require_owner_access)):
    settings = get_settings()
    try:
        requests = await identity.list_pending_fetch_requests(_identity_database_url(settings))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Fetch request listing failed.") from exc
    return {"count": len(requests), "requests": requests}


@app.post("/v1/identity/fetch/decide")
async def decide_fetch_request_endpoint(
    data: FetchDecisionRequest,
    _: None = Depends(require_owner_access),
):
    settings = get_settings()
    try:
        updated = await identity.decide_fetch_request(
            _identity_database_url(settings), data.request_id, data.approved
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Fetch decision failed; inspect service logs.") from exc
    if not updated:
        raise HTTPException(status_code=404, detail="لم يتوجد طلب معلق بهذا الرقم.")
    return {"status": "approved" if data.approved else "rejected", "request_id": data.request_id}


def _mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    if not domain:
        return "***"
    shown = local[:2] if len(local) <= 2 else local[:3]
    return f"{shown}***@{domain}"


# --------------------------------------------------------------------------
# NIRO: platform R&D specialist. Read-only by design; token-granted identity.
# --------------------------------------------------------------------------

@app.post("/v1/niro/run", response_model=AgentResponse)
async def run_niro_agent(
    data: AgentRequest, request: Request,
    principal: AgentPrincipal = Depends(require_agent_access),
):
    if principal.assistant != "niro":
        raise HTTPException(status_code=403, detail="هذه النهاية لوكيل NIRO فقط.")
    factory: AgentFactory = request.app.state.factory
    settings = get_settings()
    memory_context = await load_memory(settings, "basil", data.message, assistant="niro")
    try:
        output = await factory.run_niro(data.message, memory_context)
    except Exception as exc:
        raise HTTPException(status_code=502, detail="NIRO execution failed; inspect service logs.") from exc
    await persist_memory_background(
        settings, "basil", "niro_research", "niro", data.message, output.answer,
        provider=output.provider, agent_id="niro", thread_id=data.thread_id,
    )
    return AgentResponse(
        status="completed",
        thread_id=data.thread_id or f"niro:{principal.user_id}:{uuid4()}",
        domain="general",
        answer=output.answer,
        proposed_actions=output.proposed_actions,
        requires_approval=False,
        approval_reason="",
        provider=output.provider,
        persistence=request.app.state.persistence,
        memory_loaded=bool(memory_context),
        memory_sent_to_model=bool(memory_context),
    )

