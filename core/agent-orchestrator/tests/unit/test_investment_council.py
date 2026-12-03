"""اختبارات مجلس النقاش بين SIRA وTIRO."""

from __future__ import annotations

import os

from app.investment_council import (
    build_brief,
    challenge_claim,
    compute_agreement,
    detect_conflicts,
    open_session,
    publish_to_fino,
    submit_claim,
)


def _sira_claim(session_id: str) -> str:
    result = submit_claim(
        session_id,
        "sira",
        "support",
        "أسعار الطاقة العالمية ترتفع وتدفع التضخم في مصرImports",
        evidence_url="https://example.invalid/energy",
        evidence_source="مصدر اختبار",
        evidence_date="2026-11-20",
        confidence=0.8,
    )
    return result["id"]


def _tiro_claim(session_id: str) -> str:
    result = submit_claim(
        session_id,
        "tiro",
        "oppose",
        "سوق بورصة مصر لا يعكس ارتفاع تكلفة الطاقة بين المصدري",
        evidence_url="https://example.invalid/market",
        evidence_source="مصدر سوق",
        evidence_date="2026-11-20",
        confidence=0.6,
    )
    return result["id"]


def test_open_session_returns_instructions() -> None:
    session = open_session("أثر أسعار الطاقة على البورصة المصرية")
    assert session["session_id"]
    assert "sira" in session["agents"]
    assert "tiro" in session["agents"]
    assert session["max_rounds"] >= 1


def test_claims_rounds_and_agreement() -> None:
    session_id = open_session("سعر الفائدة")["session_id"]
    _sira_claim(session_id)
    _tiro_claim(session_id)
    brief = build_brief.__globals__["get_session"](session_id)
    agreement = compute_agreement(brief)
    assert 0.0 <= agreement <= 1.0
    assert brief.rounds_used() == 1


def test_challenge_is_recorded_and_creates_dissent() -> None:
    session_id = open_session("موضوع خلاف")["session_id"]
    claim_id = _sira_claim(session_id)
    _tiro_claim(session_id)
    outcome = challenge_claim(
        session_id,
        "tiro",
        claim_id,
        "الدليل يعطي تحديثااقتصاديا والتوقيت غير واضح",
    )
    assert outcome["challenge_count"] == 1
    from app.investment_council import get_session

    brief = build_brief(get_session(session_id))
    assert "tiro" in (brief["dissent"] or "")
    assert brief["evidence_count"] >= 2


def test_conflicts_are_detected_on_shared_terms() -> None:
    session_id = open_session("الطاقة")["session_id"]
    _sira_claim(session_id)
    _tiro_claim(session_id)
    from app.investment_council import get_session

    session = get_session(session_id)
    conflicts = detect_conflicts(session)
    assert conflicts
    assert conflicts[0]["agent_a"] != conflicts[0]["agent_b"]


def test_short_claim_is_rejected() -> None:
    session_id = open_session("اختبار")["session_id"]
    try:
        submit_claim(session_id, "sira", "support", "ا")
    except ValueError as exc:
        assert "قصير" in str(exc)
    else:
        raise AssertionError("كان يجب رفض الحجة القصيرة")


def test_publish_without_token_is_refused(monkeypatch) -> None:
    monkeypatch.delenv("FINO_INTERNAL_TOKEN", raising=False)
    outcome = publish_to_fino({"topic": "اختبار"})
    assert outcome["published"] is False
    assert "FINO_INTERNAL_TOKEN" in outcome["reason"]


def test_publish_sends_to_fino_endpoint(monkeypatch) -> None:
    calls: dict[str, object] = {}

    class FakeResponse:
        status_code = 201

        @staticmethod
        def json() -> dict:
            return {"id": 1, "status": "consensus"}

    def fake_post(url, json=None, headers=None, timeout=None):
        calls["url"] = url
        calls["headers"] = headers
        calls["json"] = json
        return FakeResponse()

    import app.investment_council as council

    monkeypatch.setenv("FINO_INTERNAL_TOKEN", "unit-token")
    monkeypatch.setenv("FINO_BASE_URL", "http://127.0.0.1:8001")
    monkeypatch.setattr(council.httpx, "post", fake_post)

    outcome = publish_to_fino({"topic": "اختبار", "arguments": []})
    assert outcome["published"] is True
    assert calls["url"].endswith("/api/v1/advisory/internal/council-briefs")
    assert calls["headers"]["X-FINO-Internal-Token"] == "unit-token"
    assert os.getenv("FINO_INTERNAL_TOKEN") == "unit-token"
