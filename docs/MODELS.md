# Model Routing

The current model policy is documented in ../.project/memory/MODELS.md and
architecture/BIXO_HERO_AI_MASTER_SPECIFICATION.md.

Rules:
- The BIXO orchestrator owns model selection; coding backends are tools, not the primary brain.
- Keep the configured Gemini route and local Ollama fallback behavior unless a reviewed
  decision changes them.
- OpenRouter free models are opt-in and require an enabled flag plus a configured key.
- Free-tier availability, rate limits, and model identifiers can change; test live responses.
- Never send private memory or secrets to a cloud provider by default.
- Do not advertise a provider as connected based only on a saved configuration.
