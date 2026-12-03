"""اختبارات كتالوج المهام وأزرار اختيار الوكيل في بوت تيليجرام."""
import asyncio
import os
import re
from pathlib import Path

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")
os.environ.setdefault("TELEGRAM_ALLOWED_USER_ID", "12345")

from apps.assistant import task_catalog, telegram_bot

SCHEMAS = Path(__file__).resolve().parents[2] / "core/agent-orchestrator/app/schemas.py"


def _allowed_domains() -> set[str]:
    text = SCHEMAS.read_text(encoding="utf-8")
    match = re.search(r"AgentDomain = Literal\[(.*?)\]", text, re.S)
    assert match, "AgentDomain literal not found"
    return set(re.findall(r'"([a-z_]+)"', match.group(1)))


def test_catalog_agents_are_unique_and_known():
    ids = [entry.agent_id for entry in task_catalog.CATALOG]
    assert len(ids) == len(set(ids))
    assert set(ids) == {
        "basillio", "bixo", "diva", "niro", "vira", "sira", "tiro", "fino", "wavica",
    }
    for entry in task_catalog.CATALOG:
        assert entry.tasks, f"{entry.agent_id} has no tasks"
        assert entry.boundary and entry.role


def test_catalog_domains_are_accepted_by_the_orchestrator():
    allowed = _allowed_domains()
    for entry in task_catalog.CATALOG:
        assert entry.domain in allowed, f"{entry.agent_id} domain {entry.domain} is not routable"


def test_catalog_specialist_domains_match_authoritative_ownership():
    expected = {"niro": "marketing", "vira": "security", "wavica": "accounting"}
    for agent_id, domain in expected.items():
        entry = task_catalog.agent(agent_id)
        assert entry is not None
        assert entry.domain == domain
    assert "النمو والتسويق" in task_catalog.agent("niro").role
    assert "هندسة النظام والأمن" in task_catalog.agent("vira").role
    assert "المالية والمحاسبية" in task_catalog.agent("wavica").role
    assert any("الأتمتة التقنية" in task.title for task in task_catalog.agent("bixo").tasks)
    assert any("بحث تقني" in task.title for task in task_catalog.agent("sira").tasks)
    assert any("الرسائل والتعليقات" in task.title for task in task_catalog.agent("niro").tasks)
    assert not any("تسويق" in task.title or "حملات" in task.title for task in task_catalog.agent("wavica").tasks)
    niro = task_catalog.agent("niro")
    assert any("استراتيجية النمو" in task.title for task in niro.tasks)
    assert all(task.status == task_catalog.INACTIVE for task in niro.tasks if "n8n" in task.title or "منصات التواصل" in task.title or "إعلانات المنصات" in task.title)
    wavica = task_catalog.agent("wavica")
    assert any("مراجعة مخرجات نظام FINO" in task.title for task in wavica.tasks)
    assert not any("تسويق" in task.title or "إعلانات" in task.title for task in wavica.tasks)
    vira = task_catalog.agent("vira")
    assert any("مراجعة الكود" in task.title for task in vira.tasks)
    assert any("تكاملات API وMCP" in task.title for task in vira.tasks)


def test_catalog_statuses_are_from_the_declared_set():
    valid = {task_catalog.AVAILABLE, task_catalog.GATED, task_catalog.INACTIVE}
    for entry in task_catalog.CATALOG:
        for task in entry.tasks:
            assert task.status in valid, f"{entry.agent_id}:{task.title} has unknown status"
            assert task.what and task.output


def test_overview_reports_the_real_total():
    text = task_catalog.overview_text()
    assert str(task_catalog.total_tasks()) in text
    assert str(len(task_catalog.CATALOG)) in text


def test_agent_text_lists_every_task():
    text = task_catalog.agent_text("vira")
    for task in task_catalog.agent("vira").tasks:
        assert task.title in text


def test_agents_keyboard_uses_valid_callback_data():
    keyboard = task_catalog.agents_keyboard()
    callbacks = [button["callback_data"] for row in keyboard["inline_keyboard"] for button in row]
    assert len(callbacks) == len(task_catalog.CATALOG)
    for data in callbacks:
        assert len(data.encode()) <= 64
        assert telegram_bot.TASKS_CALLBACK.fullmatch(data)
    for agent_id in task_catalog.agent_ids():
        assert task_catalog.agent_keyboard(agent_id)["inline_keyboard"][0][0]["callback_data"] == f"tcat:pick:{agent_id}"


class _FakeAPI:
    def __init__(self):
        self.calls = []
        self.client = None

    async def call(self, method, payload=None):
        self.calls.append((method, payload))


def _callback(data, message_id=11):
    return {
        "id": "callback-1",
        "from": {"id": 12345},
        "message": {"message_id": message_id, "chat": {"id": 12345, "type": "private"}},
        "data": data,
    }


def test_agent_callback_shows_its_card(monkeypatch):
    monkeypatch.setattr(telegram_bot, "ALLOWED_USER_ID", 12345)
    api = _FakeAPI()
    asyncio.run(telegram_bot.handle_callback_query(api, _callback("tcat:agent:niro"), {}))
    methods = [call[0] for call in api.calls]
    assert "editMessageText" in methods
    assert "answerCallbackQuery" in methods
    edit = next(payload for method, payload in api.calls if method == "editMessageText")
    assert "NIRO" in edit["text"]
    assert edit["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "tcat:pick:niro"


def test_pick_callback_stores_the_preferred_agent(monkeypatch):
    monkeypatch.setattr(telegram_bot, "ALLOWED_USER_ID", 12345)
    monkeypatch.setattr(telegram_bot, "save_state", lambda state: None)
    state = {}
    api = _FakeAPI()
    asyncio.run(telegram_bot.handle_callback_query(api, _callback("tcat:pick:sira"), state))
    assert state["preferred_agent"] == "sira"
    answer = next(payload for method, payload in api.calls if method == "answerCallbackQuery")
    assert "SIRA" in answer["text"]


def test_menu_callback_restores_the_agent_list(monkeypatch):
    monkeypatch.setattr(telegram_bot, "ALLOWED_USER_ID", 12345)
    api = _FakeAPI()
    asyncio.run(telegram_bot.handle_callback_query(api, _callback("tcat:menu"), {}))
    edit = next(payload for method, payload in api.calls if method == "editMessageText")
    assert len(edit["reply_markup"]["inline_keyboard"]) == (len(task_catalog.CATALOG) + 1) // 2


def test_unknown_agent_callback_falls_back_to_the_menu(monkeypatch):
    monkeypatch.setattr(telegram_bot, "ALLOWED_USER_ID", 12345)
    api = _FakeAPI()
    asyncio.run(telegram_bot.handle_callback_query(api, _callback("tcat:agent:unknown"), {}))
    edit = next(payload for method, payload in api.calls if method == "editMessageText")
    assert edit["reply_markup"]["inline_keyboard"][0][0]["callback_data"].startswith("tcat:agent:")


def test_send_task_catalog_sends_every_agent_then_the_keyboard(monkeypatch):
    sent = []

    class API:
        async def send(self, chat_id, text, reply_markup=None):
            sent.append((text, reply_markup))

    monkeypatch.setattr(telegram_bot, "ALLOWED_USER_ID", 12345)
    monkeypatch.setattr(telegram_bot.asyncio, "sleep", _no_sleep)
    state = {"preferred_agent": "fino"}
    asyncio.run(telegram_bot.send_task_catalog(API(), 12345, state))
    assert len(sent) == len(task_catalog.CATALOG) + 2
    assert sent[-1][1]["inline_keyboard"]
    assert "FINO" in sent[-1][0]


async def _no_sleep(_seconds):
    return None
