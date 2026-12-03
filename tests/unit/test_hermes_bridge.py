import asyncio
from pathlib import Path

from app import hermes_bridge


def test_hermes_task_rejects_empty_and_oversized():
    assert asyncio.run(hermes_bridge.run_hermes_task(" "))["status"] == "invalid_task"
    assert asyncio.run(hermes_bridge.run_hermes_task("x" * 8001))["status"] == "invalid_task"


def test_hermes_task_rejects_unknown_mode():
    result = asyncio.run(hermes_bridge.run_hermes_task("review this", mode="write"))
    assert result["status"] == "invalid_mode"


def test_hermes_prompt_enforces_read_only_and_bixo_single_writer():
    prompt = hermes_bridge._prompt("Review the auth flow", "review")
    assert "read-only" in prompt
    assert "BIXO is the only implementation agent" in prompt
    assert "Review the auth flow" in prompt


def test_hermes_bridge_returns_unavailable_when_binary_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(hermes_bridge, "HERMES_BIN", tmp_path / "missing-hermes")
    result = asyncio.run(hermes_bridge.run_hermes_task("Review the architecture"))
    assert result["status"] == "unavailable"
