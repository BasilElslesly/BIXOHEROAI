# Hermes Runtime Integration under BASILLIO

## Current implementation
- Hermes Agent is installed in an isolated Python 3.14 environment outside the source tree; its source is vendored under vendor/hermes-agent.
- Hermes is configured with Gemini 3.5 Flash Lite as its primary provider and OpenRouter as a fallback provider. Provider credentials are kept in ~/.hermes/.env with restrictive file permissions and are not stored in this repository.
- BASILLIO exposes delegate_to_hermes(task, mode) for bounded independent review, research, and architecture tasks.
- The bridge invokes the Hermes CLI with file, terminal, web, skills, memory, and session-search toolsets under Hermes safe mode. It has a bounded timeout, task size limit, output limit, and secret redaction.
- Hermes is explicitly read-only for source changes. BIXO remains the only implementation agent; VIRA remains the independent engineering/security reviewer.
- Hermes has no Telegram/Discord platform configured; it is a child agent under BASILLIO, not a competing messaging bot.

## Verified
- Hermes CLI starts and reports Gemini 3.5 Flash Lite / Google AI Studio.
- A real one-shot Hermes task successfully called its file/terminal tools to inspect README.md and AGENTS.md.
- The BASILLIO bridge completed a real independent authentication review using Gemini and returned evidence plus explicit unverified areas.
- Unit tests for the bridge and BASILLIO registration pass.

## Boundaries and remaining work
- This is an initial read-only sub-agent integration, not a claim that every Hermes feature, plugin, gateway transport, or optional dependency is enabled.
- Hermes terminal/file tools run under safe mode; code changes, package installs, deployments, and external side effects remain BIXO/owner-approval controlled.
- Optional Hermes browser/media transports and its full plugin catalog have not all been installed or verified.
- Hermes fallback through OpenRouter is configured but the account's free-model daily quota currently returns HTTP 429.
