# BASILLIO — Multi-Agent Control Plane

**Status:** Nine agent identities are registered and active in the control-plane registry. Runtime capabilities and integrations remain domain-scoped and are not implied by registration alone.
**Owner:** Basil
**Runtime:** Existing FastAPI + LangGraph Agent Orchestrator on port 8034. No new service or framework.

## 1. Authority hierarchy

Basil (owner)
└── BASILLIO (top-level supervisor / control plane)
    ├── BIXO (existing owner-facing assistant; unchanged permissions)
    ├── DIVA (existing secondary-user assistant; unchanged permissions)
    ├── VIRA (application security and hardening)
    ├── NIRO (technical research and automation)
    ├── TIRO (markets and trading)
    ├── SIRA (research, evidence, learning, and knowledge)
    ├── FINO (accounting and financial operations)
    └── WAVICA (marketing, sales, e-commerce, and business growth)

BASILLIO receives owner requests, classifies the task, selects an eligible registered worker, tracks the delegated request, and returns the result. It does not become a new data owner or gain the worker's tools/permissions merely by supervising it.

## 2. Non-negotiable permission invariants

- BIXO retains its existing owner identity, owner memory scope, domain tools, and approval policy.
- DIVA retains its existing authenticated secondary-user identity, per-user memory scope, and restricted action policy. BASILLIO must never convert a DIVA request into a BIXO owner request.
- The existing /v1/agent/run identity resolution and /v1/agent/approve owner approval path remain unchanged.
- The new /v1/basillio/* endpoints are owner-token protected.
- BASILLIO delegates under the authenticated principal; delegation cannot elevate authority.
- NIRO is preserved as the already implemented owner-authenticated, read-only intelligence/evolution specialist on the `niro` domain. It may research and propose improvements but cannot modify production source, prompts, model assignments, permissions, databases, or services.
- All nine identities have assigned roles and shared owner memory scope in the registry. Tool availability remains explicitly scoped; FINO currently has an assigned accounting identity/domain but no production-ledger API tool integration.
- A registered name is not proof of a runnable agent.

## 3. Phase 1 implementation

- app/agent_registry.py contains nine registered identities: BASILLIO, BIXO, DIVA, NIRO, TIRO, SIRA, WAVICA, VIRA, FINO.
- GET /v1/basillio/agents returns the owner-only registry without secrets.
- POST /v1/basillio/run accepts an owner request, classifies or accepts its domain, resolves an eligible worker, creates a namespaced LangGraph thread, delegates under Basil/BIXO identity, and returns supervisor ID, worker ID, request ID, and the normal agent response.
- BASILLIO routes NIRO, VIRA, SIRA, TIRO, and FINO to their assigned technical research, security, knowledge, trading, and accounting domains. Marketing/sales/e-commerce route to WAVICA; coding routes to BIXO. DIVA remains a separate authenticated creative/secondary-user surface.
- Owner Telegram and owner web chat now enter through `/v1/basillio/run`; their response envelope is normalized for existing clients.
- DIVA Telegram and DIVA web accounts continue to call `/v1/agent/run` with their separate signed DIVA identity. Their memory/thread scope and restricted action policy remain unchanged.
- Existing BIXO and DIVA endpoints are not replaced or renamed.
- No microservices, Docker stack, new database, or agent framework was introduced.

## 4. API examples

List agents:

    GET /v1/basillio/agents
    X-BIXOHEROAI-Owner-Token: [owner credential]

Submit a task through BASILLIO:

    POST /v1/basillio/run
    X-BIXOHEROAI-Owner-Token: [owner credential]
    Content-Type: application/json

    {"message": "راجع خطة المشروع وحدد الخطوة التالية"}

The response identifies BASILLIO as supervisor and the actual delegated agent. The response identifies the registered specialist selected for the requested domain.

## 5. Activation contract for each future specialist

Before any specialist can receive real tasks, owner-approved configuration must define:

1. Purpose and responsibility boundaries.
2. Allowed task domains and explicit exclusions.
3. Identity/authentication model and whether it serves the owner or secondary users.
4. Memory scope (owner-private, user-private, project-shared, or no memory).
5. Tool allowlist and read/write/execute permissions.
6. Model/provider policy and cloud-data policy.
7. Human-approval requirements for external, destructive, financial, or irreversible actions.
8. Runtime adapter, timeout/retry/cancellation behavior, observability, and audit trail.
9. Unit, authorization-negative, integration, and acceptance tests.

Only after all items pass review should its status move from registered_unassigned to active and its domains be assigned. A future specialist must never inherit BIXO's authority by default.

## 6. Current limitations

This is the central control-plane foundation, not yet a fully autonomous parallel multi-agent team. Routing is deterministic: NIRO handles its existing `niro` domain, and BIXO handles coding and any owner domain without a more specific registered specialist. Model-driven decomposition, parallel delegation, specialist-to-specialist messaging, a shared task board, and independent specialist runtimes remain future capabilities that require defined responsibilities and acceptance tests.
