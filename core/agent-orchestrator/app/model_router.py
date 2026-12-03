from pydantic_ai.models import Model
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.ollama import OllamaModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.providers.ollama import OllamaProvider
from pydantic_ai.providers.openai import OpenAIProvider

from app.config import Settings

OPENROUTER_FREE_MODELS: dict[str, tuple[str, ...]] = {
    "coding": (
        "particle-ai/particle-1:free",
        "cohere/north-mini-code:free",
        "nvidia/nemotron-3.5-lightning:free",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
    ),
    "research": (
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "baidu/ernie-5.5-flash-preview:free",
        "thinkingmachines/inkling-2-small:free",
        "nvidia/nemotron-3.5-lightning:free",
    ),
    "trading": (
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "baidu/ernie-5.5-flash-preview:free",
        "thinkingmachines/inkling-2-small:free",
        "nvidia/nemotron-3.5-lightning:free",
    ),
    "analytics": (
        "baidu/ernie-5.5-flash-preview:free",
        "nvidia/nemotron-3.5-lightning:free",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
    ),
    "general": (
        "baidu/ernie-5.5-flash-preview:free",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "nvidia/nemotron-3.5-lightning:free",
    ),
}


TOKENHARBOR_DOMAIN_MODELS: dict[str, tuple[str, ...]] = {
    # Coding gets the largest-context, tool-calling models first.
    "coding": ("deepseek-v4.1-flash:free", "deepseek-v4-flash:free", "mimo-v2.6-flash:free"),
    "research": ("mimo-v2.6-flash:free", "deepseek-v4-flash:free"),
    "general": ("mimo-v2.6-flash:free", "deepseek-v4-flash:free"),
}


def _openrouter_candidates(settings: Settings, domain: str) -> list[tuple[str, Model]]:
    if not settings.openrouter_enabled or not settings.openrouter_api_key:
        return []
    model_ids = list(OPENROUTER_FREE_MODELS.get(domain, OPENROUTER_FREE_MODELS["general"]))
    if "openrouter/free" not in model_ids:
        model_ids.append("openrouter/free")
    provider = OpenAIProvider(
        base_url=settings.openrouter_base_url,
        api_key=settings.openrouter_api_key,
    )
    return [
        (f"openrouter:{model_id}", OpenAIChatModel(model_id, provider=provider))
        for model_id in model_ids
    ]


def _tokenharbor_candidates(settings: Settings, domain: str) -> list[tuple[str, Model]]:
    if not settings.tokenharbor_enabled or not settings.tokenharbor_api_key:
        return []
    configured = [m.strip() for m in settings.tokenharbor_models.split(",") if m.strip()]
    preferred = list(TOKENHARBOR_DOMAIN_MODELS.get(domain, ()))
    model_ids = [m for m in preferred if m in configured] or configured
    provider = OpenAIProvider(
        base_url=settings.tokenharbor_base_url,
        api_key=settings.tokenharbor_api_key,
    )
    return [
        (f"tokenharbor:{model_id}", OpenAIChatModel(model_id, provider=provider))
        for model_id in model_ids
    ]


def _openai_candidates(settings: Settings) -> list[tuple[str, Model]]:
    # OpenAI API is metered. Do not spend unless a free/promo credit balance
    # has been explicitly confirmed by the owner.
    if not (settings.openai_enabled and settings.openai_free_quota_confirmed and settings.openai_api_key):
        return []
    provider = OpenAIProvider(
        base_url=settings.openai_base_url,
        api_key=settings.openai_api_key,
    )
    return [
        (f"openai:{settings.openai_model}", OpenAIChatModel(settings.openai_model, provider=provider))
    ]


def _deepseek_candidates(settings: Settings) -> list[tuple[str, Model]]:
    if not settings.deepseek_enabled or not settings.deepseek_api_key:
        return []
    provider = OpenAIProvider(
        base_url=settings.deepseek_base_url,
        api_key=settings.deepseek_api_key,
    )
    return [
        (f"deepseek:{settings.deepseek_model}", OpenAIChatModel(settings.deepseek_model, provider=provider))
    ]


def _ollama_candidate(
    settings: Settings,
    model_id: str,
    *,
    primary: bool = False,
) -> tuple[str, Model]:
    name = model_id if primary else f"ollama:{model_id}"
    return (
        name,
        OllamaModel(
            model_id,
            provider=OllamaProvider(
                base_url=settings.ollama_base_url,
                api_key="ollama",
            ),
        ),
    )


def _ollama_fallback_candidates(settings: Settings) -> list[tuple[str, Model]]:
    if not settings.ollama_fallback_enabled:
        return []
    model_ids = [
        item.strip()
        for item in settings.ollama_fallback_models.split(",")
        if item.strip()
    ]
    seen = {settings.ollama_model}
    result: list[tuple[str, Model]] = []
    for model_id in model_ids:
        if model_id not in seen:
            seen.add(model_id)
            result.append(_ollama_candidate(settings, model_id))
    return result


def _primary_candidate(settings: Settings) -> tuple[str, Model]:
    primary = settings.model_provider.lower()
    if primary == "openai-compatible":
        if not (
            settings.cloud_model
            and settings.cloud_base_url
            and settings.cloud_api_key
        ):
            raise RuntimeError(
                "Cloud provider selected but BIXOHEROAI_CLOUD_MODEL/BASE_URL/API_KEY are incomplete"
            )
        return (
            settings.cloud_model,
            OpenAIChatModel(
                settings.cloud_model,
                provider=OpenAIProvider(
                    base_url=settings.cloud_base_url,
                    api_key=settings.cloud_api_key,
                ),
            ),
        )
    if primary == "google":
        if not (settings.cloud_model and settings.cloud_api_key):
            raise RuntimeError(
                "Google provider selected but BIXOHEROAI_CLOUD_MODEL/API_KEY are incomplete"
            )
        return (
            settings.cloud_model,
            GoogleModel(
                settings.cloud_model,
                provider=GoogleProvider(api_key=settings.cloud_api_key),
            ),
        )
    return _ollama_candidate(settings, settings.ollama_model, primary=True)



def _gemini_chat_candidate(settings: Settings) -> tuple[str, Model] | None:
    """مرشّح Gemini لمحادثة المالك فقط (لا يُستخدم في مسار الكود)."""
    if not settings.gemini_chat_primary:
        return None
    if settings.model_provider.lower() == "google":
        return None  # الأساسي أصلًا Gemini
    if not (settings.cloud_api_key and settings.cloud_model):
        return None
    model_id = settings.gemini_chat_model or settings.cloud_model
    return (
        f"google:{model_id}",
        GoogleModel(model_id, provider=GoogleProvider(api_key=settings.cloud_api_key)),
    )


def build_model_candidates(
    settings: Settings,
    domain: str = "general",
) -> list[tuple[str, Model]]:
    """Use domain-specific provider priority. Gemini may serve general domains, but coding excludes Gemini/OpenAI and prioritizes TokenHarbor, OpenRouter, then local Qwen Coder.

    Groq/Cloudflare integrations remain available in configuration for future
    explicit policy changes, but are not silently inserted into the approved chain.
    """
    # DIVA has an explicit stronger model override. It is still a Google
    # candidate, so code domains never receive it.
    diva_override = None
    if domain == "content_design" and settings.diva_model and settings.cloud_api_key:
        diva_override = (
            f"google:{settings.diva_model}",
            GoogleModel(settings.diva_model, provider=GoogleProvider(api_key=settings.cloud_api_key)),
        )
    supervisor_override = None
    if domain == "communications" and settings.basillio_model and settings.cloud_api_key:
        supervisor_override = (
            f"google:{settings.basillio_model}",
            GoogleModel(settings.basillio_model, provider=GoogleProvider(api_key=settings.cloud_api_key)),
        )
    # Coding must not even instantiate the configured Gemini primary.
    primary = None if domain == "coding" else _primary_candidate(settings)
    tokenharbor = _tokenharbor_candidates(settings, domain)
    openrouter = _openrouter_candidates(settings, domain)
    local_primary = _ollama_candidate(settings, settings.ollama_model)
    local_fallbacks = _ollama_fallback_candidates(settings)
    deepseek = _deepseek_candidates(settings)
    openai = _openai_candidates(settings)

    if domain == "coding":
        # Code generation/review is delegated to OpenCode. The orchestration model
        # must also be code-capable: TokenHarbor -> OpenRouter -> local Qwen Coder.
        # Gemini is not instantiated or included; OpenAI is excluded globally.
        # النموذج المحلي الوحيد المعتمد: qwen3.5:9b (قرار المالك).
        coding_local = [_ollama_candidate(settings, settings.ollama_model)] if settings.ollama_model else []
        candidates = [*tokenharbor, *openrouter, *coding_local, local_primary, *local_fallbacks, *deepseek]
    elif settings.model_provider.lower() == "ollama":
        # Explicit local-primary override for non-coding domains.
        candidates = [*openrouter, _ollama_candidate(settings, settings.ollama_model, primary=True), *local_fallbacks, *deepseek]
    else:
        # Google/Gemini may remain the primary for general domains only.
        assert primary is not None
        # Owner/general chat policy: Gemini -> OpenRouter -> local models.
        # TokenHarbor is intentionally reserved for the OpenCode/coding chain.
        candidates = [primary, *openrouter, local_primary, *local_fallbacks, *deepseek]

    if domain != "coding":
        gemini_chat = _gemini_chat_candidate(settings)
        if gemini_chat is not None:
            # سلم المالك: Gemini → OpenRouter المجاني → النماذج المحلية على الجهاز.
            candidates = [gemini_chat, *candidates]
    if diva_override is not None:
        # DIVA's own model must lead her chain; the normal chain remains fallback.
        candidates = [diva_override, *candidates]
    if supervisor_override is not None:
        # Owner conversations are handled by BASILLIO even when the channel is DIVA.
        candidates = [supervisor_override, *candidates]

    unique: list[tuple[str, Model]] = []
    seen: set[str] = set()
    for name, model in candidates:
        if name not in seen:
            unique.append((name, model))
            seen.add(name)
    return unique
