"""سلم نماذج محادثة المالك: Gemini → OpenRouter المجاني → النماذج المحلية.

مسار الكود مستثنى: لا Gemini ولا أي تغيير في ترتيب TokenHarbor/OpenCode.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app.config import Settings  # noqa: E402
from app.model_router import build_model_candidates  # noqa: E402


def _settings(**overrides) -> Settings:
    base = dict(
        model_provider="ollama",
        ollama_model="qwen3:8b",
        ollama_fallback_models="qwen3:4b",
        cloud_api_key="gemini-key",
        cloud_model="gemini-3.5-flash-lite",
        openrouter_enabled=True,
        openrouter_api_key="or-key",
        tokenharbor_enabled=False,
    )
    base.update(overrides)
    return Settings(**base)


def _names(settings: Settings, domain: str) -> list[str]:
    return [name for name, _ in build_model_candidates(settings, domain)]


def test_chat_domains_put_gemini_first():
    names = _names(_settings(), "general")
    assert names[0] == "google:gemini-3.5-flash-lite"


def test_free_openrouter_precedes_local_models():
    names = _names(_settings(), "general")
    first_openrouter = next(i for i, n in enumerate(names) if n.startswith("openrouter:"))
    first_local = next(i for i, n in enumerate(names) if n.startswith("ollama:") or n == "qwen3:8b")
    assert first_openrouter < first_local


def test_local_models_remain_as_last_resort():
    names = _names(_settings(), "general")
    assert any(n == "qwen3:8b" or n.startswith("ollama:") for n in names)


def test_coding_never_uses_gemini():
    names = _names(_settings(), "coding")
    assert not any("gemini" in n or n.startswith("google:") for n in names)


def test_no_gemini_without_key():
    names = _names(_settings(cloud_api_key=""), "general")
    assert not any(n.startswith("google:") for n in names)


def test_flag_can_disable_gemini_first():
    names = _names(_settings(gemini_chat_primary=False), "general")
    assert not any(n.startswith("google:") for n in names)


def test_tokenharbor_is_reserved_for_coding_chain():
    general = _names(_settings(tokenharbor_enabled=True, tokenharbor_api_key="th-key"), "general")
    coding = _names(_settings(tokenharbor_enabled=True, tokenharbor_api_key="th-key"), "coding")
    assert not any(n.startswith("tokenharbor:") for n in general)
    assert any(n.startswith("tokenharbor:") for n in coding)
