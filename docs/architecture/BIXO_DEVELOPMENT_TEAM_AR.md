# BIXO Development Team — Architecture and Audit

**Date:** 2026-11-18
**Status:** Implemented in the working tree; service activation and live model-driven end-to-end verification are pending.

## 1. Architectural decision

- Keep the existing FastAPI + LangGraph + Pydantic AI central orchestrator unchanged in responsibility.
- Do not create a second brain, replace the existing memory system, or introduce another orchestration framework.
- The existing domain agents are reused. A new development workflow coordinates them; it is not a new independent control plane.
- The coding specialist is the only role allowed to mutate project source, and only through BIXO's guarded patch/check tools.
- Research and Project Management are read-only support roles.

## 2. Development workflow

For owner requests routed to the coding domain, the workflow is:

1. **Project Manager — planning:** objective, scope, milestones, dependencies, acceptance criteria, risks, and tests.
2. **Research Agent — evidence:** inspect project guidance and relevant source using read-only tools; consult current official sources only when the task requires it; return facts, citations, version constraints, and uncertainty.
3. **Development Agent — implementation:** independently inspect the code and verify the support agents' claims; make the smallest valid patch using BIXO's guarded patch tool; run allowed checks; self-review.
4. **Project Manager — closeout:** classify DONE / PARTIAL / BLOCKED using only the implementation report and explicit test evidence.

The central graph remains the coordinator. The support agents do not call one another directly. If PM or Research fails, the workflow records the failure and can continue to the coding step; a coding failure is not hidden.

## 3. Tool and permission isolation

The previous implementation gave every domain agent the same MCP toolsets and local tools. This has been changed to explicit allowlists.

| Specialist | MCP toolsets | Local tools |
|---|---|---|
| General | news, web_research | read-only workspace/device diagnostics |
| Research | news, web_research | read-only workspace/device diagnostics |
| Development / Coding | web_research | read-only workspace + guarded patch/check + optional OpenCode bridge |
| Project Manager | none | read-only workspace/device diagnostics |
| Trading | news, Thndr (only when enabled) | none |
| Accounting / Sales / E-commerce / Analytics / Business Management | POS read-only | none |
| DIVA | none | none |

Unknown MCP servers are not granted by default. Thndr is assigned only to the trading domain; its OAuth status remains unverified. POS tools remain read-only. DIVA's existing isolation is unchanged.

OpenCode is optional, not a required runtime or default implementation path. Its end-to-end guarded patch flow must pass a fresh smoke test before it can be relied on.

## 4. Memory contract

The current PostgreSQL + pgvector memory remains the permanent memory system and is loaded in the normal graph path before agent execution. The measured snapshot during this audit contained 11 rows: 8 conversation records and 3 knowledge records. Retrieval currently selects up to 6 relevant records per request; it does not inject the entire database into every prompt.

The next memory iteration should add:
- structured facts and preferences with source, timestamp, confidence, and supersession;
- project/task/event memory with stable IDs and links to source conversations;
- verified correction lessons for coding tasks;
- consolidation and deduplication;
- explicit retention and deletion controls;
- evaluation of retrieval quality and cross-user isolation.

Do not equate saving raw conversation text with learning. Do not train model weights from one correction. Do not replace PostgreSQL with Redis.

## 5. Infrastructure review

### Redis
- Container `bixo-redis` is running on loopback port 6379 with authentication and AOF enabled.
- No Redis client dependency or application-level Redis usage was found in the active orchestrator source.
- Current status: installed but not integrated into BIXO request paths.
- Candidate future uses: transient task queue, locks/idempotency, progress events, rate limits, and ephemeral voice/session state.
- Do not use it as the durable memory store or add a queue framework until background execution/concurrency needs are measured.

### Object storage
- `bixo-object-storage` runs `pgsty/silo:latest`, an S3-compatible MinIO-derived server.
- S3 read-only verification succeeded; the existing bucket `bixo-assets` was listed successfully.
- The API and console are bound to loopback ports 9000 and 9001.
- `boto3` is available in the Python environment; the application does not yet reference S3 in active source.
- Candidate uses: uploaded source documents, generated deliverables, screenshots, audio artifacts, and versioned agent outputs. Keep metadata and access policy in PostgreSQL.
- Pin a tested Silo release before production use; keep independent backups and perform restore tests.

### Traefik and monitoring
- No Traefik service/container or Prometheus/Grafana/Loki/Alloy monitoring stack was found.
- Do not install Traefik merely for local loopback services. Revisit it when BIXO needs a domain, HTTPS ingress, or multiple externally reachable services.
- Start with service health endpoints, systemd journal, structured application logs, and failure alerts. Add Prometheus/Grafana and OpenTelemetry when there are concrete metrics and dashboards to support. Loki/Alloy can follow if log aggregation is actually needed.

## 6. Desktop control readiness

- Desktop session: KDE on Wayland.
- PipeWire, xdg-desktop-portal, KDE portal, libei, and AT-SPI packages are installed.
- The orchestrator process has Wayland, DBus, and XDG runtime environment variables.
- Playwright is installed and suitable for browser automation.
- Current BIXO device tools are still read-only: bounded project file listing/reading and a fixed set of diagnostics. No general mouse/keyboard/screenshot control is exposed to BIXO.
- Next implementation: browser automation first, then accessibility-tree inspection, then user-consented Wayland RemoteDesktop portal control using PipeWire/libei. Keep arbitrary root shell and unrestricted destructive actions disabled.

## 7. Voice readiness

- PipeWire and FFmpeg are installed; audio input devices are visible. The Razer headset microphone was muted during the audit; a built-in microphone source was also visible. No recording test was performed.
- `faster-whisper` is installed in the Python environment.
- No installed Python modules were detected for Piper TTS, Silero VAD, WebRTC VAD, or openWakeWord.
- A first voice path should preserve BIXO as the sole brain: microphone/WebRTC capture -> VAD/turn detection -> STT -> existing BIXO API and memory -> TTS -> audio playback.
- A later full-duplex path may use a Realtime/WebRTC or LiveKit transport, but tool authorization and memory remain server-side in BIXO.

## 8. Coding tools policy

Available tools are separate IDE/agent harnesses, not independent BIXO brains. Use one writer per working tree. Research and review can run read-only in parallel; implementation must be serialized or isolated in separate worktrees. Do not let Cursor, Kilo, OpenCode, Claude Code, DeepAI Code, or Roo Code concurrently edit the same files.

The shared project instructions and BIXO guarded patch/check path remain authoritative. Cloud model selection must be explicit about provider privacy, cost, quotas, and code disclosure.

## 9. Verification

- Baseline before this change: 95 tests passed.
- After the development-team workflow and tool-scope changes: **99 tests passed, 13 upstream LangSmith deprecation warnings**.
- Python compileall passed.
- Ruff import checks and checks excluding existing broad-exception lint findings passed.
- New development-team module and tests pass Ruff formatting checks.
- `git diff --check` passed.
- Backup before edits: `/home/basil/BIXO_BACKUPS/development-team-preflight-20261118-012214`.
- Runtime restart and live model-driven PM -> Research -> Coding -> PM smoke test remain pending; do not claim the new workflow is active until verified on the running service.


## Verification refinement — 2026-11-18 (local model and final test pass)
- Fixed local-provider detection for the primary Ollama model: the primary model ID is not prefixed with `ollama:`, so it was previously treated as cloud for timeout/thinking settings. The router now recognizes the configured primary Ollama model correctly.
- Coding agents now receive at least 4096 output tokens for both local and cloud models; the previous larger budget applied only to cloud coding providers.
- Added tests for primary Ollama detection and for graph-level routing through PM -> Research -> Coding -> PM.
- Final full test suite: **101 passed, 13 upstream LangSmith deprecation warnings**. Compileall, Ruff import checks, scoped Ruff lint, formatting checks for new/changed tests, and git diff --check passed.
- A local Qwen3 1.7B CLI smoke timed out after 60 seconds without loading a model or producing output. No local inference is considered verified; do not use the current local model as the Development Agent default. Use a cloud coding model only after an explicit spend/quota decision.
- The agent and web orchestrator services must be restarted once more to load this final local-provider fix; then verify 8034/8036 health.


## Network exposure note — 2026-11-18
- Rechecked listeners: BIXO orchestrators 8034/8036 and web chat 8035 are loopback-only. Redis 6379 and Silo 9000/9001 are loopback-only.
- Open WebUI 3000 is bound to 0.0.0.0 and IPv6 all interfaces. POS frontend 5173, backend 8000, and PostgreSQL 5433 are also bound to all interfaces.
- Earlier POS OpenAPI review found no declared authentication on customer/product/sales routes. Do not grant BIXO write access to POS or expose more tools until the deployment source mismatch, endpoint authentication, and intended network scope are resolved.
- Traefik is not the immediate fix by itself. Prefer firewall/loopback or a private VPN ingress; add a reverse proxy only after the exposure policy is defined.
