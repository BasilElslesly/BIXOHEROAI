"""Owner HUD surface: owner-only access, telemetry aggregation, speech sandbox.

The HUD is a display surface, not a new authority path:
* every route must refuse anonymous and secondary (DIVA) sessions;
* the aggregation must survive a dead orchestrator instead of blanking;
* speech synthesis must never put owner text on argv or run a shell.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import hud
import pytest
import web_chat
from fastapi.testclient import TestClient

SESSION_SECRET = "unit-secret"

OWNER = SimpleNamespace(
    id=1,
    email="basil@bixo.local",
    role="owner",
    diva_user=None,
    telegram_user_id=111,
    disabled=False,
)
DIVA = SimpleNamespace(
    id=2,
    email="family@bixo.local",
    role="diva",
    diva_user="diva:" + "a" * 32,
    telegram_user_id=None,
    disabled=False,
)

HEALTH = {
    "status": "ok",
    "persistence": "postgres",
    "auth": "enforced",
    "content_guard": {"status": "active", "guarded_agents": 9, "total_agents": 9},
    "estop": {"enabled": False},
    "mcp": {"configured": 3, "status": "ok"},
}
DRIFT_CLEAN = {"status": "clean", "count": 0, "findings": []}
APPROVALS = {"count": 1, "approvals": [{"code": "abc123", "summary": "نشر تحديث", "agent": "bixo"}]}
PROJECTS = {
    "count": 2,
    "projects": [
        {"slug": "fino", "status": "قيد العمل", "progress": 60, "stack": "FastAPI"},
        {"slug": "sira", "status": "حديث", "progress": 10, "stack": "python"},
    ],
}
MEMORY = {"total": 771, "embedded": 707}


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    """Never read the real operations file and never leak the speech limiter."""
    monkeypatch.setattr(hud, "_operations", list)
    monkeypatch.setenv("BIXOHEROAI_WEB_SESSION_SECRET", SESSION_SECRET)
    web_chat._login_failures.clear()
    hud._reset_tts_limiter()
    yield
    hud._reset_tts_limiter()
    web_chat._login_failures.clear()


@pytest.fixture
def client():
    with TestClient(web_chat.app, base_url="http://127.0.0.1:8035") as test_client:
        yield test_client


@pytest.fixture
def orchestrator(monkeypatch):
    payloads = {
        "/health": HEALTH,
        "/v1/system/service-drift": DRIFT_CLEAN,
        "/v1/agent/approvals": APPROVALS,
        "/v1/dashboard/projects": PROJECTS,
        "/v1/dashboard/memory/stats": MEMORY,
        "/v1/usage/summary": {"rows": []},
        "/v1/usage/runs": {"runs": [{"run_id": "r1", "agent_id": "bixo", "total_tokens": 120}]},
    }

    async def fake_get(path, params=None):
        return payloads.get(path)

    monkeypatch.setattr(web_chat.command_center, "_get", fake_get)
    return payloads


@pytest.fixture
def owner(client):
    with patch.object(web_chat, "account_from_request", AsyncMock(return_value=OWNER)):
        yield client


# ---------------------------------------------------------------------------
# authentication
# ---------------------------------------------------------------------------

def test_hud_routes_require_a_session(client):
    assert client.get("/hud").status_code == 401
    assert client.get("/api/cc/hud/state").status_code == 401
    assert client.get("/api/cc/hud/usage").status_code == 401
    assert client.get("/api/cc/hud/voices").status_code == 401
    assert client.post("/api/cc/hud/tts", json={"text": "مرحبا"}).status_code == 401


def test_secondary_account_is_refused_by_every_hud_route(client):
    with patch.object(web_chat, "account_from_request", AsyncMock(return_value=DIVA)):
        assert client.get("/hud").status_code == 403
        assert client.get("/api/cc/hud/state").status_code == 403
        assert client.get("/api/cc/hud/usage").status_code == 403
        assert client.get("/api/cc/hud/voices").status_code == 403
        assert client.post("/api/cc/hud/tts", json={"text": "مرحبا"}).status_code == 403


def test_unconfigured_hud_fails_closed(owner):
    with patch.object(hud, "cc", None):
        assert owner.get("/hud").status_code == 503


# ---------------------------------------------------------------------------
# page
# ---------------------------------------------------------------------------

def test_hud_page_is_the_jarvis_surface(owner):
    response = owner.get("/hud")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    html = response.text

    required_hooks = (
        'dir="rtl"',
        'id="orb"',
        "MediaRecorder",
        "speechSynthesis",
        "/api/cc/hud/state",
        "/api/cc/hud/tts",
        "/api/cc/hud/transcribe",
        "/api/chat",
        "prefers-reduced-motion",
        "يا بيكسو",
        "BIXO HERO AI",
        "command-center",
    )
    for hook in required_hooks:
        assert hook in html, hook

    # Offline-capable and no secret in the page.
    assert "http://" not in html
    assert "https://" not in html
    assert "OWNER_API_TOKEN" not in html
    assert "BIXOHEROAI_OWNER_API_TOKEN" not in html


# ---------------------------------------------------------------------------
# telemetry
# ---------------------------------------------------------------------------

def test_state_aggregates_real_endpoints(owner, orchestrator):
    response = owner.get("/api/cc/hud/state")
    assert response.status_code == 200
    data = response.json()

    assert data["core"]["status"] == "ok"
    assert data["core"]["estop"] is False
    assert len(data["agents"]) == 9
    assert data["kpis"]["projects"] == {"value": 2, "label": "المشروعات", "open": 2}
    assert data["kpis"]["approvals"]["value"] == 1
    assert data["kpis"]["tasks"]["value"] == 0
    assert data["memory"] == {"total": 771, "embedded": 707}
    assert data["approvals"][0]["code"] == "abc123"
    assert [p["slug"] for p in data["projects"]] == ["fino", "sira"]
    assert data["degraded"] == []
    assert data["voice"]["max_chars"] == hud.TTS_MAX_CHARS
    assert any("موافقة" in alert["text"] for alert in data["alerts"])


def test_state_survives_a_dead_orchestrator(owner, monkeypatch):
    async def dead(path, params=None):
        if path == "/health":
            return
        raise RuntimeError("orchestrator down")

    monkeypatch.setattr(web_chat.command_center, "_get", dead)
    response = owner.get("/api/cc/hud/state")
    assert response.status_code == 200
    data = response.json()
    assert set(data["degraded"]) == {"health", "drift", "approvals", "projects", "memory"}
    assert data["core"]["status"] == "غير معروف"
    assert data["kpis"]["agents"]["value"] == 9
    assert any(alert["level"] == "bad" and "المنسّق" in alert["text"] for alert in data["alerts"])


def test_state_reports_estop_and_drift(owner, monkeypatch):
    async def degraded_get(path, params=None):
        if path == "/health":
            return {**HEALTH, "estop": {"enabled": True}}
        if path == "/v1/system/service-drift":
            return {"status": "drift", "count": 1, "findings": [{"unit": "bixoheroai-fino.service", "kind": "manual_process"}]}
        return None

    monkeypatch.setattr(web_chat.command_center, "_get", degraded_get)
    data = owner.get("/api/cc/hud/state").json()
    assert data["core"]["estop"] is True
    assert data["drift"]["count"] == 1
    assert all(agent["status"] == "موقوف" for agent in data["agents"])
    levels = {alert["level"] for alert in data["alerts"]}
    assert "bad" in levels and "warn" in levels


def test_usage_endpoint_degrades_without_ledger(owner, monkeypatch):
    async def no_usage(path, params=None):
        return None

    monkeypatch.setattr(web_chat.command_center, "_get", no_usage)
    data = owner.get("/api/cc/hud/usage").json()
    assert data["available"] is False
    assert data["runs"] == []



def test_microphone_transcription_is_owner_only_and_uses_local_whisper(owner, monkeypatch):
    from app.media import speech
    from app.media.base import Transcript

    async def fake_transcribe(audio, language=None):
        assert audio == b"test-audio"
        assert language == "ar"
        return Transcript("اختبار صوتي", "ar", "local_whisper", "faster-whisper small")

    monkeypatch.setattr(speech, "transcribe_audio", fake_transcribe)
    response = owner.post("/api/cc/hud/transcribe", files={"file": ("mic.webm", b"test-audio", "audio/webm")})
    assert response.status_code == 200
    assert response.json()["text"] == "اختبار صوتي"
    assert response.json()["provider"] == "local_whisper"


# ---------------------------------------------------------------------------
# speech
# ---------------------------------------------------------------------------

def test_voice_endpoint_advertises_egyptian_neural_voice(owner):
    voices = owner.get("/api/cc/hud/voices").json()
    assert voices["server_tts"] is True
    assert voices["engine"] == "Edge TTS (ar-EG-SalmaNeural)"
    assert voices["voices"] == ["ar-EG-SalmaNeural"]


def test_tts_rejects_unknown_voice_and_oversized_text(owner, monkeypatch):
    monkeypatch.setattr(hud, "_tts_binary", lambda: "/bin/true")
    assert owner.post("/api/cc/hud/tts", json={"text": "مرحبا", "voice": "en"}).status_code == 400
    assert owner.post("/api/cc/hud/tts", json={"text": "ا" * (hud.TTS_MAX_CHARS + 1)}).status_code == 422
    assert owner.post("/api/cc/hud/tts", json={"text": "   "}).status_code == 400


def test_tts_returns_neural_audio_and_is_rate_limited(owner, monkeypatch):
    from app.media import speech
    from app.media.base import MediaAsset

    async def fake_synthesize(text, voice="auto", rate="+0%"):
        assert voice == "salma"
        return MediaAsset(b"ID3" + b"\x00" * 64, "audio/mpeg", ".mp3", "edge_tts", "ar-EG-SalmaNeural")

    monkeypatch.setattr(speech, "synthesize_speech", fake_synthesize)
    monkeypatch.setattr(hud, "TTS_RATE_LIMIT", 2)
    hud._reset_tts_limiter()

    first = owner.post("/api/cc/hud/tts", json={"text": "مرحبا بك"})
    assert first.status_code == 200
    assert first.headers["content-type"].startswith("audio/mpeg")
    assert first.headers["cache-control"] == "no-store"
    assert first.content.startswith(b"ID3")

    assert owner.post("/api/cc/hud/tts", json={"text": "مرحبا بك"}).status_code == 200
    assert owner.post("/api/cc/hud/tts", json={"text": "مرحبا بك"}).status_code == 429


def test_tts_engine_failure_is_not_a_crash(owner, monkeypatch):
    from app.media import speech

    async def neural_boom(*args, **kwargs):
        raise RuntimeError("edge tts unavailable")

    def local_boom(data):
        raise RuntimeError("espeak-ng failed")

    monkeypatch.setattr(speech, "synthesize_speech", neural_boom)
    monkeypatch.setattr(hud, "_synthesize", local_boom)
    assert owner.post("/api/cc/hud/tts", json={"text": "مرحبا"}).status_code == 503


@pytest.mark.skipif(not hud._tts_available(), reason="espeak-ng is not installed")
def test_espeak_never_receives_text_as_an_option():
    """A reply starting with '-' must be spoken, not parsed as an espeak flag."""
    audio = hud._synthesize(hud.TTSRequest(text="-f /etc/passwd --stdout", voice="ar", rate=150, pitch=45))
    assert audio.startswith(b"RIFF")
    assert len(audio) > 1000


@pytest.mark.skipif(not hud._tts_available(), reason="espeak-ng is not installed")
def test_tts_endpoint_speaks_real_arabic(owner):
    response = owner.post("/api/cc/hud/tts", json={"text": "مرحبا يا باسل، الشاشة جاهزة."})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(("audio/mpeg", "audio/wav"))
    assert len(response.content) > 1000
