# ADR-010: Agent orchestration and model/tool integration

- **Status:** Accepted; first implementation running, production tool access deferred
- **Date:** 2026-11-15

## Context

BIXOHEROAI already has a FastAPI AI Gateway, Memory Engine, Knowledge Engine, a shared database layer, Ollama, n8n, and PostgreSQL. `core/agent-orchestrator/` existed but contained no implementation. Adding several competing agent frameworks would duplicate routing, memory, tool execution, and approval logic.

## Framework comparison

| Framework | Strong capabilities | Trade-off for BIXOHEROAI | Decision |
|---|---|---|---|
| LangGraph | Explicit state graphs, durable checkpoints, resumable execution, conditional routing, human-in-the-loop interrupts | Lower-level; requires us to define agent roles and policy | **Use as orchestration layer** |
| PydanticAI | Typed agent interfaces, provider/model abstraction, validation, MCP toolsets, evals | Not the sole workflow state store for the full assistant lifecycle | **Use inside graph nodes for specialist agents** |
| Microsoft Agent Framework | Sequential/concurrent/handoff/group-chat workflows, checkpointing, human approval, OpenTelemetry, multi-provider | Adds a second orchestration model alongside LangGraph | Reference patterns; do not install alongside LangGraph |
| OpenAI Agents SDK | Tools, handoffs, guardrails, sessions, tracing, sandbox agents | Would duplicate routing/session/tool abstractions already provided by the selected stack | Keep as an alternative, not a runtime dependency |
| CrewAI | High-level role-based Crews and event-driven Flows | Less control over the existing layered architecture; another orchestration layer | Do not add in phase one |
| AutoGen | Historical multi-agent patterns | Repository is archived and no longer maintained | Do not use |
| MCP Python SDK | Standard tool/resource/prompt protocol across model and host vendors | MCP is a tool interface, not an agent orchestrator | Use as the tool interoperability boundary |

## Decision

1. **LangGraph** owns task state, routing, durable checkpoints, and approval boundaries.
2. **PydanticAI** owns specialist-agent execution, model-provider selection, and MCP tool integration. The current local agent returns concise text which is normalized into the API's typed `AgentOutput`; strict model-generated JSON is deferred until it passes model-specific evaluations.
3. **MCP** is the standard boundary for external tools. MCP servers are configured explicitly; no unrestricted shell or file-writing tool is enabled by default.
4. Existing Memory Engine remains the long-term memory source. LangGraph checkpoints store execution state, not a second copy of user memory.
5. PostgreSQL is the durable checkpoint backend. In-memory checkpointing is development-only.
6. Ollama/Qwen3 8B is the default local model. A cloud-compatible provider is optional and requires explicit environment configuration; no key is stored in source code.
7. n8n remains the workflow/integration executor. The agent may propose a workflow call, but publishing, sending, deleting, trading, or spending requires a separate approval step.

## Current implementation

- The first graph uses a deterministic keyword router. This avoids spending a second slow local-model call merely to classify a request.
- Specialist agents use PydanticAI with the configured Ollama model, concise text output, and thinking disabled for Qwen3.
- The API exposes `GET /health` and `POST /v1/agent/run`.
- Optional memory context is read from the existing Memory Engine; failure to reach it does not block a request.
- PostgreSQL database `bixoheroai_orchestrator` stores LangGraph checkpoints.
- MCP configuration is currently empty. No external actions are enabled.

## Model and hardware trade-offs

The current desktop has a 4-core i3 CPU, 16 GB RAM, and no GPU. A short local Qwen3 8B request took approximately 48–85 seconds in the first smoke tests. It is useful for private/offline tasks but too slow for a responsive general-purpose assistant.

- Keep Qwen3 8B for local/private requests.
- Use an OpenAI-compatible cloud endpoint for coding, long research, and time-sensitive work once the user supplies a key and approves its cost.
- Do not install larger local models on this hardware without a memory/performance test.
- The model router supports the cloud provider via `BIXOHEROAI_MODEL_PROVIDER=openai-compatible`, `BIXOHEROAI_CLOUD_MODEL`, `BIXOHEROAI_CLOUD_BASE_URL`, and `BIXOHEROAI_CLOUD_API_KEY`.

## Safety boundary

MCP servers are not connected until permissions and approval handling are implemented. The first phase can classify, plan, retrieve optional memory, and generate proposed actions. It does not expose arbitrary shell access, unrestricted filesystem writes, publishing, messaging, or financial execution. Trading and other irreversible actions are always marked for human approval.

## Consequences

- One graph orchestrator avoids framework overlap.
- PydanticAI keeps specialist agents independent of a single model vendor.
- MCP avoids tying tools to one model vendor.
- Postgres checkpoints allow tasks to resume after restarts.
- Full autonomous side effects are intentionally deferred until audit logs, allowlists, and per-tool approvals are implemented.

## References

- https://github.com/langchain-ai/langgraph
- https://github.com/pydantic/pydantic-ai
- https://github.com/microsoft/agent-framework
- https://github.com/openai/openai-agents-python
- https://github.com/crewAIInc/crewAI
- https://github.com/microsoft/autogen
- https://github.com/modelcontextprotocol/python-sdk
