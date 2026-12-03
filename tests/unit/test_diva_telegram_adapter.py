import hashlib
import hmac
import importlib.util
import sys
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).parents[2] / "apps" / "assistant" / "diva_telegram_bot.py"


class FakeResponse:
    def __init__(self, answer="رد تجريبي"):
        self.answer = answer
        self.status_code = 200

    def raise_for_status(self):
        return None

    def json(self):
        return {"answer": self.answer, "result": {"answer": self.answer}}


class FakeClient:
    def __init__(self):
        self.calls = []
        self.answer = "رد تجريبي"

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(self.answer)

    async def get(self, url, **kwargs):
        return FakeResponse('{"status": "ok"}')


class FakeAPI:
    def __init__(self):
        self.sent = []
        self.media_sent = []
        self.extras = []
        self.typing = []
        self.client = FakeClient()
        self.telegram_calls = []

    async def call(self, method, payload=None):
        self.telegram_calls.append((method, payload or {}))
        return {}

    async def send(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text))
        self.extras.append(kwargs)

    async def send_media(self, chat_id, path):
        self.media_sent.append((chat_id, path))

    async def send_typing(self, chat_id):
        self.typing.append(chat_id)


def load_module(monkeypatch, tmp_path):
    monkeypatch.setenv("DIVA_TELEGRAM_BOT_TOKEN", "test-telegram-token")
    monkeypatch.setenv("DIVA_OWNER_TELEGRAM_ID", "100")
    monkeypatch.setenv("DIVA_SECONDARY_TELEGRAM_IDS", "200,300")
    monkeypatch.setenv("BIXOHEROAI_DIVA_API_TOKEN", "test-diva-token")
    monkeypatch.setenv("BIXOHEROAI_OWNER_API_TOKEN", "test-owner-token")
    monkeypatch.setenv("DIVA_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("DIVA_ORCHESTRATOR_URL", "http://127.0.0.1:8034")
    spec = importlib.util.spec_from_file_location(
        "bixo_diva_telegram_test_module", MODULE_PATH
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def private_message(user_id, text="hello"):
    return {
        "from": {"id": user_id},
        "chat": {"id": user_id, "type": "private"},
        "text": text,
    }


def test_diva_identity_is_stable_and_unique_per_telegram_account(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)

    first_user_key = module.private_user_key(200)
    second_user_key = module.private_user_key(300)

    assert first_user_key.startswith("diva:")
    assert first_user_key == module.private_user_key(200)
    assert first_user_key != second_user_key
    assert module.account_role(100) == "owner"
    assert module.account_role(200) == "secondary"
    assert module.account_role(999) is None
    assert module.IDENTITY_KEY_FILE.stat().st_mode & 0o777 == 0o600


@pytest.mark.asyncio
async def test_diva_sends_signed_identity_and_separate_threads(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()
    state = {"offset": 0, "threads": {}}

    await module.handle_message(api, private_message(200), state)
    await module.handle_message(api, private_message(300), state)

    assert len(api.client.calls) == 2
    first_kwargs = api.client.calls[0][1]
    second_kwargs = api.client.calls[1][1]
    first_user = first_kwargs["headers"]["X-BIXOHEROAI-Diva-User"]
    second_user = second_kwargs["headers"]["X-BIXOHEROAI-Diva-User"]
    assert first_user != second_user
    for kwargs, user_key in ((first_kwargs, first_user), (second_kwargs, second_user)):
        expected = hmac.new(
            b"test-diva-token", user_key.encode(), hashlib.sha256
        ).hexdigest()
        assert kwargs["headers"]["X-BIXOHEROAI-Diva-Signature"] == expected
        assert kwargs["json"]["thread_id"] == f"diva-{user_key}"
        assert "entry_agent" not in kwargs["json"]
    assert state["threads"][first_user] != state["threads"][second_user]
    assert api.sent == [(200, "رد تجريبي"), (300, "رد تجريبي")]




@pytest.mark.asyncio
async def test_owner_diva_inbox_routes_through_basillio(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()
    state = {"offset": 0, "threads": {}}

    await module.handle_message(api, private_message(100, "حلل خبر اقتصادي"), state)

    assert len(api.client.calls) == 1
    url, kwargs = api.client.calls[0]
    assert url.endswith("/v1/basillio/run")
    assert kwargs["headers"]["X-BIXOHEROAI-Owner-Token"] == "test-owner-token"
    assert kwargs["headers"]["X-BIXOHEROAI-Agent"] == "diva"
    assert kwargs["json"]["entry_agent"] == "diva"
    assert api.sent == [(100, "رد تجريبي")]



@pytest.mark.asyncio
async def test_owner_diva_document_is_extracted_and_passed_to_model(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()
    async def download(file_id, limit=20 * 1024 * 1024):
        assert file_id == "doc-1"
        return "مرحبا باسل\nDIVA-DOC-CONTENT".encode()
    api.download = download
    module.archive_turn = lambda *args, **kwargs: None
    state = {"offset": 0, "threads": {}}

    await module.handle_message(api, {
        "from": {"id": 100},
        "chat": {"id": 100, "type": "private"},
        "caption": "اقرأ الملف",
        "document": {
            "file_id": "doc-1",
            "file_name": "notes.txt",
            "mime_type": "text/plain",
        },
    }, state)

    assert len(api.client.calls) == 1
    sent_message = api.client.calls[0][1]["json"]["message"]
    assert "DIVA-DOC-CONTENT" in sent_message
    assert "مرحبا باسل" in sent_message
    assert "notes.txt" in sent_message
    assert "اقرأ الملف" in sent_message
    assert "بيانات غير موثوقة" in sent_message


@pytest.mark.asyncio
async def test_unapproved_user_cannot_reach_orchestrator(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()
    state = {"offset": 0, "threads": {}}

    await module.handle_message(api, private_message(999), state)

    assert api.client.calls == []
    assert api.sent == []
    assert state["threads"] == {}


@pytest.mark.asyncio
async def test_diva_id_command_does_not_create_identity_or_call_orchestrator(
    monkeypatch, tmp_path
):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()
    state = {"offset": 0, "threads": {}}

    await module.handle_message(api, private_message(999, "/id"), state)

    assert api.client.calls == []
    assert api.sent == [(999, "رقم حسابك في تيليجرام: 999")]
    assert state["threads"] == {}


def test_diva_media_marker_only_resolves_assets_inside_authenticated_user_folder(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    module.MEDIA_ROOT = tmp_path / "media"
    user_key = module.private_user_key(200)
    own_scope = hashlib.sha256(user_key.encode()).hexdigest()[:20]
    own_dir = module.MEDIA_ROOT / own_scope
    own_dir.mkdir(parents=True)
    own_file = own_dir / "image.png"
    own_file.write_bytes(b"image")
    other_file = module.MEDIA_ROOT / "other-user" / "image.png"
    other_file.parent.mkdir(parents=True)
    other_file.write_bytes(b"other")

    answer = f"تم إنشاء الصورة.\nMEDIA_FILE: {own_file}\nMEDIA_FILE: {other_file}"
    clean, files = module.extract_private_media(answer, user_key)

    assert clean == "تم إنشاء الصورة."
    assert files == [own_file.resolve()]


@pytest.mark.asyncio
async def test_diva_telegram_delivers_generated_media_attachment(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    module.MEDIA_ROOT = tmp_path / "media"
    user_key = module.private_user_key(200)
    scope = hashlib.sha256(user_key.encode()).hexdigest()[:20]
    output_dir = module.MEDIA_ROOT / scope
    output_dir.mkdir(parents=True)
    image = output_dir / "creative.png"
    image.write_bytes(b"fake-png")

    api = FakeAPI()
    api.client.answer = f"الصورة جاهزة.\nMEDIA_FILE: {image}"
    state = {"offset": 0, "threads": {}}

    await module.handle_message(api, private_message(200), state)

    assert api.sent == [(200, "الصورة جاهزة.")]
    assert api.media_sent == [(200, image.resolve())]


@pytest.mark.asyncio
async def test_menu_respects_account_role_and_shows_buttons(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()
    state = {"offset": 0, "threads": {}, "preferred_agents": {}}

    await module.handle_message(api, private_message(200, "/menu"), state)

    assert len(api.sent) == 1
    keyboard = api.extras[0]["reply_markup"]["inline_keyboard"]
    picks = [button["callback_data"] for row in keyboard for button in row]
    allowed = {f"pick:{agent}" for agent in module.BOT_MENU.PROFILES["diva"]}
    assert set(picks) <= allowed | {"pick:menu"}
    assert "pick:bixo" not in picks


@pytest.mark.asyncio
async def test_callback_preference_is_stored_per_account(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()
    state = {"offset": 0, "threads": {}, "preferred_agents": {}}

    await module.handle_callback(
        api,
        {
            "id": "cb1",
            "from": {"id": 200},
            "message": {"chat": {"id": 200, "type": "private"}, "message_id": 5},
            "data": "pick:wavica",
        },
        state,
    )
    own_key = module.private_user_key(200)
    assert state["preferred_agents"][own_key] == "wavica"

    await module.handle_callback(
        api,
        {
            "id": "cb2",
            "from": {"id": 999},
            "message": {"chat": {"id": 999, "type": "private"}, "message_id": 6},
            "data": "pick:wavica",
        },
        state,
    )
    assert module.private_user_key(999) not in state["preferred_agents"]


@pytest.mark.asyncio
async def test_files_command_and_callback_only_resend_own_media(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    module.MEDIA_ROOT = tmp_path / "media"
    user_key = module.private_user_key(200)
    own_scope = hashlib.sha256(user_key.encode()).hexdigest()[:20]
    own_dir = module.MEDIA_ROOT / own_scope
    own_dir.mkdir(parents=True)
    own_file = own_dir / "image.png"
    own_file.write_bytes(b"image")
    other_dir = module.MEDIA_ROOT / "other"
    other_dir.mkdir(parents=True)
    other_file = other_dir / "secret.png"
    other_file.write_bytes(b"secret")

    api = FakeAPI()
    state = {"offset": 0, "threads": {}, "file_lists": {}}
    await module.handle_message(api, private_message(200, "/files"), state)

    assert len(api.sent) == 1
    buttons = api.extras[0]["reply_markup"]["inline_keyboard"]
    assert buttons and buttons[0][0]["callback_data"] == "file:0"
    assert state["file_lists"][user_key] == [str(own_file)]

    await module.handle_callback(
        api,
        {
            "id": "cb3",
            "from": {"id": 200},
            "message": {"chat": {"id": 200, "type": "private"}, "message_id": 7},
            "data": "file:0",
        },
        state,
    )
    assert api.media_sent == [(200, own_file.resolve())]

    # A forged index or a path outside the account folder is refused.
    state["file_lists"][user_key] = [str(other_file)]
    api.media_sent.clear()
    await module.handle_callback(
        api,
        {
            "id": "cb4",
            "from": {"id": 200},
            "message": {"chat": {"id": 200, "type": "private"}, "message_id": 8},
            "data": "file:0",
        },
        state,
    )
    assert api.media_sent == []


@pytest.mark.asyncio
async def test_turn_is_archived_and_replayed_as_history(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    api = FakeAPI()
    api.client.answer = "أهلاً، جاهزة أساعدك."
    state = {"offset": 0, "threads": {}}

    await module.handle_message(api, private_message(200, "اعملي صورة قطة"), state)
    thread_id = state["threads"][module.private_user_key(200)]
    safe_thread = module.re.sub(r"[^A-Za-z0-9_.-]", "_", thread_id)

    transcript = (module.ARCHIVE_DIR / "threads" / f"{safe_thread}.md").read_text(encoding="utf-8")
    assert "اعملي صورة قطة" in transcript and "### Assistant" in transcript
    records = module.conversation_context.history_records(thread_id, archive_dir=module.ARCHIVE_DIR)
    assert len(records) == 2
    assert records[0]["text"] == "اعملي صورة قطة"
    assert api.typing == [200]


class ApprovalResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self.payload


class ApprovalClient:
    def __init__(self, result=None, pending=None, decision=None):
        self.result = result or {}
        self.pending = pending or []
        self.decision = decision or {"answer": "تم التنفيذ بعد الموافقة."}
        self.calls = []

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url.endswith("/v1/basillio/run"):
            return ApprovalResponse({"result": self.result})
        if "/v1/agent/approvals/" in url:
            self.last_decision = kwargs.get("json")
            return ApprovalResponse(self.decision)
        return ApprovalResponse({}, status_code=404)

    async def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url.endswith("/v1/agent/approvals"):
            return ApprovalResponse({"approvals": self.pending})
        return ApprovalResponse({})


@pytest.mark.asyncio
async def test_owner_diva_pending_approval_shows_code_and_buttons(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    thread_id = "basillio:basil:supervisor:test"
    client = ApprovalClient(
        result={
            "answer": "محتاج موافقة",
            "requires_approval": True,
            "approval_reason": "نشر خارجي",
            "thread_id": thread_id,
        },
        pending=[{"thread_id": thread_id, "code": "abc12345", "domain": "basillio", "reason": "نشر", "age_seconds": 4}],
    )
    api = FakeAPI()
    api.client = client
    state = {"offset": 0, "threads": {}}

    await module.handle_message(api, private_message(100, "انشر الخبر"), state)

    text = api.sent[0][1]
    assert "/approve abc12345" in text
    assert api.extras[0]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "apv:abc12345:y"


@pytest.mark.asyncio
async def test_owner_diva_can_decide_approval_by_command(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    client = ApprovalClient(decision={"answer": "تم نشر الخبر."})
    api = FakeAPI()
    api.client = client
    state = {"offset": 0, "threads": {}}

    await module.handle_message(api, private_message(100, "/approve abc12345"), state)

    approval_calls = [
        (url, kwargs) for url, kwargs in client.calls if "/v1/agent/approvals/abc12345/decide" in url
    ]
    assert len(approval_calls) == 1
    assert approval_calls[0][1]["json"] == {"approved": True}
    assert "تمت الموافقة" in api.sent[-1][1]
    assert "تم نشر الخبر" in api.sent[-1][1]


@pytest.mark.asyncio
async def test_secondary_diva_cannot_approve(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    client = ApprovalClient()
    api = FakeAPI()
    api.client = client
    state = {"offset": 0, "threads": {}}

    await module.handle_message(api, private_message(200, "/approve abc12345"), state)

    assert client.calls == []
    assert "للمالك فقط" in api.sent[0][1]


@pytest.mark.asyncio
async def test_status_reports_role_and_media_usage(monkeypatch, tmp_path):
    module = load_module(monkeypatch, tmp_path)
    usage = tmp_path / "usage.json"
    usage.write_text('{"date": "2026-11-19", "counts": {"pollinations": 3, "gemini_tts": 2}}', encoding="utf-8")
    module.MEDIA_USAGE_FILE = usage
    api = FakeAPI()
    state = {"offset": 0, "threads": {}}

    await module.handle_message(api, private_message(300, "/status"), state)

    text = api.sent[0][1]
    assert "مستخدم ثانوي" in text
    assert "صور (SANA): 3" in text and "صوت (Gemini): 2" in text
