# BIXOHEROAI Agent Orchestrator

The first working orchestration service combines LangGraph, PydanticAI, PostgreSQL checkpoints, and MCP-compatible toolsets.

## Local setup

```bash
cd /home/basil/BIXOHEROAI/core/agent-orchestrator
python3 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/pip install -r requirements-dev.txt
```

## Configuration

The service reads environment variables prefixed with `BIXOHEROAI_`:

- `BIXOHEROAI_MODEL_PROVIDER=ollama` (default; local inference)
- `BIXOHEROAI_OLLAMA_BASE_URL=http://127.0.0.1:11434/v1`
- `BIXOHEROAI_OLLAMA_MODEL=qwen3:8b`
- `BIXOHEROAI_MODEL_PROVIDER=openai-compatible` to select an OpenAI-compatible cloud endpoint
- `BIXOHEROAI_CLOUD_MODEL`, `BIXOHEROAI_CLOUD_BASE_URL`, and `BIXOHEROAI_CLOUD_API_KEY` for that optional provider
- `BIXOHEROAI_DATABASE_URL=postgresql:///bixoheroai_orchestrator?user=basil` for durable LangGraph checkpoints
- Semantic memory and shared knowledge are handled inside this orchestrator using PostgreSQL + pgvector and local Ollama embeddings; no separate Memory Engine process is required.
- `BIXOHEROAI_MCP_CONFIG_PATH=config/mcp_servers.json` for explicitly configured MCP servers

No provider key is stored in source code. General tasks use the configured general-model chain (Gemini may remain a cloud fallback there); coding is a separate policy: TokenHarbor coding models first, OpenRouter coding models second, then local Ollama Qwen2.5-Coder and configured local fallbacks. Gemini and OpenAI API are excluded from the coding chain; OpenAI is excluded from all model chains by owner instruction. OpenCode is the primary coding-agent/runtime bridge and is exposed to BIXO for bounded implementation, and to NIRO/VIRA/BASILLIO for read-only plans and model discovery. VS Code, Cursor and DeepAI Code are editor/agent integrations only when a real supported API/MCP adapter is available; installing a desktop app alone does not make it an orchestrator backend. OpenRouter and TokenHarbor are cloud gateways, not local model runtimes.

Optional provider settings (loaded from ~/.config/bixoheroai/free-cloud-providers.env):
- Groq: BIXOHEROAI_GROQ_FREE_ENABLED, BIXOHEROAI_GROQ_API_KEY, BIXOHEROAI_GROQ_MODEL (default openai/gpt-oss-120b). Free-plan model eligibility and quotas must be checked in Groq Console; Developer-tier usage is metered.
- Cloudflare Workers AI: BIXOHEROAI_CLOUDFLARE_FREE_ENABLED, BIXOHEROAI_CLOUDFLARE_ACCOUNT_ID, BIXOHEROAI_CLOUDFLARE_API_TOKEN, BIXOHEROAI_CLOUDFLARE_MODEL (default @cf/zai-org/glm-4.7-flash). Workers Free includes 10,000 Neurons/day; model availability varies by plan.

## Run and test

```bash
cd /home/basil/BIXOHEROAI
PYTHONPATH="$PWD:$PWD/core/agent-orchestrator" /home/basil/.local/share/bixoheroai/venv/bin/python -m pytest tests -q
```

The production service is managed by the user-level systemd unit `bixoheroai-agent-orchestrator.service`; do not start a second production instance manually.

Health: `GET http://127.0.0.1:8034/health`

Owner supervisor API: `POST http://127.0.0.1:8034/v1/basillio/run` (owner Telegram and owner web chat use BASILLIO). Existing DIVA API: `POST http://127.0.0.1:8034/v1/agent/run` (DIVA retains its separate signed identity and scope).

Approval API: `POST http://127.0.0.1:8034/v1/agent/approve` (owner credential only). A task requiring approval pauses before memory loading or agent/tool execution; Telegram supports `/approve` and `/reject` for the last pending owner task.

Knowledge ingestion API: `POST http://127.0.0.1:8034/v1/knowledge/ingest` (owner credential only).

Example request (the caller identity is fixed by the owner-only API credential; clients must not send user_id or assistant):

```json
{
  "message": "اعمل خطة محتوى أسبوعية للمحل"
}
```

Owner operations require `X-BIXOHEROAI-Owner-Token`, stored outside Git in `~/.config/bixoheroai/owner-api.env` with mode 0600. The server temporarily accepts the legacy `X-BasilAI-Owner-Token` header for compatibility. Never expose either credential to browser clients, DIVA, or other users. DIVA uses a separate token plus a server-verified signed pseudonymous user key; each DIVA account has an isolated memory and thread namespace.

## Safety boundary

The MCP configuration contains the Egypt news/weather server and the read-only web research server. The web research server exposes `search_public_web` and `open_public_webpage`; it only performs bounded public HTTP GET requests, blocks local/private network destinations, and does not log in, submit forms, execute JavaScript, download files, or perform external actions. Search results are leads rather than verified facts; open and compare sources before relying on material claims.

The orchestrator does not expose arbitrary shell access, unrestricted filesystem writes, publishing, messaging, or financial execution. Those tools must be added behind explicit per-action approval and audit logging. Playwright's Python package is present, but its Chromium browser executable is not installed; interactive browser automation is therefore not enabled by this change.

## Persistence

LangGraph checkpoints and semantic memories are stored in PostgreSQL (`bixoheroai_orchestrator`) with pgvector. The retired AI Gateway, Memory Engine, and Knowledge Engine code is preserved under `archive/retired-engines/`; active inference, personal memory, and shared knowledge ingestion are handled by the orchestrator. Use owner-authenticated `POST /v1/knowledge/ingest` to ingest text documents into the shared knowledge index.


### Model routing policy

- BIXOHEROAI_OPENROUTER_ENABLED=true and a valid BIXOHEROAI_OPENROUTER_API_KEY are both required.
- BIXOHEROAI_OPENROUTER_PREFER_FREE=false is the current default; set it to true only after an explicit routing decision and a successful provider test.
- BIXOHEROAI_OLLAMA_FALLBACK_ENABLED=true (default) enables local Gemma 4 E2B and Qwen3 1.7B fallbacks.
- BIXOHEROAI_OPENROUTER_INCLUDE_MEMORY=false blocks retrieved memory from OpenRouter/Groq/Cloudflare. BIXOHEROAI_CLOUD_INCLUDE_MEMORY=false (default) also blocks retrieved memory from Gemini and other cloud primaries. The current user message is still sent to the selected provider.
- OpenRouter free availability and rate limits are provider-controlled and can change; the chain falls through on errors.


### ChatGPT conversation import

The owner-token-authenticated endpoint POST /v1/conversations/import accepts prepared conversation payloads with a conversation_id, title, and ordered user/assistant messages. It stores chunked conversation memories under the fixed Basil owner scope, records source provenance, and deduplicates using stable source IDs. The endpoint does not retrieve ChatGPT history by itself; the owner must first export/prepare the conversation data. Do not send the owner API token to a browser or public client.


### Importing a ChatGPT export

The repository includes scripts/import_chatgpt_export.py. It reads either the ChatGPT export ZIP or conversations.json, extracts text-only user/assistant messages, and preserves message order and timestamps. It runs in dry-run mode by default and does not transmit content unless --execute is supplied.

Example on the Fedora machine:

    source /home/basil/.config/bixoheroai/owner-api.env
    /home/basil/.local/share/bixoheroai/venv/bin/python /home/basil/BIXOHEROAI/scripts/import_chatgpt_export.py ~/Downloads/chatgpt-export.zip
    /home/basil/.local/share/bixoheroai/venv/bin/python /home/basil/BIXOHEROAI/scripts/import_chatgpt_export.py ~/Downloads/chatgpt-export.zip --execute

Review the dry-run counts before executing. The import sends conversation text to the local BIXO API and writes it into Basil's private PostgreSQL memory. Images, audio, and other non-text attachments are not imported by this first version.
