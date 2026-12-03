
# ADR-009: Layer Boundaries, Kernel Ports and Graded Autonomy

**Status**: Proposed
**Date**: 2026-11-08

## Context
The refactoring plan and AI_RULES disagree, and the planned assistant capabilities (voice, device control, video, publishing, email) need a clear home.
- Plan section 10.4 forbids `apps/`, `core/` and `services/` from importing `kernel/`. AI_RULES rules 1, 2 and 4 require services to depend on `kernel` interfaces.
- `shared/`, `infrastructure/` and `kernel/` overlap.
- The assistant will run tools with real side effects (files, shell, publishing, messages). There is no authentication, permission model or audit log yet.

## Decision
1. **Dependency rules** (first-party imports):

| Layer | May import | Notes |
|-------|-----------|-------|
| `kernel` | `kernel` | Standard library only. No third-party packages. |
| `infrastructure` | `kernel`, `infrastructure` | Adapters that implement kernel ports. |
| `shared` | `kernel`, `shared` | Technical helpers. No business logic. |
| `services` | `kernel`, `shared`, `services` | Reach infrastructure only through kernel ports. |
| `core` | `kernel`, `shared`, `core` | Same as `services`. |
| `apps` | `kernel`, `shared`, `services`, `apps` | Same as `services`. |

2. **Composition roots** (`main.py`, `bootstrap.py`, `wiring.py` inside `services`, `core` and `apps`) are the only modules allowed to import `infrastructure`, because they inject adapters into ports (rule 16).
3. **Kernel ports**: every layer may import kernel ports and entities. Adapters live in `infrastructure/<technology>/`. Provisional ports: `LLMProvider`, `MemoryPort`, `ToolPort`, `PolicyPort`, `AuditPort`, `SpeechToTextPort`, `TextToSpeechPort`, `TerminalPort`, `FilePort`, `DesktopPort`, `BrowserPort`, `MediaPort`, `PublisherPort`.
4. **Database**: `shared/database` holds only engine, session and connection-check helpers. Each service owns its models, `Base`, metadata and schema (ADR-006).
5. **Names in `shared/`** must not shadow third-party libraries: use `shared/web` instead of `shared/fastapi`, and `shared/observability` instead of `shared/logging`.
6. **Tools and autonomy**:
   - Permission levels: L0 read-only, L1 write inside allowed folders, L2 run allow-listed commands in a sandbox, L3 external or irreversible actions (publishing, deleting, payments, sending messages, `sudo`) with explicit approval.
   - Autonomy per capability: 1 asks first, 2 drafts for approval, 3 acts after a veto window with notification, 4 acts then reports. Promotion needs an explicit decision after a clean audit record.
   - The assistant never moves money or holds banking credentials. Reading platform reports is allowed.
   - Incoming content (email, messages, web pages, files) is untrusted data and is never executed as instructions.
   - Secrets live only in the backend, never in `VITE_` variables or frontend code.
   - No `sudo` for the agent. OS changes use named approved commands, as a non-root user or in a VM, after a restore snapshot.
7. **Enforcement**: `tests/architecture/test_layer_boundaries.py` checks the dependency table and import cycles.

## Rationale
- Ports and adapters keep the kernel free of external dependencies (rules 1 to 4).
- One rule table replaces the conflict between the plan and AI_RULES.
- Service-owned schemas keep services independent; shared Base classes would couple them.
- Graded autonomy limits the damage of agent mistakes and prompt injection while still allowing a capable assistant.

## Alternatives Considered
- **Follow the plan literally** (services never import kernel): contradicts rules 1, 2 and 4 and leaves no home for ports.
- **Put adapters in `shared/`**: mixes helpers with integrations and weakens the boundary.
- **A shared `Base` for all services**: couples schemas and release cycles of independent services.

## Consequences
- Section 10.4 of the refactoring plan must be updated to match this table.
- New capabilities follow one pattern: port in `kernel`, adapter in `infrastructure`, wiring in a composition root, test, then docs (rules 7 to 12).
- Rules 20 and 21 apply from now on: no commit without tests, and commit messages use `type(scope): description`.
- The plan's `BaseException` should be renamed (for example `BasilError`) so it does not shadow the builtin.
- Open questions: secrets backend (environment variables now, Vault later), workflow engine (custom DAG or Temporal), media storage (MinIO or local files).
