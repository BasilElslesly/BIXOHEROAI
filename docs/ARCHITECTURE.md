# BIXO Hero AI Architecture

The current architecture baseline is maintained in
[ BIXO Hero AI Master Specification ](architecture/BIXO_HERO_AI_MASTER_SPECIFICATION.md).

Key boundaries:
- BASILLIO is the top-level multi-agent supervisor; BIXO remains the primary owner-facing assistant with unchanged permissions, and DIVA retains its existing restricted secondary-user role.
- The active request path uses the existing FastAPI Agent Orchestrator, LangGraph, and
  Pydantic AI. Do not add a duplicate orchestration framework without an accepted decision.
- PostgreSQL/pgvector is the durable memory and checkpoint store.
- Knowledge ingestion, self-development, and specialist coding agents are separate
  capabilities with explicit authorization and tested integration.
- OpenCode, Codex, and Claude Code may be optional coding backends; none is the BIXO brain.
- Model output is untrusted. Authorization and irreversible-action approval remain server-side.

See the master specification for verified implementation status, security invariants,
limitations, and delivery order.
