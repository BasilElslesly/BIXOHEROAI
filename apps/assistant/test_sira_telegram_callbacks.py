import asyncio
import os

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")
os.environ.setdefault("TELEGRAM_ALLOWED_USER_ID", "12345")

from apps.assistant import telegram_bot


def test_parse_sira_decision_callback():
    assert telegram_bot.parse_sira_decision_callback("sira:42:confirmed") == (42, "confirmed")
    assert telegram_bot.parse_sira_decision_callback("sira:7:unverified") == (7, "unverified")
    assert telegram_bot.parse_sira_decision_callback("sira:9:plausible") == (9, "plausible")
    assert telegram_bot.parse_sira_decision_callback("sira:42:delete") is None
    assert telegram_bot.parse_sira_decision_callback("sira:x:confirmed") is None


def test_owner_callback_posts_individual_claim_decision(monkeypatch):
    calls = []

    class Response:
        status_code = 200

    class Client:
        async def post(self, url, **kwargs):
            calls.append((url, kwargs))
            return Response()

    class API:
        client = Client()
        async def call(self, method, payload):
            calls.append((method, payload))
        async def send(self, chat_id, text, **kwargs):
            calls.append(("send", {"chat_id": chat_id, "text": text}))

    monkeypatch.setattr(telegram_bot, "ALLOWED_USER_ID", 12345)
    monkeypatch.setattr(telegram_bot, "ORCHESTRATOR_URL", "http://127.0.0.1:8034")
    monkeypatch.setattr(telegram_bot, "OWNER_HEADERS", {"X-BIXOHEROAI-Owner-Token": "test"})
    callback = {
        "id": "callback-1",
        "from": {"id": 12345},
        "message": {"message_id": 77, "chat": {"id": 12345, "type": "private"}},
        "data": "sira:42:plausible",
    }
    asyncio.run(telegram_bot.handle_callback_query(API(), callback))
    assert calls[0][0] == "answerCallbackQuery"  # acknowledged before DB/network work
    assert calls[1][0] == "http://127.0.0.1:8034/v1/sira/claims/42/decision"
    assert calls[1][1]["json"] == {"decision": "plausible"}
    assert calls[2][0] == "editMessageReplyMarkup"
    assert calls[3][0] == "send"


def test_non_owner_callback_is_rejected_before_api_request(monkeypatch):
    calls = []

    class API:
        client = object()
        async def call(self, method, payload):
            calls.append((method, payload))

    monkeypatch.setattr(telegram_bot, "ALLOWED_USER_ID", 12345)
    callback = {
        "id": "callback-2",
        "from": {"id": 999},
        "message": {"message_id": 77, "chat": {"id": 12345, "type": "private"}},
        "data": "sira:42:confirmed",
    }
    asyncio.run(telegram_bot.handle_callback_query(API(), callback))
    assert len(calls) == 1
    assert calls[0][0] == "answerCallbackQuery"


def test_stale_sira_claim_reports_already_processed_and_disables_old_button(monkeypatch):
    calls = []

    class Response:
        status_code = 409
        def json(self):
            return {"detail": "Claim already decided."}

    class Client:
        async def post(self, url, **kwargs):
            calls.append(("post", url))
            return Response()

    class API:
        client = Client()
        async def call(self, method, payload):
            calls.append((method, payload))
        async def send(self, chat_id, text, **kwargs):
            calls.append(("send", text))

    monkeypatch.setattr(telegram_bot, "ALLOWED_USER_ID", 12345)
    callback = {
        "id": "callback-stale",
        "from": {"id": 12345},
        "message": {"message_id": 88, "chat": {"id": 12345, "type": "private"}},
        "data": "sira:99:confirmed",
    }
    asyncio.run(telegram_bot.handle_callback_query(API(), callback))
    assert calls[0][0] == "answerCallbackQuery"
    assert any(call[0] == "editMessageReplyMarkup" for call in calls)
    assert any(call[0] == "send" and "قديمة" in call[1] for call in calls)


def test_approval_callback_is_acknowledged_before_slow_orchestrator_call(monkeypatch):
    calls = []

    class Response:
        status_code = 200
        def json(self):
            return {"answer": "تم استكمال الطلب."}

    class Client:
        async def post(self, url, **kwargs):
            calls.append(("post", url))
            return Response()

    class API:
        client = Client()
        async def call(self, method, payload):
            calls.append((method, payload))
        async def send(self, chat_id, text, **kwargs):
            calls.append(("send", text))

    monkeypatch.setattr(telegram_bot, "ALLOWED_USER_ID", 12345)
    monkeypatch.setattr(telegram_bot, "ORCHESTRATOR_URL", "http://127.0.0.1:8034")
    monkeypatch.setattr(telegram_bot, "OWNER_HEADERS", {"X-BIXOHEROAI-Owner-Token": "test"})
    callback = {
        "id": "approval-callback",
        "from": {"id": 12345},
        "message": {"message_id": 91, "chat": {"id": 12345, "type": "private"}},
        "data": "apv:abcdef123456:y",
    }
    asyncio.run(telegram_bot.handle_callback_query(API(), callback))
    assert calls[0][0] == "answerCallbackQuery"
    assert calls[1][0] == "post"
    assert calls[2][0] == "editMessageReplyMarkup"
    assert calls[3][0] == "send"
