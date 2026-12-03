# SIRA — Research & Intelligence Agent

## Purpose

SIRA is the BIXO Hero AI research and intelligence specialist. It discovers public sources, cross-checks claims, analyzes market/economic/company/technology trends, and feeds attributed findings into the shared knowledge base.

## Runtime integration

- Runtime: existing FastAPI/LangGraph Agent Orchestrator on port 8034.
- Dispatch: BASILLIO routes `research` and `sira` domains to SIRA.
- Agent implementation: `core/agent-orchestrator/app/sira.py`.
- Scoped tools: `core/agent-orchestrator/app/sira_tools.py`.
- Research engine: `apps/sira/` (sources, verification, analysis, knowledge, reporting).
- Model routing: existing research-domain provider chain; no new model provider or paid API is introduced.
- MCP access: only the existing `news` and `web_research` toolsets.
- Memory: SIRA reads project context and approved/shared knowledge only.

## Tools

1. collect_sira_research gathers public news, arXiv research, macro-market reference data, weather, and public technology-project metadata from Hugging Face Hub and GitHub; clusters and cross-verifies recent stories; stores source/finding records; indexes attributed provisional/verified findings into shared PostgreSQL/pgvector RAG.
2. Hugging Face discovery uses the public Hub API for models, datasets, and Spaces. GitHub discovery uses the public REST repository search API. The daily collector stores metadata and links only; it does not clone repositories, download model weights, or execute code.
2. `search_sira_knowledge`: retrieves prior findings with confidence, publishers, source URLs, and timestamps.
3. `get_sira_market_snapshot`: obtains reference data for gold, Brent crude, the US dollar index, and FX rates. It is not an EGX individual-stock live quote or execution feed.

## Knowledge quality

- `verified`: at least two independent publishers according to the verification engine.
- `provisional`: partial evidence or a single trusted primary source.
- `unreviewed`: not sufficiently corroborated.
- Shared RAG stores provenance, source URL, publisher, confidence, collection time, domain, and finding ID.
- arXiv preprint metadata and available RSS abstracts are indexed as provisional, explicitly marked as not necessarily peer-reviewed.
- Hugging Face/GitHub repository metadata is indexed as provisional and review_required=true. Missing license metadata is recorded as not_reported; popularity metrics are discovery signals, not quality or security evidence. A human/NIRO review must inspect the actual license, source, maintenance, dependencies, and security before adoption.
- The daily collector indexes up to ten technology-project records per cycle. It never downloads or executes repository code or model weights.
- Up to four pending SIRA chunks are embedded per daily cycle in single-document batches, prioritizing new items and limiting each embedded excerpt to 1,800 characters for local CPU performance.
- The existing `bixo-self-learning.timer` triggers the owner-authenticated `/v1/sira/collect` endpoint daily at 06:30 Cairo time, ahead of the 07:00 morning report. It reuses the current timer; no duplicate scheduler is created.
- SIRA's dedicated tables preserve source records and superseded findings. Old findings are superseded rather than deleted.
- The shared RAG index uses the existing embedding and hybrid retrieval implementation.

## Authority boundaries

SIRA is read-only with respect to accounts, trading, platform code, system services, configuration, permissions, and external publishing. Its write capabilities are limited to bounded knowledge indexing and opening auditable internal review tasks; it cannot implement those tasks. It cannot submit orders, access broker credentials, install packages, execute downloaded code, or modify other agents.

TIRO remains responsible for specialized EGX/Binance trading analysis and paper-trading workflows. NIRO remains responsible for platform R&D. BIXO/BASILLIO retain orchestration and owner-facing control.

## Verification

Focused automated tests:
- `tests/unit/test_sira.py`
- `tests/unit/test_sira_agent.py`
- `tests/unit/test_basillio_supervisor.py`

Run with:

```bash
.venv/bin/pytest -q tests/unit/test_sira.py tests/unit/test_sira_agent.py tests/unit/test_basillio_supervisor.py
```
