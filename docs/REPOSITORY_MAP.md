# Repository Map

| Path | Responsibility | Review focus |
|---|---|---|
| core/agent-orchestrator/ | FastAPI orchestration runtime, agent registry, routing, tools, approvals, API | Authentication, authorization, delegation, tool execution |
| apps/assistant/ | Owner-facing assistant, web chat, Telegram adapters, command center | Sessions, user boundaries, UI/API contract, side effects |
| apps/fino/ | Accounting/POS application and MCP adapter | Ledger invariants, transaction atomicity, permissions, audit |
| apps/sira/ | Research and source-verification workflows | Provenance, source trust, claims lifecycle |
| apps/niro/ | NIRO R&D cycle integration | Governance, delegation, approval gates |
| apps/trading/ | Trading domain application area | Execution safety, risk controls, market-data provenance |
| kernel/ | Domain/runtime foundations, events, policies, planning, memory abstractions | Boundary integrity and coupling |
| shared/ | Shared memory, SIRA, schemas, clients, utilities | Data isolation, contracts, concurrency |
| services/ | Shared service packages | API and service contracts |
| infrastructure/ | Database, AI, browser, Docker, network, storage, system integration | Secret boundaries, least privilege, reproducibility |
| integrations/ | External integration adapters and API catalog | Credentials, scopes, retries, data minimization |
| plugins/ | Extension points | Plugin trust and capability boundaries |
| skills/ | Agent skill catalog and reusable workflows | Untrusted instructions and tool permissions |
| tests/ | Unit, integration, contract, architecture, security tests | Coverage and negative cases |
| evals/ | Evaluation cases and corpora | Measurement validity and regression coverage |
| docs/ | Architecture, ADRs, deployment, operations, security, status | Consistency with implementation |
| scripts/ | Maintenance and verification scripts | Safety and deterministic behavior |

## Runtime notes
- The documented request path uses FastAPI Agent Orchestrator, LangGraph, and Pydantic AI; verify actual imports and wiring.
- PostgreSQL/pgvector is the intended durable memory/checkpoint layer; verify schemas, migrations, and code paths.
- Optional coding backends are integrations, not the central BIXO brain.
- Machine-specific systemd units and overrides are not included. Review them separately from a sanitized export.
