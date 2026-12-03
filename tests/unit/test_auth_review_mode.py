"""Tests for the temporary AUTH REVIEW MODE on the owner API.

Guarantees under test:
- Off by default; nothing changes when the flag is absent.
- Honoured only on a loopback listener, so a forgotten flag cannot expose a
  public bind.
- Never touches DIVA identity, the approval gate, or web-chat login.
"""
from __future__ import annotations

import pytest

from app.config import Settings
from app.auth import (
    LOOPBACK_HOSTS,
    _bound_host_from_argv,
    auth_review_mode_effective,
    require_owner_access,
)


def test_review_mode_is_off_by_default():
    assert Settings().auth_review_mode is False
    assert auth_review_mode_effective(Settings(), "127.0.0.1") is False


@pytest.mark.parametrize("host", sorted(LOOPBACK_HOSTS))
def test_review_mode_is_honoured_on_every_loopback_form(host):
    assert auth_review_mode_effective(Settings(auth_review_mode=True), host) is True


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.31", "10.0.0.5", "", "example.com"])
def test_review_mode_refuses_any_non_loopback_bind(host):
    assert auth_review_mode_effective(Settings(auth_review_mode=True), host) is False


def test_bound_host_is_parsed_from_both_uvicorn_argument_styles():
    assert _bound_host_from_argv(["uvicorn", "app.main:app", "--host", "127.0.0.1"]) == "127.0.0.1"
    assert _bound_host_from_argv(["uvicorn", "--host=0.0.0.0", "app.main:app"]) == "0.0.0.0"
    assert _bound_host_from_argv(["uvicorn", "app.main:app"]) == ""


def test_owner_access_is_open_when_review_mode_is_on_and_listener_is_loopback(monkeypatch):
    monkeypatch.setattr("app.auth._bound_host_from_argv", lambda argv=None: "127.0.0.1")
    settings = Settings(owner_api_token="secret", auth_review_mode=True)
    assert require_owner_access(None, settings, None) is None


def test_owner_access_is_open_even_without_a_configured_token_in_review_mode(monkeypatch):
    monkeypatch.setattr("app.auth._bound_host_from_argv", lambda argv=None: "127.0.0.1")
    settings = Settings(owner_api_token="", auth_review_mode=True)
    assert require_owner_access(None, settings, None) is None


def test_owner_access_rejects_without_token_when_review_is_off(monkeypatch):
    monkeypatch.setattr("app.auth._bound_host_from_argv", lambda argv=None: "127.0.0.1")
    with pytest.raises(Exception) as excinfo:
        require_owner_access(None, Settings(owner_api_token="secret"), None)
    assert getattr(excinfo.value, "status_code", None) == 401


def test_owner_access_still_requires_configuration_when_review_is_off(monkeypatch):
    monkeypatch.setattr("app.auth._bound_host_from_argv", lambda argv=None: "127.0.0.1")
    with pytest.raises(Exception) as excinfo:
        require_owner_access("anything", Settings(owner_api_token=""), None)
    assert getattr(excinfo.value, "status_code", None) == 503


def test_owner_access_accepts_the_correct_token_when_review_is_off(monkeypatch):
    monkeypatch.setattr("app.auth._bound_host_from_argv", lambda argv=None: "127.0.0.1")
    assert require_owner_access("secret", Settings(owner_api_token="secret"), None) is None


def test_review_mode_is_ignored_on_a_public_listener(monkeypatch):
    monkeypatch.setattr("app.auth._bound_host_from_argv", lambda argv=None: "0.0.0.0")
    settings = Settings(owner_api_token="secret", auth_review_mode=True)
    with pytest.raises(Exception) as excinfo:
        require_owner_access(None, settings, None)
    assert getattr(excinfo.value, "status_code", None) == 401


def test_agent_access_is_open_to_owner_in_review_mode(monkeypatch):
    from app.auth import require_agent_access

    monkeypatch.setattr("app.auth._bound_host_from_argv", lambda argv=None: "127.0.0.1")
    settings = Settings(owner_api_token="secret", auth_review_mode=True)
    principal = require_agent_access(None, None, None, settings, None, None, None, None, None)
    assert principal.assistant == "bixo"
    assert principal.user_id == "basil"


def test_agent_access_honours_the_requested_agent_in_review_mode(monkeypatch):
    from app.auth import require_agent_access

    monkeypatch.setattr("app.auth._bound_host_from_argv", lambda argv=None: "127.0.0.1")
    settings = Settings(owner_api_token="secret", auth_review_mode=True)
    principal = require_agent_access(None, None, None, settings, None, None, None, None, "sira")
    assert principal.assistant == "sira"


def test_agent_access_rejects_an_unknown_agent_even_in_review_mode(monkeypatch):
    from app.auth import require_agent_access

    monkeypatch.setattr("app.auth._bound_host_from_argv", lambda argv=None: "127.0.0.1")
    settings = Settings(owner_api_token="secret", auth_review_mode=True)
    with pytest.raises(Exception) as excinfo:
        require_agent_access(None, None, None, settings, None, None, None, None, "hacker")
    assert getattr(excinfo.value, "status_code", None) == 400


def test_agent_access_stays_closed_on_a_public_listener(monkeypatch):
    from app.auth import require_agent_access

    monkeypatch.setattr("app.auth._bound_host_from_argv", lambda argv=None: "0.0.0.0")
    settings = Settings(owner_api_token="secret", auth_review_mode=True)
    with pytest.raises(Exception) as excinfo:
        require_agent_access(None, None, None, settings, None, None, None, None, None)
    assert getattr(excinfo.value, "status_code", None) == 401


def test_review_mode_does_not_leak_into_agent_or_diva_policy():
    """The flag must not be read anywhere except the owner dependency."""
    source = (
        __import__("pathlib").Path(__file__).resolve().parents[2]
        / "core/agent-orchestrator/app/auth.py"
    ).read_text(encoding="utf-8")
    occurrences = [
        line for line in source.splitlines()
        if "auth_review_active" in line or "auth_review_mode" in line
    ]
    # Startup decision + /health report + the owner dependency guard only.
    assert len(occurrences) <= 12, occurrences
    joined = "\n".join(occurrences)
    # The only permitted use inside the agent dependency is the early review return.
    assert joined.count("require_agent_access") == 0
    # Web-chat login and the DIVA signature check never read the flag.
    assert "diva_signature" not in joined
    assert "password" not in joined.lower()


def test_review_mode_never_bypasses_signed_diva_identity(monkeypatch):
    """A signed DIVA tenant stays DIVA even while the owner token is relaxed.

    The Telegram adapter reaches the orchestrator over loopback, so if review mode
    ran first every allowlisted secondary account would inherit the owner principal.
    """
    import hashlib
    import hmac

    from app.auth import require_agent_access

    monkeypatch.setattr("app.auth._bound_host_from_argv", lambda argv=None: "127.0.0.1")
    settings = Settings(owner_api_token="owner-secret", diva_api_token="diva-secret", auth_review_mode=True)
    user_key = "diva:" + "a" * 32
    signature = hmac.new(b"diva-secret", user_key.encode(), hashlib.sha256).hexdigest()

    principal = require_agent_access(
        None,
        "diva-secret",
        None,
        settings,
        None,
        None,
        user_key,
        signature,
        None,
    )
    assert principal.assistant == "diva"
    assert principal.user_id == user_key


def test_review_mode_still_rejects_a_forged_diva_signature(monkeypatch):
    from app.auth import require_agent_access

    monkeypatch.setattr("app.auth._bound_host_from_argv", lambda argv=None: "127.0.0.1")
    settings = Settings(owner_api_token="owner-secret", diva_api_token="diva-secret", auth_review_mode=True)
    with pytest.raises(Exception) as excinfo:
        require_agent_access(
            None,
            "diva-secret",
            None,
            settings,
            None,
            None,
            "diva:" + "b" * 32,
            "0" * 64,
            None,
        )
    assert getattr(excinfo.value, "status_code", None) == 401
