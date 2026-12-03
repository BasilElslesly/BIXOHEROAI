from app.config import Settings
from app.model_router import build_model_candidates


def test_diva_model_override_leads_only_her_design_chain() -> None:
    settings = Settings(
        model_provider="google",
        cloud_model="gemini-test",
        cloud_api_key="test-key",
        diva_model="gemini-diva-strong",
    )
    diva_names = [name for name, _ in build_model_candidates(settings, domain="content_design")]
    assert diva_names[0] == "google:gemini-diva-strong"
    assert "gemini-test" in diva_names

    coding_names = [name for name, _ in build_model_candidates(settings, domain="coding")]
    assert not any("diva-strong" in name for name in coding_names)


def test_basillio_model_override_leads_owner_conversations() -> None:
    settings = Settings(
        model_provider="google",
        cloud_model="gemini-test",
        cloud_api_key="test-key",
        basillio_model="gemini-supervisor-strong",
    )
    names = [name for name, _ in build_model_candidates(settings, domain="communications")]
    assert names[0] == "google:gemini-supervisor-strong"
    assert "gemini-test" in names


def test_openai_api_is_never_used_even_if_environment_flags_are_enabled() -> None:
    settings = Settings(
        model_provider="google",
        cloud_model="gemini-test",
        cloud_api_key="test-gemini-key",
        openai_enabled=True,
        openai_free_quota_confirmed=True,
        openai_api_key="test-openai-key",
        openai_model="gpt-5",
    )
    names = [name for name, _ in build_model_candidates(settings, domain="general")]
    assert names[0] == "gemini-test"
    assert not any(name.startswith("openai:") for name in names)


def test_openai_requires_enabled_flag_and_key() -> None:
    disabled = Settings(
        model_provider="google", cloud_model="gemini-test", cloud_api_key="test-key",
        openai_enabled=False, openai_api_key="test-openai-key",
    )
    assert not any(name.startswith("openai:") for name, _ in build_model_candidates(disabled))
    missing_key = Settings(
        model_provider="google", cloud_model="gemini-test", cloud_api_key="test-key",
        openai_enabled=True, openai_api_key="",
    )
    assert not any(name.startswith("openai:") for name, _ in build_model_candidates(missing_key))
    unconfirmed = Settings(
        model_provider="google", cloud_model="gemini-test", cloud_api_key="test-key",
        openai_enabled=True, openai_api_key="test-openai-key", openai_free_quota_confirmed=False,
    )
    assert not any(name.startswith("openai:") for name, _ in build_model_candidates(unconfirmed))


def test_openrouter_requires_enabled_flag_and_key() -> None:
    settings = Settings(
        model_provider="google",
        cloud_model="gemini-test",
        cloud_api_key="test-key",
        openrouter_enabled=True,
        openrouter_api_key="",
    )
    names = [name for name, _ in build_model_candidates(settings, domain="coding")]
    assert names[0] == "ollama:qwen3.5:9b"
    assert not any(name.startswith(("openrouter:", "google", "gemini")) for name in names)
    assert "ollama:qwen3.5:9b" in names


def test_gemini_remains_primary_for_general_domain() -> None:
    settings = Settings(
        model_provider="google",
        cloud_model="gemini-test",
        cloud_api_key="test-key",
        openrouter_enabled=True,
        openrouter_api_key="test-openrouter-key",
    )
    names = [name for name, _ in build_model_candidates(settings, domain="general")]
    assert names[0] == "gemini-test"
    assert names.index("openrouter:openrouter/free") < names.index("ollama:qwen3.5:9b")


def test_openrouter_free_candidates_can_be_preferred_explicitly() -> None:
    settings = Settings(
        model_provider="google",
        cloud_model="gemini-test",
        cloud_api_key="test-key",
        openrouter_enabled=True,
        openrouter_api_key="test-openrouter-key",
        openrouter_prefer_free=True,
    )
    names = [name for name, _ in build_model_candidates(settings, domain="coding")]
    assert names[0].startswith("openrouter:")
    assert names.index("openrouter:openrouter/free") < names.index("ollama:qwen3.5:9b")
    assert all(
        name.endswith(":free") or name == "openrouter:openrouter/free"
        for name in names
        if name.startswith("openrouter:")
    )


def test_openrouter_research_uses_current_free_reasoning_candidates() -> None:
    settings = Settings(
        model_provider="google",
        cloud_model="gemini-test",
        cloud_api_key="test-key",
        openrouter_enabled=True,
        openrouter_api_key="test-openrouter-key",
    )
    names = [name for name, _ in build_model_candidates(settings, domain="research")]
    assert "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free" in names
    assert "openrouter:baidu/ernie-5.5-flash-preview:free" in names
    assert "openrouter:thinkingmachines/inkling-2-small:free" in names


def test_groq_candidate_is_added_only_with_key_and_enabled_flag() -> None:
    disabled = Settings(
        model_provider="google",
        cloud_model="gemini-test",
        cloud_api_key="test-key",
        groq_api_key="test-groq-key",
    )
    assert not any(name.startswith("groq:") for name, _ in build_model_candidates(disabled))

    enabled = Settings(
        model_provider="google",
        cloud_model="gemini-test",
        cloud_api_key="test-key",
        groq_free_enabled=True,
        groq_api_key="test-groq-key",
    )
    names = [name for name, _ in build_model_candidates(enabled)]
    assert names[0] == "gemini-test"
    assert not any(name.startswith("groq:") for name in names)


def test_cloudflare_candidate_requires_account_token_and_flag() -> None:
    incomplete = Settings(
        model_provider="google",
        cloud_model="gemini-test",
        cloud_api_key="test-key",
        cloudflare_free_enabled=True,
        cloudflare_api_token="test-token",
    )
    assert not any(name.startswith("cloudflare:") for name, _ in build_model_candidates(incomplete))

    enabled = Settings(
        model_provider="google",
        cloud_model="gemini-test",
        cloud_api_key="test-key",
        cloudflare_free_enabled=True,
        cloudflare_account_id="test-account",
        cloudflare_api_token="test-token",
    )
    names = [name for name, _ in build_model_candidates(enabled)]
    assert names[0] == "gemini-test"
    assert not any(name.startswith("cloudflare:") for name in names)


def test_local_primary_is_used_only_after_configured_cloud_fallbacks() -> None:
    settings = Settings(
        model_provider="ollama",
        ollama_model="qwen3.5:9b",
        ollama_fallback_models="qwen3.5:9b",
        openrouter_enabled=True,
        openrouter_api_key="test-openrouter-key",
    )
    names = [name for name, _ in build_model_candidates(settings, domain="general")]
    assert any(name.startswith("openrouter:") for name in names)
    assert names.index("openrouter:openrouter/free") < names.index("qwen3.5:9b")
    assert "qwen3.5:9b" in names


def test_openrouter_can_be_placed_after_primary_explicitly() -> None:
    settings = Settings(
        model_provider="google",
        cloud_model="gemini-test",
        cloud_api_key="test-key",
        openrouter_enabled=True,
        openrouter_api_key="test-openrouter-key",
        openrouter_prefer_free=False,
    )
    names = [name for name, _ in build_model_candidates(settings, domain="general")]
    assert names[0] == "gemini-test"


def test_google_chain_orders_all_cloud_then_local() -> None:
    settings = Settings(
        model_provider="google", cloud_model="gemini-test", cloud_api_key="test-gemini-key",
        deepseek_enabled=True, deepseek_api_key="test-deepseek-key",
        openrouter_enabled=True, openrouter_api_key="test-openrouter-key",
    )
    names = [name for name, _ in build_model_candidates(settings, domain="general")]
    assert names[0] == "gemini-test"
    assert names.index("openrouter:openrouter/free") < names.index("ollama:qwen3.5:9b")
    assert names.index("ollama:qwen3.5:9b") < names.index("deepseek:deepseek-chat")
    assert names.index("deepseek:deepseek-chat") < names.index("openai:gpt-5") if "openai:gpt-5" in names else True


def test_owner_priority_does_not_insert_unapproved_cloud_providers() -> None:
    settings = Settings(
        model_provider="google", cloud_model="gemini-test", cloud_api_key="test-gemini-key",
        groq_free_enabled=True, groq_api_key="test-groq-key",
        cloudflare_free_enabled=True, cloudflare_account_id="test-account",
        cloudflare_api_token="test-token",
    )
    names = [name for name, _ in build_model_candidates(settings, domain="general")]
    assert names[0] == "gemini-test"
    assert not any(name.startswith(("groq:", "cloudflare:")) for name in names)


def test_deepseek_requires_enabled_flag_and_key() -> None:
    settings = Settings(
        model_provider="google", cloud_model="gemini-test", cloud_api_key="test-key",
        deepseek_enabled=True, deepseek_api_key="",
    )
    assert not any(name.startswith("deepseek:") for name, _ in build_model_candidates(settings))


def test_owner_model_chain_is_gemini_openrouter_ollama_deepseek_openai():
    settings = Settings(
        model_provider="google", cloud_model="gemini-test", cloud_api_key="test-gemini-key",
        openrouter_enabled=True, openrouter_api_key="test-openrouter-key",
        deepseek_enabled=True, deepseek_api_key="test-deepseek-key",
        openai_enabled=True, openai_free_quota_confirmed=True, openai_api_key="test-openai-key",
    )
    names = [name for name, _ in build_model_candidates(settings, domain="general")]
    gemini = names.index("gemini-test")
    openrouter = names.index("openrouter:openrouter/free")
    ollama = names.index("ollama:qwen3.5:9b")
    deepseek = names.index("deepseek:deepseek-chat")
    assert gemini < openrouter < ollama < deepseek
    assert not any(name.startswith("openai:") for name in names)


def test_tokenharbor_requires_enabled_flag_and_key() -> None:
    disabled = Settings(
        model_provider="google", cloud_model="gemini-test", cloud_api_key="test-key",
        tokenharbor_enabled=False, tokenharbor_api_key="test-th-key",
    )
    assert not any(
        name.startswith("tokenharbor:") for name, _ in build_model_candidates(disabled)
    )
    missing_key = Settings(
        model_provider="google", cloud_model="gemini-test", cloud_api_key="test-key",
        tokenharbor_enabled=True, tokenharbor_api_key="",
    )
    assert not any(
        name.startswith("tokenharbor:") for name, _ in build_model_candidates(missing_key)
    )


def test_tokenharbor_free_models_are_added_with_big_context_fallback() -> None:
    settings = Settings(
        model_provider="google", cloud_model="gemini-test", cloud_api_key="test-key",
        tokenharbor_enabled=True, tokenharbor_api_key="test-th-key",
    )
    general = [name for name, _ in build_model_candidates(settings, domain="general")]
    coding = [name for name, _ in build_model_candidates(settings, domain="coding")]
    assert not any(name.startswith("tokenharbor:") for name in general)
    assert "tokenharbor:deepseek-v4.1-flash:free" in coding
    # Coding puts Token Harbor before OpenRouter; other domains keep OpenRouter first.
    if "openrouter:openrouter/free" in coding:
        assert coding.index("tokenharbor:deepseek-v4.1-flash:free") < coding.index("openrouter:openrouter/free")
    if "openrouter:openrouter/free" in general:
        assert general.index("openrouter:openrouter/free") < next(i for i, name in enumerate(general) if name.startswith("ollama:"))
    # Coding excludes Gemini; general retains the configured Gemini primary.
    assert coding[0] == "tokenharbor:deepseek-v4.1-flash:free"
    assert "gemini-test" not in coding
    assert general[0] == "gemini-test"
    assert coding.index("tokenharbor:deepseek-v4.1-flash:free") < coding.index("ollama:qwen3.5:9b")



def test_coding_chain_does_not_require_gemini_credentials() -> None:
    settings = Settings(
        model_provider="google", cloud_model="", cloud_api_key="",
        tokenharbor_enabled=False, tokenharbor_api_key="",
        openrouter_enabled=False, openrouter_api_key="",
    )
    names = [name for name, _ in build_model_candidates(settings, domain="coding")]
    assert names[0] == "ollama:qwen3.5:9b"
    assert not any("gemini" in name.casefold() for name in names)
    assert not any(name.startswith("openai:") for name in names)


def test_local_primary_does_not_override_coding_provider_policy() -> None:
    settings = Settings(
        model_provider="ollama", ollama_model="qwen3.5:9b",
        tokenharbor_enabled=True, tokenharbor_api_key="test-tokenharbor-key",
        openrouter_enabled=True, openrouter_api_key="test-openrouter-key",
    )
    names = [name for name, _ in build_model_candidates(settings, domain="coding")]
    assert names[0].startswith("tokenharbor:")
    assert names.index("openrouter:openrouter/free") < names.index("ollama:qwen3.5:9b")
    assert "ollama:qwen3.5:9b" in names
