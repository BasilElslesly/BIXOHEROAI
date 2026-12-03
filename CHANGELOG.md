# Changelog

## 2026-12-03 — Initial publication and operational audit

### Added
- External engineering review guide, repository map, and snapshot status.
- Explicit operational audit evidence for Telegram, OpenRouter, Hermes-derived capabilities, LFM3 preparation, model routing, and disk/RAM capacity.

### Verified
- Source snapshot published to the private GitHub repository.
- BIXO orchestrator health and 11/11 Hermes-derived capability checks passed.
- Telegram Otto 95 outbound send path succeeded; inbound round trip remains pending.
- OpenRouter catalog endpoint works; chat completion currently receives HTTP 429.
- CPU llama runtime installed; LFM3-Omni model download and inference pending.

### Known gaps
- Otto 94 credentials/service not found in inspected local configuration.
- Otto 95 inbound round trip not yet proven.
- Full standalone Hermes runtime is not yet proven integrated into BASILLIO.
- Model fallback names in the systemd configuration do not all match installed Ollama model names.
- LFM3-Omni-2B is not yet integrated into the orchestrator or Telegram media handlers.

## 2026-12-03 — Conversation provider chain correction

- Before: TokenHarbor could appear in general chat after OpenRouter; active Ollama fallback names referenced models not installed on this machine.
- After: general chat is Gemini 3.5 Flash Lite → OpenRouter free models → Gemma 4 E2B local. TokenHarbor is reserved for the OpenCode/coding chain. The unused/nonexistent local fallback names were cleared.
- Verification: 27 model-routing and owner-chat ladder tests passed. OpenRouter free chat inference currently hits the account's free-model daily 429 limit; configuration is active but fallback service availability is rate-limited.
