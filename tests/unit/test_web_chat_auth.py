"""Authentication tests for the account-based BIXO/DIVA web chat."""

import time
from unittest.mock import AsyncMock, patch

import pytest
import web_chat
from fastapi.testclient import TestClient

OWNER_EMAIL = "basil@bixo.local"
LEGACY_PASSWORD = "test-password-123"
SESSION_SECRET = "unit-secret"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("BIXOHEROAI_WEB_SESSION_SECRET", SESSION_SECRET)
    monkeypatch.setenv("BIXOHEROAI_WEB_PASSWORD", LEGACY_PASSWORD)
    monkeypatch.setenv("BIXOHEROAI_OWNER_WEB_EMAIL", OWNER_EMAIL)
    monkeypatch.delenv("BIXOHEROAI_WEB_INVITE_CODE", raising=False)
    monkeypatch.delenv("BIXOHEROAI_WEB_DIVA_TOKEN", raising=False)
    web_chat._login_failures.clear()
    yield
    web_chat._login_failures.clear()


@pytest.fixture(autouse=True)
def _stop_started_patchers():
    """_auth_as starts a patcher without a context; never leak it into other tests."""
    yield
    patch.stopall()


@pytest.fixture
def client():
    with TestClient(web_chat.app, base_url="http://127.0.0.1:8035") as test_client:
        yield test_client


def _account(**overrides):

    defaults = {
        "id": 1,
        "email": OWNER_EMAIL,
        "role": "pending_owner",
        "diva_user": None,
        "telegram_user_id": None,
        "telegram_username": None,
        "telegram_linked_at": None,
        "disabled": False,
    }
    defaults.update(overrides)
    return web_chat.identity.Account(**defaults)


def _login(client: TestClient, email=OWNER_EMAIL, password=LEGACY_PASSWORD, account=None):
    with (
        patch.object(web_chat, "_maybe_bootstrap_owner_account", new=AsyncMock(return_value=None)),
        patch.object(
            web_chat.identity,
            "verify_login",
            AsyncMock(return_value=account or _account()),
        ),
        patch.object(web_chat.identity, "accounts_count", AsyncMock(return_value=1)),
    ):
        return client.post("/api/login", json={"email": email, "password": password})


def _session_cookie(client: TestClient, account):
    client.cookies.set(web_chat.COOKIE_NAME, web_chat.identity.issue_session_token(account.id, SESSION_SECRET))


def test_data_endpoints_require_a_session(client):
    assert client.get("/api/memory/status", params={"message": "hello"}).status_code == 401
    assert client.post("/api/memory/search", json={"query": "hello"}).status_code == 401
    assert client.post("/api/chat", json={"message": "hello", "thread_id": "t"}).status_code == 401
    assert client.post("/api/identity/link/start").status_code == 401


def test_login_rejects_wrong_credentials(client):
    with patch.object(
        web_chat.identity,
        "verify_login",
        AsyncMock(side_effect=ValueError("البريد الإلكتروني أو كلمة المرور غير صحيحة.")),
    ):
        response = client.post("/api/login", json={"email": OWNER_EMAIL, "password": "wrong"})
    assert response.status_code == 401
    assert "set-cookie" not in {key.lower() for key in response.headers}
    assert client.get("/api/session").json()["authenticated"] is False


def _auth_as(client: TestClient, account):
    """Make every request on this client authenticate as the given account."""
    patcher = patch.object(web_chat, "account_from_request", AsyncMock(return_value=account))
    patcher.start()
    return patcher


def test_login_sets_hardened_cookie_and_reports_role(client):
    response = _login(client)
    assert response.status_code == 200
    cookie_header = response.headers["set-cookie"].lower()
    assert "httponly" in cookie_header
    assert "samesite=strict" in cookie_header
    assert LEGACY_PASSWORD not in cookie_header
    with patch.object(
        web_chat, "account_from_request", AsyncMock(return_value=_account())
    ):
        assert client.get("/api/session").json()["role"] == "pending_owner"


def test_tampered_and_expired_cookies_are_rejected(client):
    client.cookies.set(web_chat.COOKIE_NAME, "1:9999999999:deadbeef")
    assert client.get("/api/session").json()["authenticated"] is False

    past = int(time.time()) - 120
    expired = f"1:{past}:{web_chat.identity._sign(b'unit-secret', f'bixo-account:1:{past}')}"
    client.cookies.set(web_chat.COOKIE_NAME, expired)
    assert client.post("/api/identity/link/start").status_code == 401


def test_logout_clears_the_session(client):
    assert _login(client).status_code == 200
    response = client.post("/api/logout")
    assert response.status_code == 200
    cookie = response.headers.get("set-cookie", "").lower()
    assert "bixo_web_session=" in cookie and "max-age=0" in cookie


def test_repeated_failures_lock_the_client_out(client):
    with patch.object(
        web_chat.identity,
        "verify_login",
        AsyncMock(side_effect=ValueError("البريد الإلكتروني أو كلمة المرور غير صحيحة.")),
    ):
        for _ in range(web_chat.MAX_LOGIN_FAILURES):
            assert client.post("/api/login", json={"email": OWNER_EMAIL, "password": "x"}).status_code == 401

    locked = _login(client)
    assert locked.status_code == 429
    assert locked.headers.get("retry-after")


def test_pending_owner_cannot_chat_but_can_start_link(client):
    account = _account()
    _auth_as(client, account)

    with patch.object(web_chat, "OWNER_TOKEN", ""):
        chat = client.post("/api/chat", json={"message": "hello", "thread_id": "t"})
    assert chat.status_code == 403

    with patch.object(
        web_chat.identity, "issue_link_code", AsyncMock(return_value="ABCD1234")
    ):
        link = client.post("/api/identity/link/start")
    assert link.status_code == 200
    assert link.json()["code"] == "ABCD1234"
    assert "/link ABCD1234" in link.json()["instruction"]


def test_diva_account_routes_chat_with_signed_diva_headers(client, monkeypatch):
    diva_account = _account(id=2, email="wife@example.com", role="diva", diva_user="diva:" + "a" * 32)
    _auth_as(client, diva_account)
    monkeypatch.setenv("BIXOHEROAI_WEB_DIVA_TOKEN", "diva-token")
    web_chat.DIVA_TOKEN = "diva-token"

    captured = {}

    class FakeResponse:
        status_code = 200
        def raise_for_status(self): ...
        def json(self):
            return {"answer": "مرحبًا", "provider": "p", "domain": "general", "persistence": "postgres"}

    async def fake_post(self, url, headers=None, json=None):
        captured["url"] = url
        captured["headers"] = headers
        return FakeResponse()

    monkeypatch.setattr(web_chat.httpx.AsyncClient, "post", fake_post)
    response = client.post("/api/chat", json={"message": "مرحبا", "thread_id": "6f9619ff-8b86-d011-b42d-00c04fc964ff"})
    assert response.status_code == 200
    assert response.json()["answer"] == "مرحبًا"
    headers = captured["headers"]
    assert headers["X-BIXOHEROAI-DIVA-Token"] == "diva-token"
    assert headers["X-BIXOHEROAI-DIVA-User"] == diva_account.diva_user
    import hashlib
    import hmac as hmac_module

    expected_signature = hmac_module.new(
        b"diva-token", diva_account.diva_user.encode(), hashlib.sha256
    ).hexdigest()
    assert headers["X-BIXOHEROAI-DIVA-Signature"] == expected_signature

    # DIVA accounts never access owner memory.
    assert client.post("/api/memory/search", json={"query": "x"}).status_code == 403
    assert client.get("/api/memory/status", params={"message": "x"}).status_code == 403
    web_chat.DIVA_TOKEN = ""


def test_owner_session_accesses_memory_and_chat(client, monkeypatch):
    account = _account(id=1, role="owner", telegram_user_id=111)
    _auth_as(client, account)
    monkeypatch.setattr(web_chat, "OWNER_TOKEN", "owner-token")

    async def fake_search(settings, user_id, query, limit=8):
        assert user_id == "basil"
        return [{"id": 1, "memory_type": "project", "title": "BIXO", "content": "ctx", "similarity": 0.9}]

    monkeypatch.setattr(web_chat, "search_memories", fake_search)
    response = client.post("/api/memory/search", json={"query": "BIXO"})
    assert response.status_code == 200
    assert response.json()["count"] == 1


def test_registration_fails_closed_without_invite_code(client):
    response = client.post(
        "/api/register",
        json={"email": "wife@example.com", "password": "long-password-1", "invite_code": ""},
    )
    assert response.status_code == 403


def test_registration_with_invite_creates_diva_account(client, monkeypatch):
    monkeypatch.setenv("BIXOHEROAI_WEB_INVITE_CODE", "invite-code")
    created = _account(id=3, email="wife@example.com", role="diva", diva_user="diva:" + "b" * 32)
    with (
        patch.object(
            web_chat.identity, "resolve_initial_role", return_value="diva"
        ),
        patch.object(web_chat.identity, "create_account", AsyncMock(return_value=created)),
    ):
        response = client.post(
            "/api/register",
            json={"email": "wife@example.com", "password": "long-password-1", "invite_code": "invite-code"},
        )
    assert response.status_code == 200
    assert response.json()["role"] == "diva"


def test_google_oauth_fails_closed_when_unconfigured(client, monkeypatch):
    monkeypatch.delenv("BIXOHEROAI_WEB_GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("BIXOHEROAI_WEB_GOOGLE_CLIENT_SECRET", raising=False)
    assert client.get("/api/auth/google/start").status_code == 503
    assert client.get("/api/auth/google/callback", params={"code": "x", "state": "y"}).status_code == 503


def test_password_change_requires_current_password(client):
    account = _account(id=1, role="owner")
    _auth_as(client, account)
    def verify_side_effect(_dsn, email, password):
        if password == "wrong":
            raise ValueError("البريد الإلكتروني أو كلمة المرور غير صحيحة.")
        return account

    with patch.object(
        web_chat.identity,
        "verify_login",
        AsyncMock(side_effect=verify_side_effect),
    ), patch.object(
        web_chat.identity, "update_account_password", AsyncMock()
    ) as updater:
        bad = client.post(
            "/api/account/password",
            json={"current_password": "wrong", "new_password": "new-password-1"},
        )
        assert bad.status_code == 403
        good = client.post(
            "/api/account/password",
            json={"current_password": "current-pass-1", "new_password": "new-password-1"},
        )
        assert good.status_code == 200
        updater.assert_awaited_once()


def test_orchestrator_target_is_configurable_and_defaults_to_the_live_service(monkeypatch):
    monkeypatch.delenv("BIXOHEROAI_WEB_ORCHESTRATOR_URL", raising=False)
    assert web_chat.orchestrator_url() == "http://127.0.0.1:8034"
    monkeypatch.setenv("BIXOHEROAI_WEB_ORCHESTRATOR_URL", "http://127.0.0.1:9000/")
    assert web_chat.orchestrator_url() == "http://127.0.0.1:9000"


def test_owner_web_chat_routes_through_basillio_and_flattens_response(client, monkeypatch):
    account = _account(id=1, role="owner", telegram_user_id=111)
    _auth_as(client, account)
    monkeypatch.setattr(web_chat, "OWNER_TOKEN", "owner-token")
    captured = {}

    class FakeResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "supervisor": "basillio",
                "delegated_agent": "niro",
                "delegation_status": "assigned_specialist",
                "request_id": "request-123",
                "result": {
                    "status": "completed",
                    "thread_id": "bixo:basil:basillio:6f9619ff-8b86-d011-b42d-00c04fc964ff",
                    "domain": "niro",
                    "answer": "تمت مراجعة النماذج.",
                    "provider": "test-provider",
                    "persistence": "postgres",
                    "proposed_actions": [],
                    "requires_approval": False,
                },
            }

    async def fake_post(self, url, headers=None, json=None):
        captured.update(url=url, headers=headers, payload=json)
        return FakeResponse()

    monkeypatch.setattr(web_chat.httpx.AsyncClient, "post", fake_post)
    response = client.post(
        "/api/chat",
        json={
            "message": "NIRO: evaluate the model registry",
            "thread_id": "6f9619ff-8b86-d011-b42d-00c04fc964ff",
            "include_memory": False,
        },
    )
    assert response.status_code == 200
    assert captured["url"].endswith("/v1/basillio/run")
    assert captured["headers"]["X-BIXOHEROAI-Owner-Token"] == "owner-token"
    assert captured["payload"]["message"].startswith("NIRO:")
    assert response.json()["answer"] == "تمت مراجعة النماذج."
    assert response.json()["supervisor"] == "basillio"
    assert response.json()["delegated_agent"] == "niro"

def test_non_local_host_is_rejected_before_auth(client):
    response = client.get("/api/session", headers={"host": "evil.example"})
    assert response.status_code == 400
    assert "local" in response.json()["detail"].casefold()


def test_cross_origin_write_is_rejected_before_auth(client):
    response = client.post(
        "/api/login",
        json={"email": OWNER_EMAIL, "password": LEGACY_PASSWORD},
        headers={"origin": "http://evil.example"},
    )
    assert response.status_code == 403
    assert "origin" in response.json()["detail"].casefold()


def test_cross_site_fetch_metadata_is_rejected_without_origin(client):
    response = client.post(
        "/api/login",
        json={"email": OWNER_EMAIL, "password": LEGACY_PASSWORD},
        headers={"sec-fetch-site": "cross-site"},
    )
    assert response.status_code == 403


def test_same_origin_write_reaches_the_handler(client):
    response = client.post(
        "/api/login",
        json={"email": OWNER_EMAIL, "password": "wrong-password"},
        headers={"origin": "http://127.0.0.1:8035"},
    )
    assert response.status_code == 401


@pytest.fixture
def loopback_client():
    with TestClient(
        web_chat.app,
        base_url="http://127.0.0.1:8035",
        client=("127.0.0.1", 50001),
    ) as test_client:
        yield test_client


def _owner_account(**overrides):
    return _account(role="owner", telegram_user_id=111, telegram_linked_at=None, **overrides)


def _local_session(client):
    return client.post("/api/local-session", headers={"X-BIXO-Local-Session": "1"})


def test_local_session_requires_a_direct_loopback_peer_and_header(loopback_client, client):
    assert _local_session(client).status_code == 403
    assert loopback_client.post("/api/local-session").status_code == 403
    proxied = loopback_client.post(
        "/api/local-session",
        headers={"X-BIXO-Local-Session": "1", "x-forwarded-for": "203.0.113.9"},
    )
    assert proxied.status_code == 403
    assert "set-cookie" not in {key.lower() for key in proxied.headers}


def test_local_session_issues_the_existing_hardened_owner_cookie(loopback_client):
    owner = _owner_account()
    with (
        patch.object(web_chat.identity, "get_account_by_email", AsyncMock(return_value=owner)),
        patch.object(web_chat.identity, "get_account_by_id", AsyncMock(return_value=owner)),
    ):
        response = _local_session(loopback_client)
        assert response.status_code == 200
        assert response.json()["authenticated"] is True
        assert response.json()["role"] == "owner"
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie
        assert "samesite=strict" in cookie
        assert web_chat.COOKIE_NAME in cookie
        assert loopback_client.get("/api/session").json()["authenticated"] is True


def test_local_session_fails_closed_for_an_unlinked_owner(loopback_client):
    pending = _account(role="pending_owner", telegram_user_id=None)
    with patch.object(
        web_chat.identity, "get_account_by_email", AsyncMock(return_value=pending)
    ):
        response = _local_session(loopback_client)
    assert response.status_code == 503
    assert "set-cookie" not in {key.lower() for key in response.headers}
    assert loopback_client.get("/api/session").json()["authenticated"] is False


def test_local_session_does_not_escalate_a_diva_session(loopback_client):
    diva = _account(id=2, email="wife@example.com", role="diva", diva_user="diva:" + "a" * 32)
    _auth_as(loopback_client, diva)
    response = _local_session(loopback_client)
    assert response.status_code == 403
    assert "set-cookie" not in {key.lower() for key in response.headers}


def test_login_page_has_no_credential_fields_and_uses_local_session():
    html = web_chat.HTML_FILE.read_text(encoding="utf-8")
    assert 'id="email"' not in html
    assert 'id="password"' not in html
    assert 'type="password"' not in html
    assert "/api/login" not in html
    assert "/api/local-session" in html
