import os
from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BIXOHEROAI_", extra="ignore")

    def __init__(self, **values):
        # Migrate legacy BASILAI_* environment variables without exposing or rewriting secrets.
        for field_name in type(self).model_fields:
            new_key = f"BIXOHEROAI_{field_name.upper()}"
            legacy_key = f"BASILAI_{field_name.upper()}"
            if new_key not in os.environ and legacy_key in os.environ:
                os.environ[new_key] = os.environ[legacy_key]
        super().__init__(**values)

    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    ollama_model: str = "qwen3.5:9b"
    model_provider: str = "ollama"
    cloud_model: str = ""
    cloud_base_url: str = ""
    cloud_api_key: str = ""
    # سلم محادثة المالك (تليجرام/ديفا): Gemini أولاً ثم OpenRouter المجاني ثم النماذج المحلية.
    # مسار الكود (coding) مستثنى تمامًا ولا يستخدم Gemini.
    gemini_chat_primary: bool = True
    gemini_chat_model: str = ""
    # DIVA and BASILLIO use a stronger conversational model than the shared lite
    # default. Empty means: inherit the normal provider chain unchanged.
    diva_model: str = ""
    basillio_model: str = ""
    openai_enabled: bool = False
    openai_free_quota_confirmed: bool = False
    openai_api_key: str = ""
    openai_model: str = "gpt-5"
    openai_base_url: str = "https://api.openai.com/v1"
    deepseek_enabled: bool = False
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-chat"
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    # Token Harbor free tier: OpenAI-compatible, ~1M context, tool calling.
    # Free models consume a rolling 7-day allowance; rate-limit errors must fall through.
    tokenharbor_enabled: bool = False
    tokenharbor_api_key: str = ""
    tokenharbor_base_url: str = "https://tokenharbor.ai/v1"
    tokenharbor_models: str = "deepseek-v4.1-flash:free,deepseek-v4-flash:free,mimo-v2.6-flash:free"
    openrouter_enabled: bool = False
    openrouter_prefer_free: bool = False
    openrouter_include_memory: bool = False
    cloud_include_memory: bool = False
    openrouter_model: str = "openrouter/free"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_api_key: str = ""
    groq_free_enabled: bool = False
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_models: str = "openai/gpt-oss-120b,openai/gpt-oss-20b,qwen/qwen3.8-27b"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    cloudflare_free_enabled: bool = False
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    cloudflare_model: str = "@cf/zai-org/glm-4.7-flash"
    cloudflare_models: str = "@cf/zai-org/glm-4.7-flash,@cf/google/gemma-4-26b-a4b-it,@cf/nvidia/nemotron-3-120b-a12b"
    ollama_fallback_enabled: bool = True
    # Skill learning loop: after a productive owner task, an agent may store a
    # validated, class-level lesson as a reusable skill (see app/skill_learning.py).
    skill_learning_enabled: bool = True
    # Independent verification layer (V2, owner-approved 2026-11-29).
    # verification_enabled: gate the whole layer off to restore the pre-V2 path.
    # verification_reduced_llm_enabled: LLM verifier for reduced kinds (research,
    # security, trading, marketing, content_design) — phase 3 records SKIP for
    # these until the owner enables them after the evidence report.
    # verification_plan_closure_enabled: deterministic closure law wiring in
    # basillio_planner._evaluate_plan (assert_plan_closable) — off by default so
    # legacy plan tests keep their behavior until rollout is approved.
    verification_enabled: bool = True
    verification_reduced_llm_enabled: bool = False
    verification_plan_closure_enabled: bool = False
    # Composite task detection + TaskPlan creation (A, phase 4): off by default —
    # simple requests keep the current direct-delegation path until the owner
    # approves live activation. Detection/plan modules are exercised by tests.
    taskplan_composite_enabled: bool = False
    ollama_fallback_models: str = ""
    cerebras_free_enabled: bool = False
    cerebras_api_key: str = ""
    cerebras_model: str = "llama3.1-8b"
    cerebras_base_url: str = "https://api.cerebras.ai/v1"
    n8n_model_webhook_url: str = "http://127.0.0.1:5682/webhook/jarvis/model"
    n8n_model_timeout_seconds: float = 180.0
    cloud_request_timeout_seconds: float = 30.0
    # DIVA media layer: free/open-source providers first, cloud quota last.
    media_image_providers: str = "flux2_klein,pollinations,chitra_local"
    media_video_providers: str = "ltx_space"
    media_video_image_providers: str = "ltx2_image_to_video"
    media_tts_providers: str = "edge_tts,piper"
    media_stt_providers: str = "local_whisper"
    media_vision_providers: str = "ollama_vision"
    media_daily_limits: str = ""
    media_request_timeout_seconds: float = 0.0
    media_pollinations_model: str = "sana"
    media_flux_steps: int = 4
    media_chitra_python: str = "/home/basil/BIXOHEROAI/apps/media-studio/.venv-kemetone/bin/python"
    media_chitra_script: str = "/home/basil/BIXOHEROAI/apps/media-studio/vendor/chitra-tiny/chitra_tiny_worker.py"
    media_chitra_model: str = "udgamlabs/Chitra-Tiny"
    media_chitra_steps: int = 50
    media_chitra_guidance: float = 7.0
    media_gemini_image_model: str = "gemini-3.1-flash-image"
    media_gemini_video_model: str = "gemini-omni-1.1-flash"
    media_gemini_tts_model: str = "gemini-3.8-flash-tts"
    media_gemini_stt_model: str = "gemini-3.5-transcribe"
    media_gemini_vision_model: str = "gemini-3.1-flash-lite"
    media_ollama_vision_model: str = "qwen2.5vl:3b"
    media_whisper_model: str = "small"
    media_whisper_dir: str = "/home/basil/BIXOHEROAI/models/whisper"
    media_whisper_device: str = "cpu"
    media_piper_model: str = "/home/basil/BIXOHEROAI/models/piper/ar_JO-kareem-medium.onnx"
    media_groq_stt_model: str = "whisper-large-v3-turbo"
    hf_token: str = ""
    memory_embedding_timeout_seconds: float = 30.0
    database_url: str = ""
    internal_api_token: str = ""
    owner_api_token: str = ""
    diva_api_token: str = ""
    # NIRO: platform R&D specialist agent. Read-only by design; its token
    # grants only its own run endpoint, never owner/diva endpoints.
    niro_api_token: str = ""
    # Owner allowlist for web account identity (server-side; never client-trusted).
    owner_web_email: str = ""
    telegram_owner_id: int = 0
    mcp_config_path: str = "/home/basil/BIXOHEROAI/core/agent-orchestrator/config/mcp_servers.json"
    request_timeout_seconds: float = 120.0
    # TEMPORARY review mode: skip the owner-token check on the owner API while the
    # system is being audited. Enforced only on a loopback-bound listener; the
    # approval gate, DIVA identity, and web-chat login are never disabled by it.
    auth_review_mode: bool = False
    # Owner approval notifications: push a one-tap approve/reject card to Telegram
    # when a run stops at the approval gate. Notification only; the gate decides.
    telegram_approval_notify: bool = True
    # Aliases because the Telegram adapter's env file uses the plain names that
    # BotFather documents; we must not duplicate the token into a second file.
    telegram_bot_token: str = Field(
        default="", validation_alias=AliasChoices("TELEGRAM_BOT_TOKEN", "BIXOHEROAI_TELEGRAM_BOT_TOKEN")
    )
    telegram_owner_chat_id: str = Field(
        default="", validation_alias=AliasChoices("TELEGRAM_ALLOWED_USER_ID", "BIXOHEROAI_TELEGRAM_OWNER_CHAT_ID")
    )
    max_output_tokens: int = 256
    # BASILLIO needs room for planning and structured tool calls; the ordinary chat cap is too small.
    supervisor_max_output_tokens: int = 1024
    # Code generation needs room for whole files; local models are also slower,
    # so coding gets its own budget and request timeout instead of the chat defaults.
    coding_max_output_tokens: int = 8192
    # Reviews and plans must finish with an explicit verdict marker. At the 256-token
    # chat cap the answer was cut before the marker, so every coding request stalled
    # as BLOCKED; these stages get a real budget instead.
    review_max_output_tokens: int = 2048
    coding_local_request_timeout_seconds: float = 300.0
    # Hermes-inspired per-run runaway-loop protection, enforced by Pydantic AI.
    # Free/local chat models are the default; keep the guard high enough not to
    # interrupt a real multi-step owner task.
    agent_request_limit: int = 100
    agent_tool_calls_limit: int = 200
    # Unified execution backends: local by default. Remote backends stay off
    # until the owner lists the permitted hosts explicitly (comma separated).
    execution_backend: str = "local"
    execution_ssh_hosts: str = ""
    execution_ssh_user: str = ""


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
