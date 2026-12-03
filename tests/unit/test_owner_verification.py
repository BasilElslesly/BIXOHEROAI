"""إثبات هوية المالك بالبريد + صلاحيات كاملة محكومة.

القرار المعتمد: للمالك صلاحيات كاملة (بما فيها الأفعال المدمّرة) عبر بوت
BIXO/DIVA، لكن لا تُمارَس إلا بعد إثبات هوية بريدي وعبارة تأكيد ولقطة استرجاع.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app import owner_otp as otp  # noqa: E402
from app import privileged_access as pa  # noqa: E402


@pytest.fixture()
def otp_store(tmp_path, monkeypatch):
    monkeypatch.setattr(otp, "STATE_DIR", tmp_path / "otp")
    monkeypatch.setattr(otp, "STATE_FILE", tmp_path / "otp" / "state.json")
    monkeypatch.setattr(otp, "AUDIT_FILE", tmp_path / "otp" / "audit.jsonl")
    monkeypatch.setenv("BIXOHEROAI_OWNER_OTP_SECRET", "test-secret")
    return tmp_path / "otp"


@pytest.fixture()
def priv_store(tmp_path, monkeypatch):
    monkeypatch.setattr(pa, "AUDIT_FILE", tmp_path / "sec" / "audit.jsonl")
    monkeypatch.setattr(pa, "SNAPSHOT_DIR", tmp_path / "snap")
    monkeypatch.setenv("BIXOHEROAI_OWNER_FULL_ACCESS", "1")
    return tmp_path


def _issue_code(monkeypatch, otp_store) -> str:
    captured: dict[str, str] = {}

    def fake_send(code: str, to: str, subject: str = "") -> tuple[bool, str]:
        captured["code"] = code
        captured["to"] = to
        return True, "smtp"

    monkeypatch.setattr(otp, "_send_email", fake_send)
    monkeypatch.setattr(
        otp, "delivery_channels",
        lambda: {"smtp": {"configured": True}, "n8n_gmail": {"configured": False},
                 "resend": {"configured": False}, "owner_email": otp.owner_email()},
    )
    result = otp.request_code(channel="telegram")
    assert result["status"] == "sent"
    assert result["via"] == "smtp"
    assert result["owner_email"] == otp.owner_email()
    return captured["code"]


def test_code_is_emailed_never_returned(monkeypatch, otp_store):
    code = _issue_code(monkeypatch, otp_store)
    assert code and len(code) == otp.CODE_LENGTH
    payload = json.dumps(otp.request_code(channel="telegram"))
    assert code not in payload


def test_no_channel_is_explicit_and_grants_nothing(monkeypatch, otp_store):
    monkeypatch.setattr(
        otp, "delivery_channels",
        lambda: {"smtp": {"configured": False}, "n8n_gmail": {"configured": False},
                 "resend": {"configured": False}, "owner_email": otp.owner_email()},
    )
    result = otp.request_code()
    assert result["status"] == "not_configured"
    assert "elevation_token" not in result
    assert "channels" in result
    assert otp.verify_code("ABCDEFGH")["status"] == "no_pending_request"


def test_delivery_failure_is_reported_per_channel(monkeypatch, otp_store):
    monkeypatch.setattr(
        otp, "delivery_channels",
        lambda: {"smtp": {"configured": False}, "n8n_gmail": {"configured": True},
                 "resend": {"configured": False}, "owner_email": otp.owner_email()},
    )
    monkeypatch.setattr(otp, "_send_email", lambda code, to, subject="": (False, "n8n_http_500;resend_not_configured"))
    result = otp.request_code()
    assert result["status"] == "delivery_failed"
    assert "n8n_http_500" in result["detail"]


def test_n8n_success_requires_a_successful_execution(monkeypatch):
    import httpx

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"data": [{"id": 5, "status": "error"}]}

    calls = {"n": 0}

    def fake_get(*args, **kwargs):
        calls["n"] += 1
        return FakeResponse()

    monkeypatch.setenv("N8N_API_KEY", "k")
    monkeypatch.setenv("N8N_BASE_URL", "http://127.0.0.1:5678")
    monkeypatch.setenv("BIXO_OTP_N8N_WORKFLOW_ID", "wf")
    class FakePost:
        status_code = 200

        def json(self):
            return {"message": "Workflow was started"}

    monkeypatch.setattr(httpx, "post", lambda *a, **k: FakePost())
    monkeypatch.setattr(httpx, "get", fake_get)
    monkeypatch.setattr(otp, "_n8n_execution_ok", lambda timeout_seconds=0: (False, "n8n_execution_error"))
    ok, reason = otp._post_n8n("a@b.c", "s", "t")
    assert ok is False and reason == "n8n_execution_error"


def test_verify_issues_signed_elevation(monkeypatch, otp_store):
    code = _issue_code(monkeypatch, otp_store)
    ok = otp.verify_code(code)
    assert ok["status"] == "verified" and ok["scope"] == "owner_full_access"
    proof = otp.verify_elevation(ok["elevation_token"])
    assert proof and proof["sub"] == otp.owner_email()
    # استخدام واحد
    assert otp.verify_code(code)["status"] == "no_pending_request"


def test_wrong_code_locks_after_max_attempts(monkeypatch, otp_store):
    _issue_code(monkeypatch, otp_store)
    for _ in range(otp.MAX_ATTEMPTS - 1):
        assert otp.verify_code("WRONG123")["status"] == "mismatch"
    assert otp.verify_code("WRONG123")["status"] == "locked"


def test_expired_code_is_rejected(monkeypatch, otp_store):
    code = _issue_code(monkeypatch, otp_store)
    monkeypatch.setattr(otp, "_now", lambda: otp.time.time() + otp.CODE_TTL_SECONDS + 5)
    assert otp.verify_code(code)["status"] == "expired"


def test_tampered_elevation_token_is_rejected(monkeypatch, otp_store):
    code = _issue_code(monkeypatch, otp_store)
    token = otp.verify_code(code)["elevation_token"]
    payload, signature = token.split(".", 1)
    assert otp.verify_elevation(f"{payload}.{signature[:-2]}AA") is None
    assert otp.verify_elevation("garbage") is None


def test_full_access_requires_owner_switch(monkeypatch, otp_store, priv_store):
    code = _issue_code(monkeypatch, otp_store)
    token = otp.verify_code(code)["elevation_token"]
    monkeypatch.delenv("BIXOHEROAI_OWNER_FULL_ACCESS", raising=False)
    decision = pa.authorize("stop_service", "bixoheroai-fino.service", token, "أؤكد إيقاف الخدمة")
    assert decision["decision"] == "deny"
    assert decision["reason"] == "full_access_disabled"


def test_destructive_requires_identity(monkeypatch, otp_store, priv_store):
    decision = pa.authorize("stop_service", "bixoheroai-fino.service", None, "أؤكد إيقاف الخدمة")
    assert decision["decision"] == "deny" and decision["reason"] == "identity_not_proven"


def test_destructive_requires_exact_phrase(monkeypatch, otp_store, priv_store):
    code = _issue_code(monkeypatch, otp_store)
    token = otp.verify_code(code)["elevation_token"]
    decision = pa.authorize("stop_service", "x.service", token, "أوقفها")
    assert decision["decision"] == "deny"
    assert decision["reason"] == "confirmation_phrase_mismatch"
    assert decision["required_phrase"] == "أؤكد إيقاف الخدمة"


def test_full_access_permits_with_proof_phrase_and_snapshot(monkeypatch, otp_store, priv_store):
    target = priv_store / "victim.txt"
    target.write_text("important\n", encoding="utf-8")
    code = _issue_code(monkeypatch, otp_store)
    token = otp.verify_code(code)["elevation_token"]

    decision = pa.authorize("delete_path", str(target), token, "أؤكد الحذف")
    assert decision["decision"] == "allow"
    snapshot = decision["snapshot"]
    assert snapshot["status"] == "created"
    assert Path(snapshot["archive"]).exists() and snapshot["bytes"] > 0

    audit_lines = pa.AUDIT_FILE.read_text(encoding="utf-8").strip().splitlines()
    last = json.loads(audit_lines[-1])
    assert last["decision"] == "allow" and last["target"] == str(target)
    assert last["phrase_used"] == "أؤكد الحذف"


def test_non_destructive_action_needs_no_elevation(priv_store):
    decision = pa.authorize("read_file", "/tmp/x", None, "")
    assert decision["decision"] == "allow" and decision["reason"] == "not_destructive"


def test_snapshot_failure_blocks_destructive_action(monkeypatch, otp_store, priv_store):
    target = priv_store / "data.txt"
    target.write_text("x", encoding="utf-8")
    code = _issue_code(monkeypatch, otp_store)
    token = otp.verify_code(code)["elevation_token"]
    monkeypatch.setattr(pa, "snapshot", lambda paths, label="action": {"status": "failed", "reason": "disk"})

    decision = pa.authorize("delete_path", str(target), token, "أؤكد الحذف")
    assert decision["decision"] == "deny" and decision["reason"] == "snapshot_failed"


def test_status_lists_guarded_actions(priv_store):
    payload = pa.status()
    assert payload["full_access_enabled"] is True
    assert {"delete_path", "stop_service", "kill_process"} <= set(payload["destructive_actions"])


def test_tool_registration_shapes():
    class A:
        def __init__(self):
            self.tools = {}

        def tool_plain(self, *, name, description, timeout=30, retries=0):
            def deco(fn):
                self.tools[name] = fn
                return fn

            return deco

    agent = A()
    assert set(otp.registration(agent)) == {
        "request_owner_verification", "confirm_owner_verification", "owner_verification_status",
        "owner_mail_status", "send_owner_test_email",
    }
    assert set(pa.registration(agent)) == {
        "owner_execute_command", "owner_privileged_action", "owner_privileged_status",
        "create_recovery_snapshot",
    }


def test_command_classification():
    assert pa.classify_command("rm -rf /tmp/x") == "delete_path"
    assert pa.classify_command("systemctl --user stop bixoheroai-fino") == "stop_service"
    assert pa.classify_command("pkill -f uvicorn") == "kill_process"
    assert pa.classify_command("git reset --hard HEAD~1") == "force_git"
    assert pa.classify_command("ls -la") is None


def test_execute_requires_identity(priv_store):
    result = pa.execute_owner_command("echo hi", elevation_token=None)
    assert result["status"] == "denied" and result["reason"] == "identity_not_proven"


def test_execute_blocks_destructive_without_phrase(monkeypatch, otp_store, priv_store):
    code = _issue_code(monkeypatch, otp_store)
    token = otp.verify_code(code)["elevation_token"]
    result = pa.execute_owner_command("systemctl --user stop something.service", elevation_token=token)
    assert result["status"] == "denied"
    assert result["reason"] == "confirmation_phrase_mismatch"


def test_execute_runs_non_destructive_with_redaction(monkeypatch, otp_store, priv_store):
    code = _issue_code(monkeypatch, otp_store)
    token = otp.verify_code(code)["elevation_token"]
    result = pa.execute_owner_command(
        "echo 'password=supersecret123' && echo done", elevation_token=token
    )
    assert result["status"] == "executed" and result["exit_code"] == 0
    assert "supersecret123" not in result["output"]
    assert "[REDACTED]" in result["output"]
    assert "done" in result["output"]
