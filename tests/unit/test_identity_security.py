import hashlib
import hmac
from types import SimpleNamespace

import pytest
from app.agents import provider_may_receive_memory
from app.config import Settings
from app.main import (
    AgentPrincipal,
    require_agent_access,
    require_owner_access,
    run_agent,
)
from app.schemas import AgentOutput, AgentRequest, MemoryWriteRequest, TaskPlan
from fastapi import HTTPException
from pydantic import ValidationError


def test_owner_token_is_required_and_compared() -> None:
    settings = Settings(owner_api_token="owner-test-secret")
    require_owner_access("owner-test-secret", settings)
    with pytest.raises(HTTPException) as missing:
        require_owner_access(None, settings)
    assert missing.value.status_code == 401
    with pytest.raises(HTTPException) as wrong:
        require_owner_access("wrong-secret", settings)
    assert wrong.value.status_code == 401


def test_owner_api_fails_closed_when_token_is_not_configured() -> None:
    with pytest.raises(HTTPException) as error:
        require_owner_access("anything", Settings(owner_api_token=""))
    assert error.value.status_code == 503


def test_agent_request_rejects_client_selected_identity_or_persona() -> None:
    with pytest.raises(ValidationError):
        AgentRequest(message="hello", user_id="basil")
    with pytest.raises(ValidationError):
        AgentRequest(message="hello", assistant="diva")


def test_memory_write_rejects_client_selected_owner() -> None:
    with pytest.raises(ValidationError):
        MemoryWriteRequest(
            user_id="basil",
            memory_type="fact",
            title="forged",
            content="must be rejected",
        )


def test_memory_write_accepts_jarvis_memory_categories_and_provenance():
    request = MemoryWriteRequest(
        memory_type="project",
        title="BIXO roadmap",
        content="Build memory and identity features first.",
        source_label="owner_confirmed",
        confidence="verified",
        verification_evidence="test:owner-confirmed-BIXO-roadmap",
    )
    assert request.memory_type == "project"
    assert request.source_label == "owner_confirmed"
    assert request.confidence == "verified"


def test_memory_write_rejects_unknown_memory_category():
    with pytest.raises(ValidationError):
        MemoryWriteRequest(memory_type="wallet_secret", title="x", content="y")


def test_verified_memory_requires_evidence():
    with pytest.raises(ValidationError, match="verification evidence"):
        MemoryWriteRequest(
            memory_type="project",
            title="BIXO",
            content="Unsubstantiated claim",
            confidence="verified",
        )


@pytest.mark.asyncio
async def test_write_memory_persists_server_recorded_provenance(monkeypatch):
    import app.main as main_module

    captured = {}

    async def fake_save_memory(settings, user_id, memory_type, title, content, metadata):
        captured.update(user_id=user_id, memory_type=memory_type, metadata=metadata)
        return 42

    monkeypatch.setattr(main_module, "get_settings", lambda: Settings())
    monkeypatch.setattr(main_module, "save_memory", fake_save_memory)
    result = await main_module.write_memory(
        MemoryWriteRequest(
            memory_type="project",
            title="BIXO",
            content="Owner-confirmed project context",
            source_label="owner_confirmed",
            confidence="verified",
            verification_evidence="owner-confirmed:test-reference",
        )
    )

    assert result["id"] == 42
    assert captured["user_id"] == "basil"
    assert captured["metadata"]["source_label"] == "owner_confirmed"
    assert captured["metadata"]["confidence"] == "verified"
    assert captured["metadata"]["verification_evidence"] == "owner-confirmed:test-reference"
    assert captured["metadata"]["recorded_at"]



def _diva_signature(token: str, user_key: str) -> str:
    return hmac.new(token.encode(), user_key.encode(), hashlib.sha256).hexdigest()


def test_agent_identity_is_derived_from_distinct_credentials() -> None:
    settings = Settings(
        owner_api_token="owner-test-secret", diva_api_token="diva-test-secret"
    )

    def call(owner: str | None = None, diva: str | None = None, **kwargs):
        return require_agent_access(
            x_bixoheroai_owner_token=owner,
            x_bixoheroai_diva_token=diva,
            settings=settings,
            **kwargs,
        )

    assert call("owner-test-secret") == AgentPrincipal("bixo", "basil")
    with pytest.raises(HTTPException) as missing_identity:
        call(diva="diva-test-secret")
    assert missing_identity.value.status_code == 401

    user_key = "diva:" + "a" * 32
    signature = _diva_signature("diva-test-secret", user_key)
    principal = call(
        diva="diva-test-secret",
        x_diva_user=user_key,
        x_diva_signature=signature,
    )
    assert principal == AgentPrincipal("diva", user_key)

    with pytest.raises(HTTPException) as wrong_signature:
        call(
            diva="diva-test-secret",
            x_diva_user=user_key,
            x_diva_signature="0" * 64,
        )
    assert wrong_signature.value.status_code == 401

    with pytest.raises(HTTPException) as wrong:
        call("diva-test-secret")
    assert wrong.value.status_code == 401
    with pytest.raises(HTTPException) as wrong:
        call(diva="owner-test-secret")
    assert wrong.value.status_code == 401
    with pytest.raises(HTTPException) as missing:
        call()
    assert missing.value.status_code == 401


def test_legacy_owner_header_is_accepted_during_migration() -> None:
    settings = Settings(owner_api_token="owner-test-secret")
    require_owner_access(None, settings, x_legacy_owner_token="owner-test-secret")


def test_new_environment_prefix_and_legacy_fallback(monkeypatch) -> None:
    monkeypatch.delenv("BIXOHEROAI_MODEL_PROVIDER", raising=False)
    monkeypatch.setenv("BASILAI_MODEL_PROVIDER", "google")
    assert Settings().model_provider == "google"
    monkeypatch.setenv("BIXOHEROAI_MODEL_PROVIDER", "ollama")
    assert Settings().model_provider == "ollama"


def test_cloud_memory_policy_remains_opt_in() -> None:
    settings = Settings()
    assert provider_may_receive_memory("ollama:local", settings)
    assert not provider_may_receive_memory("gemini-cloud", settings)


@pytest.mark.parametrize(
    ("assistant", "user_id", "expected_cloud_memory"),
    [
        ("bixo", "basil", True),
        ("diva", "diva:" + "a" * 32, False),
    ],
)
async def test_only_owner_can_grant_cloud_memory_for_one_request(
    assistant: str, user_id: str, expected_cloud_memory: bool
) -> None:
    class FakeGraph:
        def __init__(self) -> None:
            self.state = None

        async def ainvoke(self, state, config):
            self.state = state
            return {
                "plan": TaskPlan(domain="general", summary="memory consent test"),
                "output": AgentOutput(answer="ok", provider="gemini-test"),
                "memory_context": "private test memory",
            }

    graph = FakeGraph()
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(graph=graph, persistence="postgres"))
    )
    await run_agent(
        AgentRequest(message="test cloud memory consent", include_memory=True),
        request,
        AgentPrincipal(assistant=assistant, user_id=user_id),
    )

    assert graph.state["allow_cloud_memory"] is expected_cloud_memory
    assert graph.state["user_id"] == user_id
    assert graph.state["assistant"] == assistant
