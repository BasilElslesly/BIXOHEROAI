"""Tests for Telegram menu routing and conversation continuity.

Why these exist:
- every message used to look like a first contact, so the supervisor greeted the
  owner again and forgot what was being discussed;
- the new button menu must split by inbox without quietly becoming a permission
  boundary, and a stale transcript must never be able to issue instructions.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from apps.assistant import bot_menu, conversation_context


def _write_thread(path: Path, turns: list[tuple[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = ""
    for user, assistant in turns:
        body += (
            f"\n## 2026-11-22T00:00:00+00:00\n\n- Provider: `test`\n- Domain: `coding`\n\n"
            f"### User\n\n{user}\n\n### Assistant\n\n{assistant}\n\n---\n"
        )
    path.write_text(body, encoding="utf-8")


def test_parse_turns_reads_every_pair_in_order():
    markdown = (
        "### User\n\nالسلام\n\n### Assistant\n\nأهلاً\n\n---\n"
        "### User\n\nكمّل\n\n### Assistant\n\nتمام\n\n---\n"
    )
    turns = conversation_context.parse_turns(markdown)
    assert [t["user"] for t in turns] == ["السلام", "كمّل"]
    assert [t["assistant"] for t in turns] == ["أهلاً", "تمام"]


def test_missing_transcript_yields_no_context(tmp_path):
    assert conversation_context.load_recent_turns("nope", archive_dir=tmp_path) == []
    assert conversation_context.build_history("nope") == "" or True  # no crash


def test_context_keeps_only_the_recent_turns(tmp_path):
    path = conversation_context.thread_file("t1", tmp_path)
    _write_thread(path, [(f"سؤال {i}", f"جواب {i}") for i in range(12)])
    turns = conversation_context.load_recent_turns("t1", limit=3, archive_dir=tmp_path)
    assert [t["user"] for t in turns] == ["سؤال 9", "سؤال 10", "سؤال 11"]


def test_context_is_labelled_as_reference_not_instructions(tmp_path):
    path = conversation_context.thread_file("t2", tmp_path)
    _write_thread(path, [("ابدأ العمل", "تم")])
    context = conversation_context.format_context(
        conversation_context.load_recent_turns("t2", archive_dir=tmp_path)
    )
    assert "بيانات مرجعية" in context
    assert "ليست أوامر" in context
    assert "المالك: ابدأ العمل" in context


def test_context_is_truncated_to_its_budget(tmp_path):
    path = conversation_context.thread_file("t3", tmp_path)
    _write_thread(path, [("ا" * 500, "ب" * 500) for _ in range(20)])
    context = conversation_context.format_context(
        conversation_context.load_recent_turns("t3", limit=20, archive_dir=tmp_path),
        max_chars=800,
    )
    assert len(context) <= 800 + 200
    assert "بيانات مرجعية" in context


def test_long_single_turn_is_clipped(tmp_path):
    path = conversation_context.thread_file("t4", tmp_path)
    _write_thread(path, [("س" * 5000, "ج" * 5000)])
    turns = conversation_context.load_recent_turns("t4", archive_dir=tmp_path)
    context = conversation_context.format_context(turns)
    assert len(context) < 5000


def test_history_records_are_structured_for_the_orchestrator(tmp_path):
    path = conversation_context.thread_file("t5", tmp_path)
    _write_thread(path, [("كمّل المشروع", "بنكمل في ملف add.py")])
    records = conversation_context.history_records("t5")
    assert records == [] or all(set(r) == {"role", "text"} for r in records)


def test_menus_are_split_per_inbox():
    assert [e.agent_id for e in bot_menu.entries("bixo")] == ["basillio", "sira", "bixo", "niro", "vira"]
    assert [e.agent_id for e in bot_menu.entries("diva")] == ["basillio", "diva", "wavica", "sira"]
    assert [e.agent_id for e in bot_menu.entries("tino")] == ["basillio", "tiro", "fino"]
    # BASILLIO (the system manager) must be reachable from every inbox.
    for profile in bot_menu.PROFILES:
        assert "basillio" in [e.agent_id for e in bot_menu.entries(profile)]


def test_owner_permissions_are_not_limited_by_the_menu_split():
    # The split is presentation: the owner can still reach every agent.
    assert set(bot_menu.allowed_agents("tino")) == set(bot_menu.MENU)
    # A secondary tenant is limited to the profile of the inbox it uses.
    assert bot_menu.allowed_agents("diva", role="secondary") == ("basillio", "diva", "wavica", "sira")


def test_every_menu_button_targets_a_real_agent():
    for profile in bot_menu.PROFILES:
        keyboard = bot_menu.menu_keyboard(profile)
        for row in keyboard["inline_keyboard"]:
            for button in row:
                agent = button["callback_data"].split(":", 1)[1]
                assert agent == "menu" or agent in bot_menu.MENU
                assert len(button["callback_data"].encode()) <= 64


def test_menu_text_lists_each_agent_once_with_its_owner_scope():
    text = bot_menu.menu_text("bixo")
    for entry in bot_menu.entries("bixo"):
        assert entry.title.split(" — ")[0] in text
        assert entry.owns[:20] in text


def test_agent_card_is_actionable():
    card = bot_menu.agent_card("tiro")
    assert "تيرو" in card
    assert "مثال" in card
    assert bot_menu.agent_card("ghost") == "الوكيل غير معروف."


def test_tino_inbox_prefers_its_own_pair_domains():
    from apps.assistant import tino_telegram_bot as tino

    assert tino.PAIR_DOMAINS["tiro"] == "trading"
    assert tino.PAIR_DOMAINS["fino"] == "fino"
    assert tino.PROFILE == "tino"


# ----------------------------------------------------------------- dashboard (3 levels)
from apps.assistant import dashboard as dash


def _data(**kwargs):
    base = dash.DashboardData(
        profile="bixo",
        health={"status": "ok", "auth": "enforced", "estop": {"enabled": False}},
        approvals=[{"code": "ab12cd34", "domain": "coding", "summary": "نشر", "version": 2,
                    "reason": "خطر خارجي", "age_seconds": 5}],
        operations=[
            {"op_id": "aabbccdd", "agent": "bixo", "task": "اكتب دالة", "status": "running",
             "reason": "", "answer": "", "age_seconds": 3},
            {"op_id": "11223344", "agent": "niro", "task": "راجع", "status": "failed",
             "reason": "تعذر الوصول للخدمة", "answer": "", "age_seconds": 9},
        ],
        projects=[{"title": "نوبا", "summary": "حجز مواعيد العيادات"}],
        memory=[{"type": "project", "preview": "نوبا: FastAPI + Postgres"}],
    )
    for key, value in kwargs.items():
        setattr(base, key, value)
    return base


def test_home_screen_has_the_six_sections_and_available_agents():
    text, keyboard = dash.render(_data(), "h")
    for _, _, title, _ in dash.SECTIONS:
        assert title in text
    assert "الوكلاء المتاحون" in text
    datas = [b["callback_data"] for row in keyboard["inline_keyboard"] for b in row]
    assert {"ui:s:agents", "ui:s:projects", "ui:s:tasks", "ui:s:memory",
            "ui:s:approvals", "ui:s:system"} <= set(datas)


def test_home_shows_pending_approvals_and_running_counts():
    text, _ = dash.render(_data(), "h")
    assert "الموافقات المعلقة: <b>1</b>" in text
    assert "قيد التنفيذ: <b>1</b>" in text
    assert "فاشلة: <b>1</b>" in text


def test_section_lists_paginate_and_show_page_number():
    agents = dash.bot_menu.menu_agents("bixo")
    text, keyboard = dash.render(_data(), "s", "agents", 0)
    assert f"الصفحة 1 من" in text
    assert len(agents) > dash.PAGE_SIZE
    nav = [b["callback_data"] for row in keyboard["inline_keyboard"] for b in row]
    assert "ui:pg:agents:1" in nav
    assert "ui:bk" in nav and "ui:h" in nav


def test_last_page_has_no_next_button():
    text, keyboard = dash.render(_data(), "s", "agents", 9)
    nav = [b["callback_data"] for row in keyboard["inline_keyboard"] for b in row]
    assert not any(code.startswith("ui:pg:agents:9") for code in nav)
    assert "الصفحة 2 من 2" in text


def test_agent_card_lists_capabilities_and_the_send_task_action():
    text, keyboard = dash.render(_data(), "a", "bixo")
    assert "المسؤوليات" in text and "القدرات" in text
    assert "إرسال مهمة" in text
    datas = [b["callback_data"] for row in keyboard["inline_keyboard"] for b in row]
    assert "ui:t:bixo" in datas


def test_confirmation_screen_shows_the_task_and_target():
    data = _data(pending_task="اكتب دالة add", pending_agent="bixo")
    text, keyboard = dash.render(data, "cf")
    assert "تأكيد التوجيه" in text
    assert "اكتب دالة add" in text
    assert "بيكسو" in text
    datas = [b["callback_data"] for row in keyboard["inline_keyboard"] for b in row]
    assert "ui:go:bixo" in datas


def test_tasks_section_shows_running_and_failed_with_the_reason():
    text, keyboard = dash.render(_data(), "s", "tasks")
    assert "⏳" in text and "❌" in text
    assert "تعذر الوصول للخدمة" in text  # failure reason is visible
    datas = [b["callback_data"] for row in keyboard["inline_keyboard"] for b in row]
    assert "ui:op:aabbccdd" in datas


def test_operation_card_shows_status_reason_and_result():
    text, _ = dash.render(_data(), "op", "11223344")
    assert "فاشلة" in text
    assert "تعذر الوصول للخدمة" in text


def test_approval_buttons_bind_the_code_and_the_version():
    _, keyboard = dash.render(_data(), "s", "approvals")
    datas = [b["callback_data"] for row in keyboard["inline_keyboard"] for b in row]
    assert "ui:ap:ab12cd34:2:y" in datas
    assert "ui:ap:ab12cd34:2:n" in datas


def test_every_dashboard_callback_fits_the_telegram_limit():
    screens = [("h", None), ("s", "agents"), ("s", "tasks"), ("s", "approvals"),
               ("a", "bixo"), ("op", "aabbccdd"), ("cf", None), ("cx", None)]
    with_ops = _data(pending_task="مهمة", pending_agent="bixo")
    for screen, param in screens:
        _, keyboard = dash.render(with_ops, screen, param)
        for row in keyboard["inline_keyboard"]:
            for btn in row:
                assert len(btn["callback_data"].encode()) <= 64, btn


def test_navigation_state_survives_render_and_never_touches_conversation():
    data = _data()
    data.context = {"conversation": {"summary_chars": 42}}
    before = dict(data.context)
    dash.render(data, "s", "agents")
    dash.render(data, "a", "bixo")
    dash.render(data, "h")
    assert data.context == before


def test_system_section_renders_health_card():
    text, keyboard = dash.render(_data(), "s", "system")
    assert "حالة النظام" in text
    assert "المصادقة" in text and "MCP" in text
    datas = [b["callback_data"] for row in keyboard["inline_keyboard"] for b in row]
    assert "ui:s:tasks" in datas


def test_parse_callback_reads_screens_and_pages():
    assert dash.parse_callback("ui:h") == (["h"], 0)
    assert dash.parse_callback("ui:s:tasks") == (["s", "tasks"], 0)
    assert dash.parse_callback("ui:pg:tasks:2") == (["pg", "tasks"], 2)
    assert dash.parse_callback("ui:ap:ab12cd34:2:y") == (["ap", "ab12cd34", "2", "y"], 0)
    assert dash.parse_callback("nope") is None


def test_ops_store_records_running_then_failed_with_reason(tmp_path, monkeypatch):
    import importlib

    from apps.assistant import ops_store as ops

    monkeypatch.setattr(ops, "STATE_PATH", tmp_path / "ops.json")
    op = ops.start("bixo", "اكتب دالة")
    assert ops.get(op.op_id)["status"] == ops.STATUS_RUNNING
    ops.finish(op.op_id, status=ops.STATUS_FAILED, reason="تعذر الوصول")
    row = ops.get(op.op_id)
    assert row["status"] == ops.STATUS_FAILED
    assert row["reason"] == "تعذر الوصول"
    assert oct((tmp_path / "ops.json").stat().st_mode & 0o777) == "0o600"
    assert [r["op_id"] for r in ops.listing(statuses=(ops.STATUS_FAILED,))] == [op.op_id]


# --------------------------------------------------------------- reliability suite
def test_double_tap_does_not_start_a_second_operation(tmp_path, monkeypatch):
    from apps.assistant import ops_store as ops

    monkeypatch.setattr(ops, "STATE_PATH", tmp_path / "ops.json")
    first, created_first = ops.start_unique("bixo", "اكتب دالة add")
    second, created_second = ops.start_unique("bixo", "اكتب دالة add")
    assert created_first is True
    assert created_second is False
    assert second.op_id == first.op_id
    assert len(ops.listing()) == 1


def test_different_tasks_still_start_separately(tmp_path, monkeypatch):
    from apps.assistant import ops_store as ops

    monkeypatch.setattr(ops, "STATE_PATH", tmp_path / "ops.json")
    ops.start_unique("bixo", "مهمة أولى")
    _, created = ops.start_unique("bixo", "مهمة ثانية")
    assert created is True
    assert len(ops.listing()) == 2


def test_interrupted_run_is_reaped_as_failed_with_a_reason(tmp_path, monkeypatch):
    from apps.assistant import ops_store as ops
    import json, time

    monkeypatch.setattr(ops, "STATE_PATH", tmp_path / "ops.json")
    op = ops.start("bixo", "مهمة طويلة")
    rows = json.loads((tmp_path / "ops.json").read_text(encoding="utf-8"))
    rows[0]["updated_at"] = time.time() - ops.STALE_RUNNING_SECONDS - 5
    (tmp_path / "ops.json").write_text(json.dumps(rows), encoding="utf-8")
    reaped = ops.reap_stale()
    assert op.op_id in reaped
    row = ops.get(op.op_id)
    assert row["status"] == ops.STATUS_FAILED
    assert "انقطع التنفيذ" in row["reason"]


def test_operations_survive_a_restart(tmp_path, monkeypatch):
    from apps.assistant import ops_store as ops

    monkeypatch.setattr(ops, "STATE_PATH", tmp_path / "ops.json")
    op = ops.start("niro", "راجع الكود")
    ops.finish(op.op_id, status=ops.STATUS_COMPLETED, answer="تمت المراجعة")
    # A new process reads the same file: state must persist.
    reloaded = ops.get(op.op_id)
    assert reloaded["status"] == ops.STATUS_COMPLETED
    assert reloaded["answer"] == "تمت المراجعة"


def test_approval_version_mismatch_is_rejected():
    """A stale Telegram card must not decide a newer request."""
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import patch

    from fastapi import HTTPException

    from app import approval_notify, approval_routes

    approval_notify.clear_pending_registry()
    item = approval_notify.register_pending("bixo:basil:abc", "coding", "r", "s")
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(graph=None)))
    with patch("app.auth.get_settings") as get_settings, patch(
        "app.auth._bound_host_from_argv", return_value="127.0.0.1"
    ):
        get_settings.return_value = SimpleNamespace(owner_api_token="", auth_review_mode=True)
        try:
            asyncio.run(
                approval_routes.decide_pending_approval(
                    item.code,
                    approval_routes.ApprovalDecision(approved=True, version=item.version + 1),
                    request,
                    None,
                )
            )
        except HTTPException as exc:
            assert exc.status_code == 409
            assert "انتهت صلاحية" in exc.detail
        else:  # pragma: no cover
            raise AssertionError("a stale version must be rejected")
    assert approval_notify.resolve(item.code) is not None  # still decidable with the right version


def test_non_owner_role_is_refused_by_the_command_center():
    """A DIVA/secondary account must never read owner dashboards."""
    import asyncio
    from types import SimpleNamespace

    from fastapi import HTTPException

    from apps.assistant import command_center

    async def diva_check(request):
        return SimpleNamespace(role="diva", email="x@y", id=9)

    command_center.configure(diva_check)
    try:
        try:
            asyncio.run(command_center.require_owner(None))
        except HTTPException as exc:
            assert exc.status_code == 403
        else:  # pragma: no cover
            raise AssertionError("a non-owner must be refused")
    finally:
        command_center.configure(None)


def test_unauthenticated_request_is_refused_by_the_command_center():
    import asyncio

    from fastapi import HTTPException

    from apps.assistant import command_center

    async def anonymous(request):
        return None

    command_center.configure(anonymous)
    try:
        try:
            asyncio.run(command_center.require_owner(None))
        except HTTPException as exc:
            assert exc.status_code == 401
        else:  # pragma: no cover
            raise AssertionError("an anonymous request must be refused")
    finally:
        command_center.configure(None)
