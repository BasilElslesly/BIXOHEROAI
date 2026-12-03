# NIRO — Intelligence & Evolution Agent

## Status

NIRO is registered as the first active specialist in the existing BIXO Hero AI
orchestrator. It is not a separate service, database, frontend, or authority
layer. BASILLIO remains the supervisor and Basillio remains the sole owner.

## Current runtime scope

- Owner-authenticated invocation through BASILLIO's existing control plane.
- Dedicated `niro` task domain and NIRO-specific operating instructions.
- Research access through the existing read-only web research MCP toolset.
- Public GitHub discovery, repository inspection, bounded source search, and
  text-file reading through existing read-only tools.
- Hugging Face/GitHub research findings supplied by SIRA, with license,
  maintenance, provenance, and security review before recommending adoption.
- A bounded task-creation tool that can assign an implementation-ready gap to
  BIXO; it queues work only and does not change production code.
- Approved BIXO workspace listing, text search, and file reading.
- Shared knowledge and owner project memory retrieval only.
- NIRO memory retrieval is server-filtered to `project` and `knowledge`
  memory types. It does not retrieve owner conversation, personal, financial,
  preference, or other private memory categories.
- DIVA is denied access to the NIRO domain by the server-side graph.

## Invocation

Use the existing owner-authenticated endpoint:

```http
POST /v1/basillio/run
X-BIXOHEROAI-Owner-Token: <owner token>
Content-Type: application/json
```

```json
{
  "message": "قيّم أفضل نماذج الذكاء الاصطناعي لمهمة محددة",
  "domain": "niro"
}
```

The response identifies `delegated_agent: "niro"`. When no specialist is
assigned to another domain, BASILLIO continues to route that work to BIXO.

## Security boundaries

NIRO receives only the `web_research` and `host_projects` MCP toolsets plus
read-only BIXO workspace and GitHub reference tools. It does not receive device
copy/move tools, POS, Thndr, learning queue writes, fetch/download tools,
self-development patch tools, coding-agent tools, or arbitrary terminal access.

NIRO cannot modify production code, prompts, model assignments, permissions,
memory policy, services, or production configuration. It may write only its
proposal log and the internal task queue. Confirmed implementation gaps are
assigned to BIXO with evidence, affected components, acceptance criteria, and
risk/rollback notes. BIXO reads the queue through list_bixo_improvement_tasks
and implements through its existing guarded development workflow; sensitive
changes remain subject to server-side owner approval.

## Not implemented yet

The current release is the safe operational foundation, not the complete
intelligence-evolution roadmap. Dedicated model benchmark execution, evaluation
registry and historical metrics, prompt versioning/rollback, experiment
sandbox orchestration, agent performance dashboards, structured proposal
persistence, training/fine-tuning workflows, and autonomous monitoring remain
future phases. NIRO must not claim these capabilities are already operational.
