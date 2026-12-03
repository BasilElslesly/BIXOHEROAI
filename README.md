# BIXO Hero AI

**Official name:** BIXO Hero AI
**Short name:** BIXO

## Mission

BIXO Hero AI is a personal, multi-domain multi-agent AI platform. BASILLIO is its top-level supervisor; BIXO remains the primary owner-facing assistant, DIVA remains the restricted secondary-user assistant, and NIRO is the existing read-only intelligence/evolution specialist; SIRA and WAVICA are registered specialists awaiting owner-defined roles. Identity, privacy, and approval controls are enforced server-side.

## Architecture

BIXO Hero AI follows modular architecture with explicit service boundaries, typed contracts, replaceable adapters, and testable workflows. The repository directory and existing service identifiers remain `BIXOHEROAI` for compatibility until a separate migration is approved.

## Independent Review

See [External Engineering Review Guide](docs/EXTERNAL_REVIEW_GUIDE.md), [Repository Map](docs/REPOSITORY_MAP.md), and [Review Snapshot Status](docs/REVIEW_STATUS.md). Reviewers must verify every claim against code and tests.

## Canonical Specification

See [`BIXO_HERO_AI_MASTER_SPECIFICATION.md`](docs/architecture/BIXO_HERO_AI_MASTER_SPECIFICATION.md) for the product and architecture baseline. See [`BASILLIO_MULTI_AGENT_CONTROL_PLANE_AR.md`](docs/architecture/BASILLIO_MULTI_AGENT_CONTROL_PLANE_AR.md) for the central supervisor, agent registry, delegation contract, and specialist activation rules.

## Folder Overview

| Directory | Purpose |
|-----------|---------|
| `apps/` | User-facing applications: assistant, trading, media, news, POS, and more |
| `core/` | Core AI services: agent orchestrator, AI gateway, knowledge and memory engines |
| `kernel/` | Domain, runtime, events, memory, planning, and policy foundations |
| `services/` | Shared API, auth, scheduler, and worker services |
| `shared/` | Shared database helpers, clients, schemas, and utilities |
| `infrastructure/` | AI, storage, database, cache, queue, browser, desktop, and system integration |
| `plugins/` | Official, community, and experimental extensions |
| `workspaces/` | Trading, programming, business, research, and automation workspaces |
| `configs/` | Environment-specific configuration packages |
| `data/` | Local application data and conversation archives; never commit private data |
| `library/` | Reference materials and local resources |
| `skills/` | Reusable domain workflows and instructions |
| `scripts/` | Setup and automation scripts |
| `tests/` | Unit, integration, contract, architecture, and performance tests |
| `docs/` | Architecture, API, development, deployment, and ADR documentation |

## Development Principles

1. **Inspect before building:** reuse existing code and services before adding modules.
2. **Keep boundaries explicit:** use typed contracts and adapters between layers.
3. **Avoid framework duplication:** add a dependency only for a verified capability gap.
4. **Make changes testable:** add focused tests and document the environment used.
5. **Keep providers replaceable:** route models through adapters and explicit policies.
6. **Protect memory:** enforce owner/scope isolation at the server and data layer.
7. **Require approval:** gate external, financial, destructive, and irreversible actions.
8. **Preserve recoverability:** use Git branches, backups, and rollback plans.
## Python development environment

Use Python 3.14 and the repository-local virtual environment. The development requirements include the active orchestrator runtime imports and the unit-test dependencies.

```bash
python3.14 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements-dev.txt
PYTHONPATH="$PWD/core/agent-orchestrator:$PWD" .venv/bin/python -m pytest -q
```

VS Code workspace settings select `.venv/bin/python`, pytest, and Ruff for Python formatting, lint fixes, and import organization. Production services continue to use their separately managed environment under `/home/basil/.local/share/bixoheroai/venv`; do not install development packages into that live service environment.
