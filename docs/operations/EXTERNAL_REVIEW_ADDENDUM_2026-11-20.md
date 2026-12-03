# External Quality Review Addendum — 2026-11-20

## Verified decisions and current state

### FINO vs project_accounting
- `apps/fino/` is the active accounting/POS product: FastAPI, PostgreSQL, React/TypeScript, double-entry accounting, inventory, invoices, POS, payments, reporting, RBAC, audit logging and migrations.
- FINO PostgreSQL container is running and healthy; `http://127.0.0.1:8001/health` returned HTTP 200.
- FINO backend test suite: **65 passed**.
- `core/agent-orchestrator/app/project_accounting.py` is a generic sandbox toolkit for creating/testing accounting projects. It provisions project-local databases, installs `bixo_accounting`, runs audits and migrations. It is not the FINO application and must not be treated as FINO's runtime connector.
- FINO is the current consolidation target. Legacy POS projects should be treated as feature/reference sources, not merged wholesale.

### POS candidate comparison
- FINO has a dedicated backend/frontend, accounting services, API routers and a 65-test backend suite.
- `POS react & fastapi` has a backend/frontend but historically lacks double-entry accounting and has unresolved security/production-source concerns.
- `POS Projects/pos` contains multiple generations (Flask legacy, FastAPI scaffold/backend, SQLite/Tkinter accounting) and many uncommitted/untracked files.
- `POS-Lovable` is a frontend-only reference; useful UI patterns may be selectively ported after license and RTL/accessibility review.
- No local POS project was deleted or moved during this review. Archive verification must precede removal.

### Model/provider routing
- Live orchestrator environment: Gemini `gemini-3.5-flash-lite` is the Google primary; it is a cloud model, not a local model.
- OpenAI API is disabled in the running service and free-quota confirmation is false. Keep it excluded from every provider chain.
- TokenHarbor is enabled; its `/models` endpoint returned HTTP 200 and exposed the configured DeepSeek V4.1 Flash and MiMo free model IDs.
- OpenRouter is enabled; its `/models` endpoint returned HTTP 200 and exposed the configured coding/research model IDs.
- These are remote model gateways, not local model runtimes.
- OpenCode v2.3.0 is installed and configured with TokenHarbor DeepSeek V4.1 Flash as its default coding model, plus an Ollama provider. OpenCode is a coding-agent runtime, not a model.
- Ollama inventory includes `gemma4:e2b-bixo` (general local), `qwen2.5-coder:3b` (local coding), `qwen3:4b` (general fallback), `qwen3-embedding:0.6b` (embeddings), and `qwen2.5vl:3b` (vision).
- Current orchestrator routing still prioritizes Gemini for NIRO/general and coding; the coding fallback list does not include `qwen2.5-coder:3b`. OpenCode's local model list contains a stale `Qwen3-Coder:latest` entry that does not match the installed Ollama inventory. Fix required.
- Current NIRO routing therefore does not yet meet the owner's requirement to use TokenHarbor/OpenCode rather than a limited Gemini route.

### Agent architecture
- BASILLIO control-plane foundation exists in the current FastAPI/LangGraph orchestrator, with owner-protected endpoints and deterministic routing.
- The registry currently contains BASILLIO, BIXO, DIVA, NIRO, TIRO, SIRA and WAVICA. This is not yet a complete parallel multi-agent control plane; durable task orchestration, dependency handling, parallel delegation, centralized audit and full approval lifecycle remain incomplete.
- NIRO's current gap-submission tool sends tasks directly to BIXO. The requested NIRO -> BASILLIO triage -> BIXO execution -> BASILLIO review -> NIRO read-only verification lifecycle is not implemented.
- No VIRA runtime/registry entry exists. VIRA appears in FINO's security review history and test names only; it is not yet an active security agent.

### SIRA
- SIRA has GitHub repository discovery and Hugging Face Hub API discovery.
- Current ingestion does not yet demonstrate comprehensive deep reading of README files, Model Cards, official documentation and bounded source files across coding, AI, automation and multi-agent frameworks.
- The source catalog must be expanded and retrieval evaluated; no automatic execution of external code or weight downloads.

### TIRO
- Local `/home/basil/TradingAgents` repository is present on `feat/egx-data-foundation`.
- Use it as a research/architecture base only after license, dependency and data-source review. Keep TIRO paper-only; no live broker execution.

## Work queue
The existing seven GPT-6 audit tasks remain assigned to BIXO (IDs 2–8). Nine new owner-requested tasks were recorded as BASILLIO intake (IDs 9–17):
9. Separate FINO from generic project_accounting sandbox.
10. Consolidate POS projects into FINO and archive/remove duplicates safely.
11. Adopt TradingAgents patterns as TIRO foundation.
12. Complete BASILLIO multi-agent control plane.
13. Implement NIRO -> BASILLIO -> BIXO handoff.
14. Create VIRA security specialist.
15. Re-route models by agent/domain; keep OpenAI API disabled.
16. Expand SIRA official source coverage and deep ingestion.
17. Prepare clean FINO GitHub release in a new repository after VIRA approval.

All nine new tasks are currently assigned to BASILLIO because the triage/forwarding stage is not yet implemented. They have not been executed by BIXO.

## Safety / actions not taken
- No POS project directories were deleted.
- No production containers or databases were changed.
- No GitHub repository was overwritten, pushed to, made public or deleted.
- No API keys or secret values were printed or copied into this report.
- No model routing configuration was changed.
- OpenAI API remains disabled.
