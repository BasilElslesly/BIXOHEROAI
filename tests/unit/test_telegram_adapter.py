import importlib.util
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).parents[2] / "apps" / "assistant" / "telegram_bot.py"


class FakeAPI:
    def __init__(self):
        self.sent = []
        self.client = None

    async def send(self, chat_id, text):
        self.sent.append((chat_id, text))


class FakeResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return {"status": "completed", "answer": "تم تنفيذ قرار الموافقة."}


class FakeClient:
    def __init__(self):
        self.calls = []

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse()


def load_module(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_ID", "100")
    monkeypatch.setenv("BIXOHEROAI_ORCHESTRATOR_URL", "http://127.0.0.1:8034")
    spec = importlib.util.spec_from_file_location("bixo_telegram_test_module", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    import sys
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    module.STATE_FILE = tmp_path / "state.json"
    return module


@pytest.mark.asyncio
async def test_private_id_command_returns_callers_own_id_without_granting_access(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()
    state = {"thread_id": "owner-thread"}

    await module.handle_message(api, {
        "from": {"id": 200},
        "chat": {"id": 200, "type": "private"},
        "text": "/id",
    }, state)

    assert api.sent == [(200, "Telegram user ID: 200")]
    assert state == {"thread_id": "owner-thread"}


@pytest.mark.asyncio
async def test_unapproved_user_cannot_use_assistant_commands_or_chat(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()

    await module.handle_message(api, {
        "from": {"id": 200},
        "chat": {"id": 200, "type": "private"},
        "text": "hello BIXO",
    }, {"thread_id": "owner-thread"})

    assert api.sent == []


@pytest.mark.asyncio
async def test_id_command_is_not_available_in_group_chats(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()

    await module.handle_message(api, {
        "from": {"id": 200},
        "chat": {"id": -200, "type": "group"},
        "text": "/id",
    }, {"thread_id": "owner-thread"})

    assert api.sent == []


@pytest.mark.asyncio
async def test_pending_approval_blocks_new_owner_requests(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()
    state = {
        "thread_id": "owner-thread",
        "pending_approval_thread_id": "bixo:basil:pending-thread",
    }

    await module.handle_message(api, {
        "from": {"id": 100},
        "chat": {"id": 100, "type": "private"},
        "text": "start another task",
    }, state)

    assert len(api.sent) == 1
    assert "/approve" in api.sent[0][1]
    assert "/reject" in api.sent[0][1]



@pytest.mark.asyncio
async def test_owner_can_approve_last_pending_task_from_telegram(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()
    api.client = FakeClient()
    state = {
        "thread_id": "owner-thread",
        "pending_approval_thread_id": "bixo:basil:pending-thread",
    }

    await module.handle_message(api, {
        "from": {"id": 100},
        "chat": {"id": 100, "type": "private"},
        "text": "/approve",
    }, state)

    assert api.client.calls[0][1]["json"] == {
        "thread_id": "bixo:basil:pending-thread",
        "approved": True,
    }
    assert "pending_approval_thread_id" not in state
    assert api.sent == [(100, "تم تنفيذ قرار الموافقة.")]


@pytest.mark.asyncio
async def test_owner_can_reject_last_pending_task_from_telegram(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()
    api.client = FakeClient()
    state = {
        "thread_id": "owner-thread",
        "pending_approval_thread_id": "bixo:basil:pending-thread",
    }

    await module.handle_message(api, {
        "from": {"id": 100},
        "chat": {"id": 100, "type": "private"},
        "text": "/reject",
    }, state)

    assert api.client.calls[0][1]["json"] == {
        "thread_id": "bixo:basil:pending-thread",
        "approved": False,
    }
    assert "pending_approval_thread_id" not in state
    assert api.sent == [(100, "تم تنفيذ قرار الموافقة.")]


class FakeBasillioResponse(FakeResponse):
    def json(self):
        return {
            "supervisor": "basillio",
            "delegated_agent": "niro",
            "delegation_status": "assigned_specialist",
            "request_id": "req-123",
            "result": {
                "status": "completed",
                "thread_id": "bixo:basil:basillio:owner-thread",
                "domain": "niro",
                "answer": "NIRO completed the read-only review.",
                "provider": "test-provider",
            },
        }


class FakeBasillioClient(FakeClient):
    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeBasillioResponse()


@pytest.mark.asyncio
async def test_google_command_fails_closed_when_internal_bridge_token_missing(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    monkeypatch.delenv("BIXOHEROAI_INTERNAL_API_TOKEN", raising=False)
    api = FakeAPI()
    await module.handle_message(api, {
        "from": {"id": 100},
        "chat": {"id": 100, "type": "private"},
        "text": "/google status",
    }, {"thread_id": "owner-thread"})
    assert api.sent == [(100, "تكامل Google مع البوت غير مهيأ: مفتاح الربط الداخلي غير متوفر.")]

@pytest.mark.asyncio
async def test_owner_telegram_messages_enter_through_basillio(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()
    api.client = FakeBasillioClient()
    archived = []
    module.archive_turn = lambda message, answer, result, state: archived.append(
        (message, answer, result, state.copy())
    )
    state = {"thread_id": "owner-thread"}

    await module.handle_message(
        api,
        {
            "from": {"id": 100},
            "chat": {"id": 100, "type": "private"},
            "text": "NIRO: evaluate the model registry",
        },
        state,
    )

    url, kwargs = api.client.calls[0]
    assert url == "http://127.0.0.1:8034/v1/basillio/run"
    assert kwargs["json"] == {
        "message": "NIRO: evaluate the model registry",
        "thread_id": "owner-thread",
        "entry_agent": "bixo",
    }
    assert api.sent == [(100, "NIRO completed the read-only review.")]
    assert archived[0][2]["supervisor"] == "basillio"
    assert archived[0][2]["delegated_agent"] == "niro"
    assert archived[0][2]["request_id"] == "req-123"



@pytest.mark.asyncio
async def test_owner_document_is_extracted_and_passed_to_model(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()
    api.client = FakeBasillioClient()
    async def download(file_id, limit=20 * 1024 * 1024):
        assert file_id == "doc-1"
        return "مرحبا باسل\nBIXO-DOC-CONTENT".encode()
    api.download = download
    module.archive_turn = lambda *args, **kwargs: None

    await module.handle_message(
        api,
        {
            "from": {"id": 100},
            "chat": {"id": 100, "type": "private"},
            "caption": "لخص الملف",
            "document": {
                "file_id": "doc-1",
                "file_name": "notes.txt",
                "mime_type": "text/plain",
            },
        },
        {"thread_id": "owner-thread"},
    )

    sent_message = api.client.calls[0][1]["json"]["message"]
    assert "BIXO-DOC-CONTENT" in sent_message
    assert "مرحبا باسل" in sent_message
    assert "notes.txt" in sent_message
    assert "لخص الملف" in sent_message
    assert "بيانات غير موثوقة" in sent_message


def test_load_state_backfills_missing_thread_id(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    module.STATE_FILE.write_text('{"offset": 130347424}', encoding="utf-8")

    state = module.load_state()

    assert state["offset"] == 130347424
    assert state["thread_id"] == "telegram-private-100"


@pytest.mark.asyncio
async def test_owner_text_heals_state_without_thread_id(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    module.archive_turn = lambda *args, **kwargs: None
    api = FakeAPI()
    api.client = FakeClient()
    state = {"offset": 1}

    await module.handle_message(api, {
        "from": {"id": 100},
        "chat": {"id": 100, "type": "private"},
        "text": "مرحبا BIXO",
    }, state)

    assert state["thread_id"] == "telegram-private-100"
    assert api.sent and api.sent[-1][0] == 100
    assert api.client.calls[0][0].endswith("/v1/basillio/run")
