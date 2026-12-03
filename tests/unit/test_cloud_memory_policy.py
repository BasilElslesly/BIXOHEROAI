from app.agents import provider_may_receive_memory
from app.config import Settings


def test_retrieved_memory_stays_local_by_default() -> None:
    settings = Settings()
    assert provider_may_receive_memory("ollama:gemma4:e2b-bixo", settings)
    assert not provider_may_receive_memory("gemini-3.8-flash", settings)
    assert not provider_may_receive_memory("openrouter:openrouter/free", settings)


def test_cloud_memory_requires_explicit_provider_policy() -> None:
    settings = Settings(cloud_include_memory=True)
    assert provider_may_receive_memory("gemini-3.8-flash", settings)
    assert not provider_may_receive_memory("openrouter:openrouter/free", settings)

    settings = Settings(openrouter_include_memory=True)
    assert provider_may_receive_memory("openrouter:openrouter/free", settings)
