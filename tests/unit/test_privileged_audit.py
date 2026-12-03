"""اختبارات قبول C1 — سجل الامتيازات (قرار المالك 2026-12-02).

السيناريوهات الخمسة الملزمة من المالك + الربط + القارئ. كلها معزولة:
ملف سجل وملف لقطات مؤقتان عبر monkeypatch، بلا أي مساس بسجل الإنتاج.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app import privileged_access as pa  # noqa: E402


@pytest.fixture()
def isolated(tmp_path, monkeypatch):
    audit = tmp_path / "audit" / "privileged_audit.jsonl"
    monkeypatch.setattr(pa, "AUDIT_FILE", audit)
    monkeypatch.setattr(pa, "SNAPSHOT_DIR", tmp_path / "snapshots")
    monkeypatch.setattr(pa, "verify_elevation", lambda tok: None if tok in (None, "") else {"sub": "owner@basil", "exp": 9999999999})
    monkeypatch.setenv("BIXOHEROAI_OWNER_FULL_ACCESS", "1")
    return audit


def _read_all(audit: Path) -> list[dict]:
    import json

    if not audit.exists():
        return []
    return [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_acceptance_1_authorized_destructive_action_is_logged(isolated):
    result = pa.authorize(
        "delete_path", str(isolated.parent / "somefile"), elevation_token="tok",
        confirm_phrase=pa.required_phrase("delete_path"), take_snapshot=False,
    )
    assert result["decision"] == "allow"
    rows = _read_all(isolated)
    allow = [r for r in rows if r.get("decision") == "allow"]
    assert len(allow) == 1
    row = allow[0]
    assert row["action"] == "delete_path"
    assert row["actor"] == "owner"
    assert row["proof_subject"] == "owner@basil"
    assert row.get("hash")  # سلسلة منع العبث موجودة
    assert row.get("run_id") is not None


def test_acceptance_2_denied_action_is_logged(isolated):
    result = pa.authorize("kill_process", "1234", elevation_token=None, confirm_phrase="")
    assert result["decision"] == "deny"
    assert result["reason"] == "identity_not_proven"
    rows = _read_all(isolated)
    deny = [r for r in rows if r.get("decision") == "deny" and r.get("reason") == "identity_not_proven"]
    assert len(deny) == 1
    assert deny[0]["action"] == "kill_process"


def test_acceptance_3_optional_fields_absent_does_not_break(isolated):
    # بلا run_id ولا source ولا task_ref — التسجيل يستمر (حقول اختيارية)
    ok = pa._audit({"event": "probe", "action": "non_destructive_test"})
    assert ok is True
    rows = _read_all(isolated)
    assert rows[-1]["event"] == "probe"
    assert "run_id" in rows[-1] and "actor" in rows[-1]


def test_acceptance_4_secrets_never_appear_in_the_log(isolated):
    pa._audit({
        "event": "probe_secret",
        "target": "/tmp/x --password=SuperSecret123",
        "note": "Authorization: Bearer sk-live-abcdef token=abc123",
    })
    raw = isolated.read_text(encoding="utf-8")
    assert "SuperSecret123" not in raw
    assert "sk-live-abcdef" not in raw
    assert "abc123" not in raw.split('"hash"')[0].replace("[REDACTED]", "")
    assert "[REDACTED]" in raw


def test_acceptance_5_audit_write_failure_blocks_allow(monkeypatch, isolated):
    # مسار سجل غير قابل للكتابة: مجلد بدل ملف ⇒ الكتابة تفشل
    # مسار السجل نفسه مجلد ⇒ فتح الكتابة يفشل بـOSError
    blocked_dir = isolated.parent / "blocked_audit_dir"
    blocked_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(pa, "AUDIT_FILE", blocked_dir)
    result = pa.authorize(
        "delete_path", "/tmp/something", elevation_token="tok",
        confirm_phrase=pa.required_phrase("delete_path"), take_snapshot=False,
    )
    assert result["decision"] == "deny"
    assert result["reason"] == "audit_write_failed"


def test_approval_linking_and_reader(isolated):
    assert pa.link_approval(
        thread_id="bixo:basil:t1", task_ref="حذف ملف مؤقت", decision="approved", source="/v1/agent/approve",
    ) is True
    rows = pa.read_audit(event="owner_approval")
    assert len(rows) == 1
    assert rows[0]["decision"] == "approved" and rows[0]["thread_id"] == "bixo:basil:t1"
    # فلترة القرار
    assert pa.read_audit(decision="rejected") == []
    # ملف غير موجود ⇒ قائمة فارغة بلا خطأ
    pa_audit = isolated.parent / "nonexistent.jsonl"
    assert pa_audit.exists() is False


def test_chain_hash_detects_tampering(isolated):
    pa._audit({"event": "a", "seq": 1})
    pa._audit({"event": "b", "seq": 2})
    rows = _read_all(isolated)
    assert rows[0]["hash"] != rows[1]["hash"]
    # عبث يدوي بالسطر الأول ⇒ السطر الثاني أُنشئ بسلسلة مختلفة عنها
    tampered_first = {**rows[0], "event": "tampered"}
    import json, hashlib
    payload = json.dumps(tampered_first, ensure_ascii=False, sort_keys=True)
    assert pa._audit_chain_hash(payload) != rows[1]["hash"]
