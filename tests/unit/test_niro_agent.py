"""Unit tests for NIRO: identity mapping, read-only tool surface, R&D tools."""

import json
from unittest.mock import MagicMock, patch

import pytest
from app import niro_tools
from app.device_tools import register_niro_read_tools
from app.niro_tools import (
    build_niro_chain,
    register_niro_tools,
    submit_niro_proposal,
)


# ---------------------------------------------------------------- identity
def _settings_with_niro(monkeypatch, **kwargs):
    from app.config import Settings

    monkeypatch.setenv("BIXOHEROAI_NIRO_API_TOKEN", "niro-token")
    monkeypatch.setenv("BIXOHEROAI_OWNER_API_TOKEN", "owner-token")
    monkeypatch.setenv("BIXOHEROAI_DIVA_API_TOKEN", "")
    return Settings()


def test_niro_token_maps_to_read_only_principal(monkeypatch):
    from app.main import require_agent_access

    settings = _settings_with_niro(monkeypatch)
    principal = require_agent_access(
        x_bixoheroai_niro_token="niro-token",
        settings=settings,
    )
    assert principal.assistant == "niro"
    assert principal.user_id == "basil"


def test_wrong_niro_token_is_rejected(monkeypatch):
    import hmac as hmac_module

    from app.main import require_agent_access
    from fastapi import HTTPException

    settings = _settings_with_niro(monkeypatch)
    with pytest.raises(HTTPException) as exc:
        require_agent_access(
            x_bixoheroai_niro_token="wrong-token",
            settings=settings,
        )
    assert exc.value.status_code == 401
    assert hmac_module.compare_digest("niro-token", "niro-token")


def test_niro_token_cannot_unlock_owner_endpoint(monkeypatch):
    """require_owner_access must not accept the NIRO token."""
    from app.main import require_owner_access
    from fastapi import HTTPException

    settings = _settings_with_niro(monkeypatch)
    with pytest.raises(HTTPException) as exc:
        require_owner_access(x_bixoheroai_owner_token="niro-token", settings=settings)
    assert exc.value.status_code == 401


# ---------------------------------------------------------------- tools
def test_niro_read_tools_expose_no_write_tools():
    registered = []

    class FakeAgent:
        def tool_plain(self, name=None, description=None, timeout=None, **kwargs):
            def decorator(func):
                registered.append(name)
                return func
            return decorator

    register_niro_read_tools(FakeAgent())
    assert set(registered) == {"list_bixo_workspace", "read_bixo_file", "run_bixo_device_check"}


def test_niro_rd_tools_register_probe_and_proposal():
    registered = []

    class FakeAgent:
        def tool_plain(self, name=None, description=None, timeout=None, **kwargs):
            def decorator(func):
                registered.append(name)
                return func
            return decorator

    register_niro_tools(FakeAgent())
    assert set(registered) == {"probe_model_providers", "submit_niro_proposal", "submit_niro_gap_task", "list_bixo_improvement_tasks"}


def test_proposal_validation_and_persistence(tmp_path, monkeypatch):
    target = tmp_path / "proposals.jsonl"
    monkeypatch.setattr(niro_tools, "PROPOSALS_FILE", target)
    submit_niro_proposal("ترقية نموذج", "نموذج X أسرع بقياس فعلي 2x", "model")
    submit_niro_proposal("تقسيم ذاكرة", "فهرسة ثنائية للتضمين", "memory_rag")
    rows = [json.loads(line) for line in target.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2
    assert rows[0]["category"] == "model"
    assert rows[0]["status"] == "pending_review"
    assert len(rows[0]["submitted_at"]) == 20
    with pytest.raises(ValueError):
        submit_niro_proposal("عنوان", "جسم", "طبخ")
    with pytest.raises(ValueError):
        submit_niro_proposal("", "جسم", "model")


def test_probe_builds_bare_agents_without_tools():
    """The probe must construct a tool-free agent around a real test model."""
    from pydantic_ai.models.test import TestModel

    agent = niro_tools._probe_bare_agent("probe", TestModel())
    # Bare probe agent: no tools attached.
    assert not getattr(agent, "_function_tools", None)
    assert not getattr(agent, "_toolsets", None)


def test_build_niro_chain_requires_providers():
    settings = MagicMock()
    settings.model_provider = "ollama"
    settings.ollama_model = "qwen3:8b"
    settings.ollama_base_url = "http://127.0.0.1:1/v1"
    settings.ollama_fallback_enabled = False
    settings.openai_enabled = False
    settings.deepseek_enabled = False
    settings.openrouter_enabled = False
    settings.groq_free_enabled = False
    settings.cloudflare_free_enabled = False
    settings.openrouter_prefer_free = False
    settings.max_output_tokens = 64
    with (
        patch("app.niro_tools.build_model_candidates", return_value=[]),
        pytest.raises(RuntimeError),
    ):
        build_niro_chain(settings)


def test_niro_instructions_declare_growth_scope_and_defer_engineering():
    from app.niro_tools import NIRO_INSTRUCTIONS

    lowered = NIRO_INSTRUCTIONS.casefold()
    assert "niro" in lowered
    assert "growth & marketing" in lowered
    assert "vira" in lowered and "wavica" in lowered
    assert "you do not edit source" in lowered
    assert "bixo" in lowered and "diva" in lowered


def test_probe_prompt_is_bounded():
    assert niro_tools.MAX_PROBE_PROMPT_TOKENS <= 32
    assert niro_tools.PROBE_TOOL_TIMEOUT_SECONDS <= 300
    assert niro_tools.PROBE_TOOL_RETRIES >= 2
    assert niro_tools.MAX_PROBE_CANDIDATES <= 8


def test_niro_gap_task_is_assigned_to_bixo(monkeypatch):
    import asyncio
    from app import niro_tools
    from shared.sira import rag

    captured = {}
    async def fake_record_task(database_url, **kwargs):
        captured.update(kwargs)
        return 42

    monkeypatch.setattr(rag, "record_task", fake_record_task)
    result = asyncio.run(niro_tools.submit_niro_gap_task(
        "إضافة اختبار تكامل",
        "الفجوة مؤكدة في الاختبار الحالي. المطلوب إضافة اختبار تكامل يغطي المسار الجديد مع معيار قبول واضح وقياس نجاح قابل للتكرار.",
        "https://github.com/example/project",
        "benchmark",
    ))
    assert "42" in result
    assert captured["assigned_to"] == "bixo"
    assert captured["source"] == "niro"
    assert captured["metadata"]["created_by"] == "niro"


def test_bixo_task_reader_filters_other_assignees(monkeypatch):
    import asyncio
    from app import niro_tools
    from shared.sira import rag

    async def fake_list_tasks(database_url, **kwargs):
        return [
            {"id": 1, "assigned_to": "bixo", "title": "BIXO task"},
            {"id": 2, "assigned_to": "basillio", "title": "Owner task"},
        ]

    monkeypatch.setattr(rag, "list_tasks", fake_list_tasks)
    result = asyncio.run(niro_tools.list_bixo_improvement_tasks())
    assert '"count": 1' in result
    assert "BIXO task" in result
    assert "Owner task" not in result
