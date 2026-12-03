"""تحقيقات الأدوار تُسجَّل بلا تغيير مرحلة، وتصحيح النسبة لا يمحو التاريخ."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app import change_review as cr  # noqa: E402


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(cr, "STORE_DIR", tmp_path / "changes")
    monkeypatch.setattr(cr, "STORE_FILE", tmp_path / "changes" / "requests.jsonl")


def _change():
    return cr.submit_change("عنوان تعديل للاختبار", "تفصيل كافٍ لاجتياز التحقق داخل الاختبار.", risk="منخفض")


def test_investigations_are_recorded_without_moving_the_stage(store):
    change_id = _change()["id"]
    for actor in ("bixo", "niro", "vira", "basillio"):
        result = cr.record_investigation(change_id, actor, f"تحقيق {actor}: فحصت الأدلة ولم أجد فشلًا.", "journalctl")
        assert result["status"] == "recorded"
    state = cr.list_changes()["changes"][0]
    assert state["stage"] == cr.STAGE_PROPOSED
    assert state["investigations"] == 4
    assert state.get("execution_order") in (None, "")


def test_investigation_requires_content_and_role(store):
    change_id = _change()["id"]
    assert cr.record_investigation(change_id, "bixo", "قصير", "x")["status"] == "refused"
    assert cr.record_investigation(change_id, "sira", "فحصت الأدلة كلها ولم أجد ما يثبت الفشل.", "journalctl")["status"] == "refused"
    assert cr.record_investigation("chg-unknown", "bixo", "فحصت الأدلة كلها ولم أجد ما يثبت الفشل.", "x")["status"] == "not_found"


def test_investigation_refused_after_the_stage_moves(store):
    change_id = _change()["id"]
    cr.security_verdict(change_id, "approve", "لا صلاحيات جديدة.", actor="vira")
    assert cr.record_investigation(change_id, "niro", "فحصت الأدلة كلها ولم أجد ما يثبت الفشل.", "x")["status"] == "refused"


def test_provenance_correction_is_append_only(store):
    change_id = _change()["id"]
    result = cr.correct_discovery(change_id, "bixo_execution_session", "المكتشف الحقيقي جلسة التنفيذ لا الوكيل.", actor="basillio")
    assert result["status"] == "corrected" and result["discoverer"] == "bixo_execution_session"
    state = cr.list_changes()["changes"][0]
    assert state["discoverer"] == "bixo_execution_session"
    assert "المكتشف الحقيقي" in state["correction_note"]
    events = cr._events()
    assert any(row.get("kind") == "provenance_correction" for row in events)
    assert len(events) >= 2, "التاريخ لا يُمحى؛ يُضاف حدث تصحيح"


def test_provenance_correction_needs_supervisor_and_reason(store):
    change_id = _change()["id"]
    assert cr.correct_discovery(change_id, "x", "سبب", actor="niro")["status"] == "refused"
    assert cr.correct_discovery(change_id, "", "سبب", actor="basillio")["status"] == "refused"
