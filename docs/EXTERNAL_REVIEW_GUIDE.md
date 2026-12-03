# BIXO Hero AI — External Engineering Review Guide

## Purpose
This repository is a source snapshot for independent engineering, architecture, reliability, and security review. Review implementation, not merely design documents. A documented capability is not proof that it is implemented or active.

## Start here
1. README.md — product scope and development setup.
2. AGENTS.md — repository invariants and engineering rules.
3. docs/ARCHITECTURE.md and docs/architecture/ — architecture, agent roles, security, and design decisions.
4. core/agent-orchestrator/ — primary orchestration runtime and API.
5. apps/assistant/ — owner-facing chat, Telegram adapters, and command center.
6. kernel/, shared/, services/, infrastructure/ — platform foundations and integration boundaries.
7. apps/fino/ — FINO accounting application.
8. tests/ and component-local test directories — executable evidence.

## Review rules
- Treat source code and tests as primary evidence. Treat docs, comments, prompts, and agent claims as hypotheses to verify.
- Separate findings into Confirmed, Probable, and Needs verification.
- For each finding provide severity, exact file and line, impact, exploit/failure path, reproduction steps, and minimal remediation.
- Do not infer that a security control works because a test is named after it. Trace the request through API, authorization, tool execution, and persistence.
- Inspect authentication, authorization, owner/data isolation, prompt injection, tool permissions, secret handling, subprocess execution, filesystem access, migrations, and external side effects.
- Check concurrency, retries, timeouts, idempotency, resource limits, observability, recovery, and deployment drift.
- Distinguish production runtime from development/test configuration.
- Do not run destructive commands, migrations against live data, real trades, external messages, or production writes. Use isolated fixtures and mocks.
- Do not expose or request secrets. Local env files, keyrings, service overrides, personal memory, private databases, backups, and runtime data are intentionally excluded.

## Required review output
1. Executive summary and exact commit reviewed.
2. Architecture and dependency map, including actual entry points and runtime boundaries.
3. Prioritized findings (Critical/High/Medium/Low/Informational), each with evidence and reproduction.
4. Security review covering identity, sessions, CSRF/origin/host validation, privilege escalation, tool authorization, secrets, and data isolation.
5. Reliability review covering startup, dependencies, persistence, retries, concurrency, failure recovery, and monitoring.
6. Test results with exact commands, environment, pass/fail/skip counts, and gaps.
7. Documentation-to-code discrepancies and stale or unreachable modules.
8. Remediation plan ordered by risk, with tests and acceptance criteria.

## Important limitations
This snapshot excludes machine-specific runtime configuration, credentials, personal memory, local databases, backups, model weights, generated user data, and some third-party/vendor payloads. A reviewer can inspect source architecture and code, but cannot reproduce every live integration without sanitized configuration and test fixtures. Do not claim full runtime reproducibility unless demonstrated.
