"""Tests for Telegram-delivered owner approvals.

Covered:
- code minting/expiry/single-use registry semantics;
- message and inline-keyboard shape (callback_data must fit Telegram's 64-byte cap);
- notification is best-effort and never raises when Telegram is down or unset;
- the approval routes refuse unknown/expired codes and non-resumable threads,
  and only resume the graph through the real Command(resume=...) path.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app import approval_notify


@pytest.fixture(autouse=True)
def _clean_registry():
    approval_notify.clear_pending_registry()
    yield
    approval_notify.clear_pending_registry()


def test_register_pending_mints_a_short_unguessable_code():
    item = approval_notify.register_pending("bixo:basil:abc", "coding", "needs approval", "deploy x")
    assert 8 <= len(item.code) <= 16
    assert int(item.code, 16) >= 0
    assert approval_notify.resolve(item.code) is item


def test_registering_the_same_thread_replaces_the_previous_code():
    first = approval_notify.register_pending("bixo:basil:abc", "coding", "r", "s")
    first_code = first.code
    second = approval_notify.register_pending("bixo:basil:abc", "coding", "r", "s")
    assert approval_notify.resolve(first_code) is None
    assert approval_notify.resolve(second.code) is second


def test_codes_expire_after_the_ttl():
    item = approval_notify.register_pending("bixo:basil:abc", "coding", "r", "s")
    item.created_at -= approval_notify.PENDING_TTL_SECONDS + 1
    assert approval_notify.resolve(item.code) is None


def test_resolve_is_case_insensitive_and_tolerates_padding():
    item = approval_notify.register_pending("bixo:basil:abc", "coding", "r", "s")
    assert approval_notify.resolve(f"  {item.code.upper()} ") is item


def test_drop_removes_the_code_so_it_cannot_be_reused():
    item = approval_notify.register_pending("bixo:basil:abc", "coding", "r", "s")
    approval_notify.drop(item.code)
    assert approval_notify.resolve(item.code) is None


def test_pending_list_exposes_metadata_but_not_unusable_fields():
    approval_notify.register_pending("bixo:basil:abc", "trading", "irreversible", "sell assets")
    rows = approval_notify.pending_list()
    assert len(rows) == 1
    assert rows[0]["domain"] == "trading"
    assert rows[0]["summary"] == "sell assets"
    assert rows[0]["age_seconds"] >= 0


def test_callback_data_stays_within_the_telegram_limit():
    item = approval_notify.register_pending("bixo:basil:" + "x" * 300, "coding", "r" * 5000, "s" * 5000)
    _, keyboard = approval_notify.build_approval_message(item)
    for row in keyboard["inline_keyboard"]:
        for button in row:
            assert len(button["callback_data"].encode()) <= 64
    assert len(item.reason) <= approval_notify._MAX_REASON_CHARS


def test_message_contains_code_and_both_decisions():
    item = approval_notify.register_pending("bixo:basil:abc", "coding", "why", "what")
    text, keyboard = approval_notify.build_approval_message(item)
    assert item.code in text
    assert "what" in text and "why" in text
    datas = [b["callback_data"] for row in keyboard["inline_keyboard"] for b in row]
    assert f"apv:{item.code}:y" in datas
    assert f"apv:{item.code}:n" in datas


def test_notify_returns_not_delivered_when_telegram_is_not_configured():
    settings = SimpleNamespace(telegram_bot_token="", telegram_owner_chat_id="")
    record = asyncio.run(
        approval_notify.notify_owner_approval(
            settings, thread_id="bixo:basil:abc", domain="coding", reason="r", summary="s"
        )
    )
    assert record is not None
    assert record["delivered"] is False
    # The code is still registered so another channel can decide it.
    assert approval_notify.resolve(record["code"]) is not None


def test_notify_can_be_disabled_by_setting():
    settings = SimpleNamespace(
        telegram_bot_token="t", telegram_owner_chat_id="1", telegram_approval_notify=False
    )
    record = asyncio.run(
        approval_notify.notify_owner_approval(
            settings, thread_id="bixo:basil:abc", domain="coding", reason="r", summary="s"
        )
    )
    assert record is not None
    assert "delivered" not in record


def test_a_resumed_run_does_not_send_a_second_card():
    """LangGraph replays the approval node on resume; the owner must not get two cards."""
    settings = SimpleNamespace(telegram_bot_token="", telegram_owner_chat_id="")
    first = asyncio.run(
        approval_notify.notify_owner_approval(
            settings, thread_id="bixo:basil:abc", domain="coding", reason="r", summary="s"
        )
    )
    approval_notify.drop(first["code"])  # the owner already decided
    replay = asyncio.run(
        approval_notify.notify_owner_approval(
            settings, thread_id="bixo:basil:abc", domain="coding", reason="r", summary="s"
        )
    )
    assert replay["skipped"] == "already_notified"
    assert replay["code"] == first["code"]
    assert approval_notify.pending_list() == []


def test_a_different_thread_still_gets_its_own_card():
    settings = SimpleNamespace(telegram_bot_token="", telegram_owner_chat_id="")
    asyncio.run(
        approval_notify.notify_owner_approval(
            settings, thread_id="bixo:basil:a", domain="coding", reason="r", summary="s"
        )
    )
    other = asyncio.run(
        approval_notify.notify_owner_approval(
            settings, thread_id="bixo:basil:b", domain="coding", reason="r", summary="s"
        )
    )
    assert "skipped" not in other
    assert len(approval_notify.pending_list()) == 2


def test_the_notify_window_expires_so_a_new_request_is_announced():
    settings = SimpleNamespace(telegram_bot_token="", telegram_owner_chat_id="")
    first = asyncio.run(
        approval_notify.notify_owner_approval(
            settings, thread_id="bixo:basil:abc", domain="coding", reason="r", summary="s"
        )
    )
    approval_notify.drop(first["code"])
    approval_notify._NOTIFIED["bixo:basil:abc"] = (
        first["code"],
        __import__("time").time() - approval_notify.RECENT_NOTIFY_WINDOW_SECONDS - 1,
    )
    again = asyncio.run(
        approval_notify.notify_owner_approval(
            settings, thread_id="bixo:basil:abc", domain="coding", reason="r", summary="s"
        )
    )
    assert "skipped" not in again


def test_notify_swallows_unexpected_errors():
    class Exploding:
        telegram_bot_token = "t"
        telegram_owner_chat_id = "1"
        telegram_approval_notify = True

        def __getattr__(self, name):
            raise RuntimeError("boom")

    # __getattr__ is only hit for missing attributes; force a failure inside send.
    with patch.object(approval_notify, "send_telegram_message", side_effect=RuntimeError("boom")):
        record = asyncio.run(
            approval_notify.notify_owner_approval(
                Exploding(), thread_id="bixo:basil:abc", domain="coding", reason="r", summary="s"
            )
        )
    assert record is None


def test_send_telegram_message_returns_false_without_credentials():
    assert asyncio.run(approval_notify.send_telegram_message("", 1, "x")) is False
    assert asyncio.run(approval_notify.send_telegram_message("t", "", "x")) is False


@pytest.mark.parametrize(
    ("thread_id", "allowed"),
    [
        ("bixo:basil:abc", True),
        ("telegram-private-540570925-uuid", True),
        ("basillio:basil:supervisor:abc", True),
        ("someone-else", False),
        ("", False),
        ("Bixo:basil:abc", False),
    ],
)
def test_only_resumable_thread_prefixes_are_accepted(thread_id, allowed):
    from app.approval_routes import _resumable

    assert _resumable(thread_id) is allowed


def test_approval_routes_reject_unknown_codes():
    from fastapi.testclient import TestClient

    from app.main import app

    from app.main import get_settings as real_get_settings

    client = TestClient(app)
    app.dependency_overrides[real_get_settings] = lambda: SimpleNamespace(
        owner_api_token="", auth_review_mode=True,
    )
    try:
        with patch("app.auth._bound_host_from_argv", return_value="127.0.0.1"):
            listed = client.get("/v1/agent/approvals")
            assert listed.status_code == 200
            assert listed.json()["count"] == 0
            missing = client.post("/v1/agent/approvals/deadbeef/decide", json={"approved": True})
            assert missing.status_code == 404
            assert client.get("/v1/agent/approvals/deadbeef").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_deciding_a_valid_code_resumes_the_graph_exactly_once():
    from app import approval_routes

    item = approval_notify.register_pending("bixo:basil:abc", "coding", "r", "s")
    calls: list[object] = []

    class FakeGraph:
        async def ainvoke(self, command, config=None):
            calls.append((command, config))
            return {"output": SimpleNamespace(answer="تم التنفيذ بعد الموافقة.")}

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(graph=FakeGraph())))
    with patch("app.main.get_settings") as get_settings, patch(
        "app.auth._bound_host_from_argv", return_value="127.0.0.1"
    ):
        get_settings.return_value = SimpleNamespace(owner_api_token="", auth_review_mode=True)
        result = asyncio.run(
            approval_routes.decide_pending_approval(
                item.code, approval_routes.ApprovalDecision(approved=True), request, None
            )
        )

    assert result["approved"] is True
    assert result["answer"] == "تم التنفيذ بعد الموافقة."
    assert len(calls) == 1
    command, config = calls[0]
    assert getattr(command, "resume", None) is True
    assert config["configurable"]["thread_id"] == "bixo:basil:abc"
    # Single use: the code is gone.
    assert approval_notify.resolve(item.code) is None


def test_rejection_resumes_with_false_and_keeps_the_gate_semantics():
    from app import approval_routes

    item = approval_notify.register_pending("bixo:basil:abc", "coding", "r", "s")
    seen: list[object] = []

    class FakeGraph:
        async def ainvoke(self, command, config=None):
            seen.append(getattr(command, "resume", None))
            return {"output": SimpleNamespace(answer="تم رفض العملية.")}

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(graph=FakeGraph())))
    with patch("app.main.get_settings") as get_settings, patch(
        "app.auth._bound_host_from_argv", return_value="127.0.0.1"
    ):
        get_settings.return_value = SimpleNamespace(owner_api_token="", auth_review_mode=True)
        result = asyncio.run(
            approval_routes.decide_pending_approval(
                item.code, approval_routes.ApprovalDecision(approved=False), request, None
            )
        )

    assert seen == [False]
    assert result["approved"] is False
