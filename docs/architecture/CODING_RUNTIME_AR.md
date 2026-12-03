# Coding Agent & Runtime Environment — BIXO Hero AI

Date: 2026-11-20

## Terminology

- **Coding Agent / Runtime Environment**: the execution and tool layer that discovers coding models, opens coding sessions, delegates plans or implementation, and returns diffs/tests/evidence.
- **Model**: the language model selected by a runtime/provider. TokenHarbor and OpenRouter are cloud gateways; Ollama is local.
- **IDE**: an editor such as VS Code or Cursor. An installed IDE is not automatically an orchestrator API.
- **OpenCode**: the primary coding-agent runtime currently connected to BIXO. It is not itself a model.

## Current access policy

| Agent | Model/runtime access | Write authority |
|---|---|---|
| BASILLIO | List OpenCode models; request read-only plans | No direct code implementation |
| BIXO | List models, request plans, delegate implementation through OpenCode | BIXO's guarded patch/MCP workspace only |
| NIRO | List models; request read-only technical plans | No direct code implementation |
| VIRA | List models; request read-only security review plans | Read-only; remediation is handed to BASILLIO then BIXO |

DIVA and business-facing agents do not receive backend coding tools by default.

## Provider order

### Coding orchestration chain
1. TokenHarbor coding models.
2. OpenRouter coding models.
3. Local Ollama `qwen2.5-coder:3b`.
4. Local general model and configured local fallbacks.
5. Other explicitly enabled non-OpenAI fallbacks, if configured.

Gemini is excluded from the coding chain. OpenAI API is excluded from every model chain by owner instruction, even if an environment flag is accidentally enabled.

### OpenCode execution runtime
- Default coding model: TokenHarbor `deepseek-v4.1-flash:free`.
- Alternate providers: OpenRouter free coding models and local Ollama models.
- The runtime copies only the configured TokenHarbor/OpenRouter credentials into an ephemeral process environment; it never writes them into project files.
- Paid models are not selectable through the default implementation tool without a separate owner-approved policy change.
- OpenCode server binds to loopback only and uses an ephemeral API password.

## IDE and external coding tools

- **VS Code**: installed and available for opening files/workspaces; this is an editor integration, not a headless coding runtime.
- **Cursor**: desktop launcher is present. It is not yet registered as an orchestrator backend/API adapter.
- **DeepAI Code**: desktop launcher is present. It is not yet registered as an orchestrator backend/API adapter.
- Additional tools can be connected through a provider/API/MCP adapter after checking auth scopes, write permissions, auditability, and isolation. Never treat an installed desktop app as an available API.

## Safe delegation flow

1. NIRO or VIRA identifies a coding/security task and can ask OpenCode for a read-only plan.
2. NIRO/VIRA submit evidence and acceptance criteria to BASILLIO.
3. BASILLIO triages and approves the work.
4. BIXO alone receives the implementation delegation tool.
5. OpenCode performs bounded implementation only through the guarded BIXO MCP patch tool.
6. BIXO runs tests and returns diff/evidence.
7. BASILLIO reviews; NIRO/VIRA independently verify within their read-only role.

## FINO Accounting naming

The generic accounting sandbox module is now named `app.fino_accounting` and its tools use the FINO Accounting prefix. It installs the internal `bixo_accounting` library into isolated BIXO projects. It is not the production `apps/fino` application and must never connect to FINO's production database.

## BIXO POS experiment

The selected experiment is `projects/pos-experiment` (moved from the former POS React + FastAPI project). It has:
- FastAPI backend with auth, products, customers, and sales routers.
- React/Vite frontend; production build completed successfully.
- Existing Git history and local changes preserved.
- No backend test suite discovered; BIXO should add tests before treating it as a verified implementation.

The other POS candidate was archived and removed from the active workspace:
- Archive: `/home/basil/Project Archives/POS-legacy-main-20261120.tar.gz`
- SHA-256: `d32776660ca01649cccd8029024f0ac1855ce8fa211760aecb4dee965c9894f6`
- Archive extraction and file-count comparison passed before removal.

## Verification status

- Model-router + orchestrator focused tests: 28 passed.
- POS React/Vite production build: passed.
- POS candidate backend: no tests collected (pytest exit 5); tests need to be added.
- Full BIXO test suite: rerun after the module rename; see current test report.


## POS experiment — initial OpenCode read-only inspection

The OpenCode plan-only smoke test succeeded against `projects/pos-experiment`. It identified concrete issues that make the project suitable only as an isolated BIXO experiment, not as a deployable application:
- `backend/main.py` defines FastAPI app objects twice; the active entrypoint needs to be clarified.
- CORS uses wildcard origins with credentials enabled; authentication enforcement across CRUD routes needs verification.
- Compose exposes backend/frontend/PostgreSQL ports on all interfaces; the source contains a static secret placeholder.
- Root contains cookies files, logs and SQLite databases. BIXO sandbox listing/search/read now hides cookie files, logs, database files and key/certificate suffixes; read access is denied for these names.
- Backend pytest currently collects no tests. Vite frontend build passes, but that does not establish backend correctness.

VIRA should review these findings read-only and submit severity/evidence/remediation to BASILLIO. BIXO must add backend auth/route tests and correct the architecture only after task approval. Do not deploy this experiment.


## Final verification — 2026-11-20

- Full BIXO test suite: **357 passed**, 13 third-party deprecation warnings, 0 failures.
- `compileall`: passed.
- `git diff --check`: passed.
- Agent Orchestrator restarted and `/health` returned `status=ok`, persistence PostgreSQL.
- OpenCode model discovery confirmed TokenHarbor DeepSeek V4.1 Flash Free, OpenRouter North Mini Code Free, and local Qwen2.5-Coder 3B are visible to the coding runtime.
- OpenCode read-only plan smoke test against `projects/pos-experiment`: passed.
- VIRA is now registered as an active specialist and security requests classify/route to VIRA. VIRA and NIRO receive OpenCode model discovery + read-only plan tools; only BIXO receives implementation delegation.
- FINO Accounting module imports and its sandbox tests pass. The old `project_accounting` module name has no active code references.
- OpenAI API is excluded from all model candidate chains; Gemini is not instantiated for coding-domain chains.

- Agent tool inspection: BASILLIO/general and VIRA expose `delegate_software_plan_to_opencode` + `list_opencode_models`, but not the implementation tool; BIXO/coding exposes all three. NIRO's independently built chain exposes the two read-only tools and no implementation tool.

- `POS-Lovable` was also a frontend-only prototype, not a complete POS. It was archived and removed from the active POS workspace: `/home/basil/Project Archives/POS-Lovable-20261120.tar.gz` (SHA-256 `a789a254dcd474d69cb3ce63c481a33aa6cb89a2d2cf129bd39dffddd0f3c2d3`). The only active POS experiment is now `projects/pos-experiment`.
