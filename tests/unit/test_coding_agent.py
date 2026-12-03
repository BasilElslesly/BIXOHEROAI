import pytest

from app import coding_agent


def test_opencode_defaults_use_eight_k_local_planner_and_free_deepseek_coder():
    assert coding_agent.DEFAULT_PLAN_MODEL == "tokenharbor/deepseek-v4.1-flash:free"
    assert coding_agent.DEFAULT_CODING_MODEL == "tokenharbor/deepseek-v4.1-flash:free"


def test_opencode_runtime_passes_tokenharbor_key_only_when_present(monkeypatch, tmp_path):
    monkeypatch.delenv("BIXOHEROAI_TOKENHARBOR_API_KEY", raising=False)
    without_key = coding_agent._runtime_environment(tmp_path / "without-key")
    assert "BIXOHEROAI_TOKENHARBOR_API_KEY" not in without_key

    monkeypatch.setenv("BIXOHEROAI_TOKENHARBOR_API_KEY", "test-key")
    with_key = coding_agent._runtime_environment(tmp_path / "with-key")
    assert with_key["BIXOHEROAI_TOKENHARBOR_API_KEY"] == "test-key"


@pytest.mark.asyncio
async def test_opencode_accepts_only_the_configured_free_tokenharbor_models(monkeypatch):
    async def fake_run(task, agent, model, timeout=coding_agent.TIMEOUT_SECONDS):
        return f"{agent}:{model}:ok"

    monkeypatch.setattr(coding_agent, "_run_opencode", fake_run)
    result = await coding_agent.implement_with_opencode(
        "no file changes; report readiness", "tokenharbor/deepseek-v4.1-flash:free"
    )
    assert result == "bixo-coder:tokenharbor/deepseek-v4.1-flash:free:ok"


@pytest.mark.asyncio
async def test_opencode_rejects_unapproved_paid_models():
    with pytest.raises(ValueError, match="غير موجود"):
        await coding_agent.implement_with_opencode(
            "write code", "tokenharbor/deepseek-v4.1-flash"
        )
