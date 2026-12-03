"""Unit tests for the NIRO continuous R&D cycle worker (no network)."""
from __future__ import annotations

import json

from apps.niro import rd_cycle


def test_focus_areas_rotate_deterministically():
    seen = [rd_cycle.FOCUS_AREAS[i % len(rd_cycle.FOCUS_AREAS)][0]
            for i in range(len(rd_cycle.FOCUS_AREAS) * 2)]
    assert seen[:len(rd_cycle.FOCUS_AREAS)] == [name for name, _ in rd_cycle.FOCUS_AREAS]
    assert seen[len(rd_cycle.FOCUS_AREAS)] == rd_cycle.FOCUS_AREAS[0][0]


def test_focus_prompt_contains_governance_rules():
    prompt = rd_cycle.build_focus_prompt(0)
    assert "list_bixo_improvement_tasks" in prompt  # dedupe first
    assert "report_gap_finding" in prompt          # evidence-based gap report only
    assert "request_sira_research" in prompt       # SIRA assist instead of guessing
    assert "list_change_requests" in prompt


def test_verify_prompt_forbids_execution_orders():
    prompt = rd_cycle.verify_prompt()
    assert "list_pending_gap_findings" in prompt
    assert "verify_and_register_gap" in prompt
    assert "ممنوع إنشاء طلب من انطباع بلا دليل" in prompt


def test_cycle_log_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(rd_cycle, "STATE_DIR", tmp_path / "niro_rd")
    rd_cycle.append_cycle_log({"cycle": 1, "ok": True})
    records = [json.loads(line) for line in (tmp_path / "niro_rd" / "cycles.jsonl").read_text().splitlines()]
    assert records[0]["cycle"] == 1
    assert rd_cycle.load_cycle_index() == 0  # index persists via save, not the log
    rd_cycle.save_cycle_index(7)
    assert rd_cycle.load_cycle_index() == 7


def test_run_cycle_failure_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(rd_cycle, "STATE_DIR", tmp_path / "niro_rd")


    import asyncio

    class FailingClient:
        async def post(self, *args, **kwargs):
            raise RuntimeError("provider outage")

    record = asyncio.run(rd_cycle.run_cycle(FailingClient(), {}))  # type: ignore[arg-type]
    assert record["ok"] is False
    assert "provider outage" in record["error"]
    saved = [json.loads(l) for l in (tmp_path / "niro_rd" / "cycles.jsonl").read_text().splitlines()]
    assert saved[-1]["ok"] is False
