# Review Snapshot Status

- Snapshot date: 2026-12-03
- Repository: BasilElslesly/BIXOHEROAI
- Purpose: initial source publication for independent external review
- Branch: main
- This is a source snapshot, not a claim that the platform is production-ready or fully verified.

## Publication boundaries

Excluded intentionally: .project personal/project memory, .bixo-backups, backups (including database dumps), data, var, logs, .state, .bixo-lab, projects generated sandboxes, local env files, local virtual environments, node_modules, model weights, local service overrides, and runtime secrets.

## Verification state at publication preparation

- GitHub CLI authentication is available to Linux account basil through the OS keyring.
- The owner account has repo scope. workflow scope was not confirmed.
- A transient systemd --user process successfully ran gh auth status; the orchestrator runs under the same Linux user. This proves account-level CLI access in the user service environment, not that every BIXO agent has an authorized GitHub tool exposed.
- Live user services and machine-specific configuration are not represented by this source snapshot.
- No full test-suite result is claimed here.

## Reviewer cautions

- This publication is an independent source snapshot; excluded personal data and database backups are not part of its history.
- Architecture documents may be proposals, historical reports, or status snapshots. Verify dates and code before relying on them.
- Report missing evidence explicitly. Do not convert unknown status into a pass.

## Initial local validation (2026-12-03)

- Python compile check: passed for core/agent-orchestrator/app, apps/assistant, apps/fino/backend/app, apps/sira, shared, kernel, and services.
- Full pytest collection: blocked because openpyxl is missing from the available test environment (tests/unit/test_workspace_indexer.py).
- Retry excluding that collection blocker: 1,213 passed, 10 failed; pytest stopped at the configured maximum of 10 failures. The failures include stale source assertions, missing optional Hermes vendor source (excluded from this snapshot), and capability/skill inventory expectations. These are recorded as unresolved, not waived.
- The test suite emitted 17 warnings.
- git diff --check reports existing whitespace issues in imported/updated files; they are not automatically rewritten as part of publication.
- Secret-pattern scan found no production credential file or key. One match is in tests/unit/test_content_guard.py and is test fixture content; it must be inspected as a false positive by reviewers.

## Operational audit update (2026-12-03, follow-up)

- Live BIXO orchestrator health: status=ok, PostgreSQL persistence connected, authentication enforced, Content Guard active for 201/201 agents, ESTOP disabled. Five MCP servers are configured in lazy mode; ready here means executable/config readiness, not that each remote MCP session is currently connected.
- Telegram Otto 95: the running unit identifies as @auto95_bot; Telegram getMe succeeded, webhook is unset, pending update count is zero, owner allowlist matches the configured owner ID, and an outbound diagnostic message was accepted by Telegram. Inbound user-message processing still needs a live owner reply to prove the complete round trip. No Otto 94 service or token configuration was found in the inspected BIXO/systemd config directories.
- Current Telegram code accepts text and extracts TXT/MD/PDF/DOCX/CSV/XLSX documents. Images and audio are explicitly unsupported in its message handler today.
- Hermes-derived BIXO capabilities were re-run through scripts/verify_hermes_tooling.py: 11/11 checks passed, including session search, skill registry/creation, memory retrieval, task board, research circle, continuous worker, and vendor isolation. This verifies adopted BIXO capabilities; it does not prove that the complete standalone Hermes runtime is installed or delegated by BASILLIO.
- A dedicated Hermes Python 3.14 environment is being prepared from the vendored MIT project; its completion and hermes doctor/gateway tests remain pending.
- OpenRouter API key presence and /models catalog access were verified (436 models returned). A live openrouter/free chat completion returned HTTP 429, so actual inference availability is not yet proven and must be retried against specific free models/rate-limit status.
- llama CPU runtime installed successfully (build b12826, AVX2/FMA/F16C). Download of LiquidAI/LFM3-Omni-2B-GGUF:Q4_K_M and its multimodal projector is in progress; model inference and BIXO/Telegram integration are not yet verified.
- Current disk: 237 GB filesystem, 112 GB used, 123 GB available. /home/basil/BIXOHEROAI occupies 8.2 GB. Largest paths: models 2.9 GB, apps 1.5 GB, core 1.2 GB, .bixo-lab 1.0 GB, .venv 791 MB, vendor 426 MB. RAM: 16 GB total, approximately 5.9 GB available at the initial snapshot; CPU: Intel i3-9100, 4 cores. No additional disk is currently required.
- The active orchestrator service configuration sets Gemini 3.5 Flash Lite as primary, OpenRouter enabled, and Gemma 4 E2B as the configured Ollama model. Its fallback list currently references qwen3:8b,qwen3:1.7b, which do not match the installed model names observed in ollama list; this mismatch requires correction before claiming the complete fallback chain works.
- The currently installed Ollama models are qwen3.5:9b, qwen3-embedding:0.6b, and gemma4:e2b-bixo. The 9B model is not currently loaded in ollama ps; removing it would free disk space, not RAM/CPU while unloaded. It is retained pending evaluation because coding routing currently references it.

## Model routing change (2026-12-03)

- Updated owner/general conversation routing to: Gemini 3.5 Flash Lite -> OpenRouter free candidates -> configured local Ollama model(s). TokenHarbor is now excluded from general chat and reserved for the OpenCode/coding route, preserving the intended separation.
- Set OpenRouter free preference to true in the active user service override and provider environment file. The OpenRouter free-model daily quota is currently exhausted (HTTP 429); the route is configured but cannot be claimed live-available until quota resets or the account is funded.
- Corrected the active local fallback list to empty because the previous names qwen3:8b and qwen3:1.7b were not installed. Gemma 4 E2B remains the configured local conversation model. Qwen3.5 9B remains installed but is not loaded in memory.
- Targeted routing tests: 27 passed, 13 warnings.
- Orchestrator restarted successfully; health endpoint returned status=ok, auth=enforced, Content Guard active.

## Hermes sub-agent integration (2026-12-03)

- Installed Hermes Agent into a dedicated Python 3.14 venv outside the source tree. Hermes Doctor reports no active security advisories; it flags SQLite 3.51.2 WAL-reset risk, missing optional Telegram/Discord packages, and no local Chromium. No Hermes messaging platform is configured to avoid competing with Otto bots.
- Configured Gemini 3.5 Flash Lite as Hermes primary and OpenRouter as its fallback; the actual Gemini one-shot request succeeded. OpenRouter fallback is configured but currently rate-limited by the account's free-model daily cap.
- Added BASILLIO's delegate_to_hermes tool as a read-only independent review/research/architecture sub-agent. It invokes Hermes CLI with file/terminal/web/skills/memory/session-search toolsets under safe mode, bounded time and output, and secret redaction. BIXO remains the only implementation agent.
- Real Hermes CLI read-only repository inspection succeeded. A real BASILLIO bridge task completed an authentication review with evidence and unverified areas.
- Hermes bridge and BASILLIO registration tests: 13 passed.
