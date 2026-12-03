# BIXO Hero AI — Master Specification

**Official name:** BIXO Hero AI
**Short name:** BIXO
**Version:** 1.0 — Baseline
**Baseline date:** 2026-11-17
**Owner:** System owner
**Status:** Living specification; implementation status must be backed by dated tests or runtime evidence.

> Naming rule: use **BIXO Hero AI** as the full product name and **BIXO** as the short name. No alternate product name is approved. The existing repository path, Python package names, database names, and systemd unit identifiers containing `BIXOHEROAI` remain unchanged until a separate, reviewed migration is approved.

## 1. Product definition

BIXO Hero AI is a personal, multi-domain AI assistant and orchestration platform. It coordinates specialized agents, knowledge, tools, projects, and existing business applications. It is not only a trading system and not merely a conversational chatbot.

The system owner is the final decision-maker. **BASILLIO is the top-level multi-agent supervisor and control plane. BIXO remains the primary male, owner-facing assistant with its existing owner permissions and capabilities unchanged. DIVA remains the subordinate female assistant for authenticated secondary users with its existing narrower permissions and memory isolation unchanged. NIRO is the existing active read-only intelligence/evolution specialist; SIRA, WAVICA, VIRA, TIRO, and FINO are registered specialist identities with assigned domains; FINO owns accounting.** BASILLIO coordinates task intake, planning, delegation, progress, and result consolidation but does not acquire or elevate the data/tool authority of its workers. DIVA serves authorized secondary users through its existing narrower interface. The owner may address either BIXO or DIVA; authorized secondary users normally address DIVA. DIVA may use only explicitly approved shared capabilities and must not inherit Basil's owner authority or private data. Every person's role and data scope must be derived from server-verified identity, never from a display name, voice, prompt, or client-supplied role field.

## 2. Initial responsibility domains

- AI systems, agent workflows, automation, programming, software creation and maintenance.
- Marketing, sales, e-commerce, content creation, graphic design, image generation and editing.
- Project and business management, analytics, accounting, and accounting software.
- Egyptian and international market research, equity analysis, and trading-risk analysis.
- Controlled use of files, applications, browsers, operating-system diagnostics, and daily reporting.

Trading is one application domain inside BIXO. Analysis must not silently become trade execution. External communication, publishing, financial transactions, destructive file operations, and other irreversible actions require explicit authorization and approval.

## 3. Architectural baseline

| Concern | Selected responsibility |
|---|---|
| API/runtime entry point | Existing FastAPI Agent Orchestrator |
| Multi-agent supervision and registry | BASILLIO control plane (`app/agent_registry.py`, `/v1/basillio/*`) |
| Workflow state and multi-step coordination | LangGraph |
| Model invocation, typed tools, structured outputs | Pydantic AI |
| Agent definitions and team/tool registry | Agno adapter, only after integration is implemented and tested |
| Durable memory and checkpoints | PostgreSQL + pgvector |
| Embeddings | Local Ollama embedding model, subject to measured device capacity |
| Identity and authorization | Server-side BIXO policy layer, independent of model decisions |
| User channel currently present | Owner-restricted Telegram adapter |
| Optional cloud inference | Gemini primary/fallback, plus OpenRouter free-tier routing when explicitly enabled |
| Local generation | Ollama local models, with Gemma 4 E2B then Qwen3 1.7B as bounded fallback candidates |
| Model selection | Cost-aware provider chain; OpenRouter free candidates are preferred when enabled; no paid OpenRouter model IDs in the automatic chain |

Agno 3.2.0 is installed in the service environment but is **not yet connected to the production request path**. LangGraph and Pydantic AI currently perform the live orchestration and model-agent work. Do not claim Agno AgentOS or registry features are active until an adapter and acceptance tests exist.

Do not reproduce the old five-microservice proposal (separate security, task orchestration, AI gateway, knowledge engine, and Traefik stack) merely because it appears in the earlier `basil-ai-platform-architecture.md` draft. The existing implementation is already more advanced in some areas and materially different. Add a new service, queue, database, or framework only when a measured requirement justifies its operational cost.

## 4. Verified implementation snapshot — 2026-11-17

The following facts were checked on the connected Fedora device during this review:

- Repository: `/home/basil/BIXOHEROAI`; active Git branch: `feat/phase-1-shared-database`.
- Agent Orchestrator listens on `127.0.0.1:8034`; `GET /health` returned `status=ok` and `persistence=postgres`.
- User services `bixoheroai-agent-orchestrator.service` and `bixoheroai-telegram.service` were active at the time of inspection.
- Telegram adapter is configured for the owner allowlist and routes through the same Agent Orchestrator model chain. Service activity and a healthy orchestrator do **not** prove a fresh end-to-end Telegram turn; recent logs contain earlier HTTP 502 and timeout errors.
- PostgreSQL/pgvector is used for durable memory and LangGraph checkpointing. The current-state notes identify the `bixo_memories` table.
- Gemini 3.5 Flash-Lite is the configured primary cloud provider for the running orchestrator. Telegram forwards to this same orchestrator and therefore shares its model-routing chain.
- OpenRouter is configured as enabled in its environment file, but no API key is present, so the router safely skips it until a key is added. The router has now been updated so that, once enabled with a key, only free-tier OpenRouter model IDs are considered and those candidates are preferred first, followed by local Ollama fallbacks, with the configured cloud primary last. OpenRouter is a cloud gateway, not a local model.
- Ollama has gemma4:e2b-bixo and qwen3:1.7b available locally. The orchestrator model chain has been updated to try these as local fallbacks after the configured cloud/OpenRouter candidates (or after the local primary when Ollama is selected).
- Retrieved private memory forwarding to OpenRouter remains disabled by default; the user's current message is still transmitted when an OpenRouter model is selected.
- Ollama also lists minimax-m2.5:cloud and kimi-k2.6:cloud; these are cloud-backed Ollama aliases, not local weights, and are not part of the current automatic routing chain. No Claude provider is configured in the active orchestrator.
- Read-only device tools exist for listing workspace files, reading bounded non-secret text files, and running a fixed set of diagnostics. Arbitrary shell execution and general file write/delete are not enabled through these tools.
- DIVA adapter code exists. A live audit found its user service enabled/running despite the intended disabled state; it was stopped and disabled on 2026-11-17. It remains blocked until a separate server-side identity credential, per-user memory isolation, and tool authorization are implemented and negatively tested.
- ChatGPT conversations are not automatically accessible to BIXO. A secure conversation-import/bridge capability is required to ingest exported conversations into bixo_memories with source provenance, per-conversation IDs, deduplication, and owner-only scope. Automatic live synchronization is not yet implemented.

### Test evidence and security hardening — 2026-11-17

- Correct project-wide test invocation uses the dedicated orchestrator virtual environment and both repository/orchestrator import roots:
  `PYTHONPATH=/home/basil/BIXOHEROAI:/home/basil/BIXOHEROAI/core/agent-orchestrator /home/basil/.local/share/bixoheroai/venv/bin/python -m pytest /home/basil/BIXOHEROAI/tests -q`.
- Baseline before owner-token hardening: **68 passed, 13 warnings**.
- After owner-token hardening, identity-payload rejection, and cloud-memory policy tests: **74 passed, 13 warnings**.
- The API now requires the dedicated `X-BIXOHEROAI-Owner-Token` for owner operations. The token is stored outside Git in `~/.config/bixoheroai/owner-api.env` with mode 0600 and loaded only by the orchestrator and owner Telegram adapter.
- `AgentRequest` and `MemoryWriteRequest` reject extra fields; clients can no longer choose `user_id` or `assistant`. The API fixes agent identity to owner/BIXO and memory writes to the owner's scope.
- The old shared internal token is no longer accepted by owner endpoints. DIVA remains disabled and must receive a separate constrained server-side identity design before any reactivation.
- PostgreSQL currently has six `bixo_memories` rows and no HNSW/IVFFlat vector index. The 4096-dimensional embedding therefore has no current ANN-index dimension-limit failure; revisit index strategy before memory volume grows.
- DIVA's user service was found enabled/running contrary to the intended policy, then stopped and disabled. Verified state after containment: `inactive` / `disabled`.
- Retrieved private memory is now excluded from all cloud-provider prompts by default through `BIXOHEROAI_CLOUD_INCLUDE_MEMORY=false`; OpenRouter/Groq/Cloudflare retain their separate `BIXOHEROAI_OPENROUTER_INCLUDE_MEMORY=false` gate. The current user message is still transmitted to the selected cloud provider. Full sensitive-message classification/local-only routing remains a policy and implementation gap.

## 5. Security and privacy invariants

1. Every request must resolve to a server-verified principal, role, and data owner.
2. Never trust `user_id`, `requester_role`, persona, or permission claims supplied by a client or model.
3. Memory retrieval must apply owner/scope filters before content reaches the agent.
4. Shared memory must be explicitly curated; private conversations, customer records, accounting data, and portfolios are not shared by default.
5. BASILLIO is the top-level multi-agent supervisor. BIXO retains its existing owner-facing authority; DIVA retains its existing authenticated secondary-user authority and may never inherit Basil's owner scope. NIRO remains active only in its existing read-only `niro` domain; SIRA, WAVICA, VIRA, TIRO, and FINO have registered specialist identities and domains; tool access remains limited to explicitly configured integrations.
6. Read, write, execute, delete, publish, and transact are separate capabilities.
7. External or irreversible actions require a policy check, explicit approval, audit record, and a recovery path.
8. Never expose secrets in logs, prompts, repository files, or generated reports.
9. Do not disable SELinux or weaken operating-system protections to work around service errors.
10. A model's plan or statement that an action succeeded is not proof of execution; verify the result independently.

## 6. Capabilities not yet to be advertised as complete

- General desktop control with unrestricted mouse/keyboard access.
- Arbitrary terminal execution, file modification, or deletion.
- Fully secured multi-user identity and memory isolation for DIVA and secondary users.
- Verified end-to-end Telegram conversation after the latest authentication changes.
- Model-driven BASILLIO planning, parallel worker execution, and specialist-to-specialist messaging; current routing is deterministic.
- Production Agno registry/AgentOS integration.
- Complete document ingestion with embeddings, provenance, access control, and semantic retrieval.
- Voice input/output, WhatsApp, Discord, and social-platform publishing.
- Automated daily briefing scheduled and delivered by BIXO.
- Full POS/ERP/CRM integration and automated accounting workflows.
- Live EGX data coverage and trading execution. No automatic trading is permitted.

## 7. Delivery order

1. Bind API requests to trusted server-side identity and roles.
2. Enforce owner/scope isolation for memory reads and writes; add cross-user access-denial tests.
3. Run a fresh owner Telegram end-to-end test and verify timeout/error handling.
4. Fix stale test imports and establish one documented test command using the correct environment.
5. Implement a secure ChatGPT conversation import bridge with provenance, idempotent ingestion, retention controls, and owner-only scope; automatic synchronization must wait for a supported authorized integration.
6. Evaluate and integrate Agno only where it adds measurable value without duplicating LangGraph/Pydantic AI responsibilities.
7. Secure the knowledge ingestion pipeline before importing private business files or customer records.
8. Add write-capable tools behind narrow allowlists, previews, approvals, audit logs, and rollback.
9. Build specialist workflows on top of existing services, then add reporting, voice, and additional channels.
10. Integrate existing trading and POS projects rather than replacing them before an audit.

## 8. Definition of done

A capability is complete only when its implementation exists in the active runtime, the intended service is running, a real request has been tested, authorization and failure cases have been exercised, tests pass in the documented environment, logs avoid secrets, and the result is recorded in the current-state and daily logs. Otherwise label it planned, partial, experimental, or blocked.

## 9. Source documents

- `.project/memory/BIXO_VISION_FINAL_AR.md` — approved product vision.
- `.project/memory/architecture/ARCHITECTURE_SUMMARY.md` — architecture responsibilities and current integration boundaries.
- `.project/memory/current-state/CURRENT_STATE.md` — dated runtime evidence and known issues.
- `.project/memory/roadmap/ROADMAP.md` — delivery sequence.
- `.project/memory/architecture/BIXO_DIVA_AUTHORITY_MODEL_AR.md` — identity and authority model.
- `.project/memory/KNOWLEDGE_SOURCES.md` — technical references and provenance.

This specification is the current product/architecture baseline. Update it through reviewed changes; do not silently overwrite verified history or claim planned capabilities are implemented.


## 10. Conversation continuity across ChatGPT and BIXO

BIXO must maintain continuity across conversations held in its own channels and conversations the owner explicitly imports from ChatGPT. The long-term target is a controlled bridge that:

- accepts an owner-authorized ChatGPT data export or supported conversation payload through the owner-token-authenticated POST /v1/conversations/import endpoint;
- preserves conversation ID, message order, timestamps, role, source, and import time;
- stores searchable conversation chunks in bixo_memories with memory_type=conversation;
- uses stable source IDs for idempotent imports and prevents duplicate ingestion;
- applies owner-only access and never exposes the owner's private conversations to DIVA or other users;
- supports selective import, deletion/retention policy, and audit logs.

The current graph already saves sufficiently long BIXO/Telegram turns to PostgreSQL. The owner-token-authenticated import endpoint with a fixed owner scope now accepts prepared ChatGPT conversation payloads and stores chunked, deduplicated records in bixo_memories. A dry-run-first script now parses the official ChatGPT export ZIP or conversations.json and can submit text-only conversations to the import endpoint after explicit --execute. Automatic live synchronization and non-text attachment ingestion are not implemented. A connected database alone does not grant BIXO access to ChatGPT account history.


## 11. BASILLIO multi-agent supervisor — implementation snapshot 2026-11-18

- BASILLIO is the top-level supervisor/control plane above the nine registered agents: BIXO, DIVA, NIRO, TIRO, SIRA, WAVICA, VIRA, and FINO. It is implemented inside the existing FastAPI/LangGraph modular monolith.
- Registry: core/agent-orchestrator/app/agent_registry.py. Six identities are returned by owner-only GET /v1/basillio/agents.
- Owner-only POST /v1/basillio/run accepts the owner task, classifies/uses the domain, routes NIRO's existing niro domain to NIRO and all other owner domains to BIXO, and returns a request ID plus the delegated agent result. Owner Telegram and owner web chat use this endpoint; DIVA Telegram and web accounts continue to use /v1/agent/run with DIVA's separate signed identity.
- BIXO and DIVA existing authentication, identity, memory, and action-permission paths were not changed. DIVA remains a secondary-user interface and is never selected as an owner-task fallback. Its Telegram service was observed active/enabled during this review and was not modified.
- NIRO's pre-existing owner-authenticated, read-only Intelligence & Evolution role and read-only tool allowlist were preserved. SIRA and WAVICA are registered only; they have no domains, tools, memory scope, or execution credentials.
- Verification after owner-channel integration: 224 tests passed, 13 warnings; compileall and git diff --check passed. Live orchestrator health returned ok/postgres. Authenticated registry GET returned 200; unauthenticated registry GET and run POST returned 401. A model-backed authenticated POST was not executed.
- Owner Telegram and owner web chat now enter through BASILLIO. DIVA Telegram and DIVA web continue through the existing DIVA-authenticated /v1/agent/run path. Production orchestrator, owner Telegram, and web-chat systemd units were restarted and are active.
- Correction to the 2026-11-17 historical snapshot: on 2026-11-18 the current DIVA Telegram service was observed active/enabled and was left unchanged. Do not rely on the older stopped/disabled state as current.
- Limitation: current routing is deterministic. BASILLIO does not yet perform model-driven task decomposition, parallel delegation, agent-to-agent messaging, or a shared task board. These require owner-defined specialist roles and later acceptance tests.
