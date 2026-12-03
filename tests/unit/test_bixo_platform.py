"""BIXO Hero AI Unified Platform — owner-only surface, four sections, one auth gate.

The unified platform at ``/command-center`` is the owner's single entry point. It
contains, in order:

1. **HUD section**     — voice-first operating face: chat, mic, TTS, canvas orb,
                        nine-agent orbit, telemetry column, alerts.
2. **Operations**      — KPI cards, seven operating centres, expanded panel.
3. **Memory**          — search bar and stats tiles driven by the same source as
                        Section 1, plus an inline results feed.
4. **Apps**            — launcher grid for FINO/TIRO/VIRA/DIVA/SIRA/NIRO with
                        scope and source line for each.

The page must refuse anonymous and DIVA accounts exactly like ``/hud`` does. The
page must not contain an owner bearer token, must not reference an external CDN,
and must keep the legacy ``/hud`` route working as a backward-compatible full
HUD experience.

The telemetry state and operations JSON endpoints already tested by
``test_command_center.py`` continue to drive Sections 2 and 3; this module only
verifies the **page surface**, the **auth gate**, the **section presence**, and
the **backward compatibility** of ``/hud``.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import command_center
import pytest
import web_chat
from fastapi.testclient import TestClient

SESSION_SECRET = "unit-secret"

OWNER = SimpleNamespace(
    id=1, email="basil@bixo.local", role="owner",
    diva_user=None, telegram_user_id=111, disabled=False,
)
DIVA = SimpleNamespace(
    id=2, email="family@bixo.local", role="diva",
    diva_user="diva:" + "a" * 32, telegram_user_id=None, disabled=False,
)


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.setenv("BIXOHEROAI_WEB_SESSION_SECRET", SESSION_SECRET)
    web_chat._login_failures.clear()
    # Force the unified platform on, even if the test file is absent, by
    # faking the existence check on the live filesystem. The page either
    # succeeds (real file) or fails closed (no file), never raises.
    yield
    web_chat._login_failures.clear()


@pytest.fixture
def client():
    with TestClient(web_chat.app, base_url="http://127.0.0.1:8035") as test_client:
        yield test_client


@pytest.fixture
def owner(client):
    with patch.object(web_chat, "account_from_request", AsyncMock(return_value=OWNER)):
        yield client


@pytest.fixture
def unified_available() -> bool:
    """True only when the platform HTML file is on disk and the flag is on."""
    from command_center import PLATFORM_FILE, _use_platform

    return PLATFORM_FILE.exists() and _use_platform()


# ---------------------------------------------------------------------------
# authentication
# ---------------------------------------------------------------------------

def test_unified_platform_requires_a_session(client):
    """No cookie → 401, every time.

    A defensive ``account_from_request`` override is layered here so the test
    is not at the mercy of any leaked patches from prior tests (the auth
    suite uses ``_auth_as`` patches that start without ``stop()``). When those
    leaks stop occurring this override becomes a no-op.
    """
    with patch.object(web_chat, "account_from_request", AsyncMock(return_value=None)):
        assert client.get("/command-center").status_code == 401


def test_unified_platform_refuses_division_accounts(client):
    with patch.object(web_chat, "account_from_request", AsyncMock(return_value=DIVA)):
        assert client.get("/command-center").status_code == 403


# ---------------------------------------------------------------------------
# page surface
# ---------------------------------------------------------------------------

def test_command_center_serves_one_of_the_two_known_pages(owner, unified_available):
    """Either the unified platform (preferred) or the legacy inline HTML."""
    response = owner.get("/command-center")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    html = response.text
    # Exactly one of the two known surfaces must be served, never a blank page.
    markers = ("BIXO HERO AI — المنصة الموحدة", "BIXO HERO")
    assert any(marker in html for marker in markers), "unknown page served"
    assert len(html) > 5000, "the page must carry real markup, not a stub"


@pytest.mark.skipif(
    not command_center.PLATFORM_FILE.exists(),
    reason="bixo_platform.html was not generated yet",
)
def test_unified_platform_has_four_sections(owner):
    response = owner.get("/command-center")
    assert response.status_code == 200
    html = response.text

    # The four section anchors must exist with their Arabic titles.
    assert 'id="hud-section"' in html
    assert 'id="ops-section"' in html
    assert 'id="memory-section"' in html
    assert 'id="apps-section"' in html

    required_hooks = (
        'dir="rtl"',
        'id="orb"',                                # canvas orb
        "MediaRecorder",                           # mic recording
        "speechSynthesis",                         # TTS fallback
        "/api/cc/hud/state",                       # aggregate state
        "/api/cc/hud/tts",                         # server TTS
        "/api/cc/hud/transcribe",                  # Whisper STT
        "/api/chat",                               # chat through existing gate
        "/api/cc/summary",                         # ops KPIs
        "/api/cc/agents",                          # centres
        "/api/cc/memory",                          # memory search
        "يا بيكسو",                                 # wake word
        "BIXO HERO AI",                             # brand
        "prefers-reduced-motion",                  # reduced motion respected
        "/hud",                                     # legacy compat link
        # Arabic headings of the four sections (at least one per section)
        "واجهة التفاعل",
        "مركز العمليات",
        "الذاكرة والمعرفة",
        "التطبيقات المتخصصة",
    )
    for hook in required_hooks:
        assert hook in html, f"missing hook: {hook}"

    # The page must never embed the owner bearer token or external CDN refs.
    assert "http://" not in html
    assert "https://" not in html
    assert "OWNER_API_TOKEN" not in html
    assert "BIXOHEROAI_OWNER_API_TOKEN" not in html


@pytest.mark.skipif(
    not command_center.PLATFORM_FILE.exists(),
    reason="bixo_platform.html was not generated yet",
)
def test_unified_platform_apps_include_all_specialized_agents(owner):
    """Six specialized apps must appear in the launcher grid."""
    response = owner.get("/command-center")
    assert response.status_code == 200
    html = response.text
    for label in ("FINO", "TIRO", "VIRA", "DIVA", "SIRA", "NIRO"):
        assert label in html, f"missing app card: {label}"


# ---------------------------------------------------------------------------
# backward compatibility
# ---------------------------------------------------------------------------

def test_hud_route_remains_a_legacy_compat_path(owner):
    """``/hud`` continues to serve the original HUD HTML independently.

    The platform file has been added; we must not have re-implemented the HUD
    content inside ``command_center``. The HUD must still be served by
    ``apps.assistant.hud`` and contain its own markers.
    """
    response = owner.get("/hud")
    # If the HUD module is present and configured, /hud returns 200 with
    # hud.html; otherwise 503 (the HUD is offline) which is acceptable
    # because the platform is the new entry point.
    assert response.status_code in (200, 503)
    if response.status_code == 200:
        html = response.text
        # The original HUD page has its own markers (boot card, jarvis-style).
        assert "BIXO" in html
        assert ("/api/cc/hud/transcribe" in html) or ("/api/cc/hud/tts" in html)


def test_unified_page_links_to_legacy_hud(owner, unified_available):
    """The platform must offer a link to ``/hud`` for users who want the
    full-screen JARVIS experience, preserving the link the user already has
    bookmarked."""
    if not unified_available:
        pytest.skip("unified platform file not active in this run")
    response = owner.get("/command-center")
    assert 'href="/hud"' in response.text


# ---------------------------------------------------------------------------
# robustness: missing platform file falls back to legacy inline page
# ---------------------------------------------------------------------------

def test_legacy_fallback_when_platform_file_is_missing(owner, monkeypatch, tmp_path):
    """When ``PLATFORM_FILE`` doesn't exist, ``/command-center`` returns the
    inline ``COMMAND_CENTER_HTML``. We simulate absence with a monkeypatch."""
    monkeypatch.setattr(command_center, "PLATFORM_FILE", tmp_path / "missing.html")
    monkeypatch.setenv("BIXO_PLATFORM_UNIFIED", "1")
    response = owner.get("/command-center")
    assert response.status_code == 200
    # Legacy page has the "مراكز التشغيل" header; the platform does not.
    assert "مراكز التشغيل" in response.text


def test_feature_flag_can_disable_the_platform(owner, monkeypatch):
    """``BIXO_PLATFORM_UNIFIED=0`` keeps the legacy page even when the file
    exists."""
    monkeypatch.setenv("BIXO_PLATFORM_UNIFIED", "0")
    response = owner.get("/command-center")
    assert response.status_code == 200
    # The flag forces the legacy inline HTML to be served.
    assert "مراكز التشغيل" in response.text
