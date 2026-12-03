# Installation and Runtime

Use the current deployment and service definitions rather than historical microservice
instructions.

Authoritative references:
- architecture/BIXO_HERO_AI_MASTER_SPECIFICATION.md
- architecture/BIXO_SELF_DEVELOPMENT_ENGINE_AR.md
- ../AGENTS.md
- ../.project/memory/current-state/CURRENT_STATE.md

The active Agent Orchestrator uses its dedicated virtual environment and systemd unit.
Do not start the restored Knowledge Engine or Memory Engine manually, expose their ports,
or run database migrations until environment variables, database ownership, access controls,
container definitions, and health checks have been reviewed.

Never commit .env files, API keys, database files, uploads, or runtime data.
