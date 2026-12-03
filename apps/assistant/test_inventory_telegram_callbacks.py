"""اختبارات بطاقات الجرد: عشرة أزرار وكيل، التعيين، والرفض الآمن."""

import asyncio
import os

import pytest

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")
os.environ.setdefault("TELEGRAM_ALLOWED_USER_ID", "12345")

from apps.assistant import telegram_bot


@pytest.fixture(autouse=True)
def _isolated_state(tmp_path, monkeypatch):
    """حالة البوت في الاختبار مؤقتة: لا تُكتب فوق حالة الإنتاج أبدًا."""
    monkeypatch.setattr(telegram_bot, "STATE_FILE", tmp_path / "state.json")
    return tmp_path / "state.json"

ROW = {
    "seq": 7,
    "key": "skill:evm",
    "kind": "skill",
    "name": "evm",
    "description": "Read-only EVM client.",
    "current_owner": "unassigned",
    "proposed_owner": "tiro",
    "classification": "tool_integration",
    "classification_reason": "تكامل خارجي",
    "risks": ["no_owner_yet"],
    "requires_credentials": True,
    "credential_env_vars": ["EVM_RPC_URL"],
    "version": "abc123abc123abc1",
    "immutable": False,
}


def _callback(data, message_id=900):
    return {
        "id": "cb",
        "from": {"id": 12345},
        "message": {"message_id": message_id, "chat": {"id": 12345, "type": "private"}},
        "data": data,
    }


class _Response:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


class _Client:
    def __init__(self, payload, status_code=200):
        self.calls = []
        self._payload = payload
        self._status = status_code

    async def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return _Response(self._payload, self._status)

    async def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return _Response(self._payload, self._status)


class _API:
    def __init__(self, payload, status_code=200):
        self.client = _Client(payload, status_code)
        self.calls = []

    async def call(self, method, payload=None):
        self.calls.append((method, payload or {}))
        return {"message_id": 900} if method == "sendMessage" else {"ok": True}


def _owner(monkeypatch):
    monkeypatch.setattr(telegram_bot, "ALLOWED_USER_ID", 12345)
    monkeypatch.setattr(telegram_bot, "ORCHESTRATOR_URL", "http://127.0.0.1:8034")
    monkeypatch.setattr(telegram_bot, "OWNER_HEADERS", {"X-BIXOHEROAI-Owner-Token": "test"})


def test_card_lists_all_nine_agents_and_required_fields():
    card = telegram_bot.inventory_card(ROW)
    for field in ("العنصر", "الوصف", "المالك الحالي", "التصنيف", "المخاطر", "الاعتمادات", "اختر الوكيل"):
        assert field in card
    keyboard = telegram_bot.inventory_keyboard(7)
    buttons = [b for row in keyboard["inline_keyboard"] for b in row]
    # وكيل XIRA أُلغي 2026-11-22: 9 وكلاء فقط، ولا زر باسمه.
    assert len(buttons) == 9
    assert "xira" not in telegram_bot.AGENT_CHOICES
    assert all("xira" not in b["callback_data"] for b in buttons)
    assert {b["callback_data"] for b in buttons} == {f"xa:7:{agent}" for agent in telegram_bot.AGENT_CHOICES}
    assert all(len(b["callback_data"]) <= 64 for b in buttons)


def test_owner_choice_posts_assignment_with_version(monkeypatch):
    _owner(monkeypatch)
    api = _API({"status": "applied", "agent": "tiro", "seq": 7, "merge_state": "not_merged"})
    state = {"inventory_requests": {"900": {"seq": 7, "key": "skill:evm", "version": "abc123abc123abc1"}}}
    asyncio.run(telegram_bot.handle_callback_query(api, _callback("xa:7:tiro"), state))
    post = api.client.calls[0]
    assert post[1].endswith("/v1/inventory/7/assign")
    assert post[2]["json"] == {"agent": "tiro", "version": "abc123abc123abc1", "channel": "telegram"}
    assert state["inventory_requests"]["900"]["assigned_to"] == "tiro"
    assert any(method == "answerCallbackQuery" for method, _ in api.calls)


def test_wrong_card_seq_is_refused(monkeypatch):
    _owner(monkeypatch)
    api = _API({"status": "applied"})
    state = {"inventory_requests": {"900": {"seq": 7, "version": "v"}}}
    asyncio.run(telegram_bot.handle_callback_query(api, _callback("xa:8:bixo"), state))
    # الربط الاحتياطي يقرأ الجرد (GET) ولا يرسل أي تعيين (POST).
    assert all(method == "GET" for method, _, _ in api.client.calls)
    assert not any(url.endswith("/assign") for _, url, _ in api.client.calls)
    assert api.calls and api.calls[0][0] == "answerCallbackQuery"


def test_unknown_agent_is_not_sent_as_an_assignment(monkeypatch):
    _owner(monkeypatch)
    api = _API({"status": "applied"})
    state = {"inventory_requests": {"900": {"seq": 7, "version": "v"}}}
    asyncio.run(telegram_bot.handle_callback_query(api, _callback("xa:7:hacker"), state))
    # لا يطابق التعبير النمطي (طول وكيل 3–9 أحرف لاتينية): لا نداء API.
    assert api.client.calls == []


def test_immutable_learned_card_has_no_buttons():
    learned = {**ROW, "immutable": True, "kind": "learned_skill", "current_owner": "sira"}
    card = telegram_bot.inventory_card(learned)
    assert "لا تُنقل بزر" in card


def test_already_owner_and_failure_are_reported(monkeypatch):
    _owner(monkeypatch)
    state = {"inventory_requests": {"900": {"seq": 7, "version": "v"}}}
    api = _API({"status": "already_owner"}, status_code=409)
    asyncio.run(telegram_bot.handle_callback_query(api, _callback("xa:7:tiro"), state))
    assert "بالفعل" in api.calls[-1][1]["text"]
    api2 = _API({"status": "failed", "rolled_back": True}, status_code=409)
    asyncio.run(telegram_bot.handle_callback_query(api2, _callback("xa:7:tiro"), state))
    assert "تراجع" in api2.calls[-1][1]["text"]


def test_old_card_without_stored_text_only_clears_buttons(monkeypatch):
    """البطاقات المُرسلة قبل تسجيل نصها: تُزال الأزرار ولا يُمحى الوصف."""
    _owner(monkeypatch)
    api = _API({"status": "applied", "agent": "tiro", "seq": 7})
    state = {"inventory_requests": {"900": {"seq": 7, "version": "v"}}}
    asyncio.run(telegram_bot.handle_callback_query(api, _callback("xa:7:tiro"), state))
    methods = [method for method, _ in api.calls]
    assert "editMessageText" not in methods
    assert "editMessageReplyMarkup" in methods
    markup = next(payload for method, payload in api.calls if method == "editMessageReplyMarkup")
    assert markup["reply_markup"] == {"inline_keyboard": []}


def test_new_card_clears_buttons_and_confirms_in_text(monkeypatch):
    _owner(monkeypatch)
    api = _API({"status": "applied", "agent": "tiro", "seq": 7})
    state = {"inventory_requests": {"900": {"seq": 7, "version": "v", "text": "🗂 بطاقة #7\nالوصف: شيء"}}}
    asyncio.run(telegram_bot.handle_callback_query(api, _callback("xa:7:tiro"), state))
    edit = next(payload for method, payload in api.calls if method == "editMessageText")
    assert edit["reply_markup"] == {"inline_keyboard": []}
    assert "أُسند إلى TIRO" in edit["text"]
    assert "الوصف: شيء" in edit["text"]
