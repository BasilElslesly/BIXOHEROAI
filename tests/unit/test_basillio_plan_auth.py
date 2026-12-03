"""أدلة صلاحيات المالك على نقاط BASILLIO الجديدة (طلب المالك — أدلة التنفيذ).

يغطي:
- رفض الطلب بلا هوية (401) عندما تكون المصادقة مفروضة (review mode OFF).
- رفض هوية غير مصرح لها (توكن خاطئ ⇒ 401).
- التوكن الصحيح يعبر الحاجز (لا يُرفض 401) حتى لو فشل الهدف لسبب آخر (503 بلا قاعدة).
- وضع المراجعة على loopback يفتح النقاط فعليًا (حالة الإنتاج الحالية — موثقة للمالك).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
for path in (str(ROOT), str(ORCHESTRATOR)):
    if path not in sys.path:
        sys.path.insert(0, path)

from fastapi.testclient import TestClient  # noqa: E402

from app.auth import _bound_host_from_argv  # noqa: E402
from app.config import Settings, get_settings  # noqa: E402

ENDPOINTS = (
    ("GET", "/v1/basillio/plans"),
    ("POST", "/v1/basillio/plans/{plan_id}/ready"),
    ("POST", "/v1/basillio/plans/{plan_id}/pause"),
    ("POST", "/v1/basillio/plans/{plan_id}/resume"),
    ("POST", "/v1/basillio/plans/{plan_id}/cancel"),
    ("POST", "/v1/basillio/plans/{plan_id}/claim"),
    ("POST", "/v1/basillio/plans/{plan_id}/mirror-flowplan"),
    ("POST", "/v1/basillio/tasks/{task_id}/result"),
    ("POST", "/v1/basillio/tasks/{task_id}/resume"),
    ("POST", "/v1/basillio/tasks/{task_id}/heartbeat"),
    ("POST", "/v1/basillio/planner/recover"),
)


def _client(monkeypatch, settings: Settings) -> TestClient:
    from app.main import app

    monkeypatch.setattr("app.auth._bound_host_from_argv", lambda argv=None: "127.0.0.1")
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app, raise_server_exceptions=False)


def _sample_path(template: str) -> str:
    return template.format(
        plan_id="00000000-0000-0000-0000-000000000000",
        task_id="00000000-0000-0000-0000-000000000000",
    )


@pytest.mark.parametrize("method,template", ENDPOINTS)
def test_owner_endpoints_reject_without_token_when_auth_enforced(monkeypatch, method, template):
    """بلا توكن: 401 — الحماية مفروضة فعليًا على كل نقطة BASILLIO."""
    client = _client(monkeypatch, Settings(owner_api_token="secret", auth_review_mode=False))
    response = client.request(method, _sample_path(template))
    assert response.status_code == 401, response.status_code


@pytest.mark.parametrize("method,template", ENDPOINTS)
def test_owner_endpoints_reject_a_wrong_token_when_auth_enforced(monkeypatch, method, template):
    """توكن خاطئ: 401 — الهوية غير المصرح لها مرفوضة."""
    client = _client(monkeypatch, Settings(owner_api_token="secret", auth_review_mode=False))
    response = client.request(
        method, _sample_path(template), headers={"X-BIXOHEROAI-Owner-Token": "wrong"}
    )
    assert response.status_code == 401, response.status_code


@pytest.mark.parametrize("method,template", ENDPOINTS)
def test_owner_endpoints_accept_the_correct_token_when_auth_enforced(monkeypatch, method, template):
    """التوكن الصحيح يعبر الحاجز: لا 401 (قد يفشل الهدف بـ422/503 لكن ليس بـ401)."""
    client = _client(monkeypatch, Settings(owner_api_token="secret", auth_review_mode=False))
    response = client.request(
        method, _sample_path(template), headers={"X-BIXOHEROAI-Owner-Token": "secret"}
    )
    assert response.status_code != 401, response.status_code


def test_diva_token_cannot_pass_owner_gate(monkeypatch):
    """توكن DIVA (مستخدم ثانوي) لا يعبر بوابة المالك."""
    client = _client(
        monkeypatch,
        Settings(owner_api_token="secret", diva_api_token="diva-secret", auth_review_mode=False),
    )
    response = client.get(
        "/v1/basillio/plans", headers={"X-BIXOHEROAI-Diva-Token": "diva-secret"}
    )
    assert response.status_code == 401, response.status_code


def test_review_mode_on_loopback_actually_opens_the_endpoints(monkeypatch):
    """حالة الإنتاج الحالية: review mode + loopback ⇒ الوصول مفتوح فعليًا (موثق للمالك)."""
    client = _client(
        monkeypatch, Settings(owner_api_token="secret", auth_review_mode=True)
    )
    response = client.get("/v1/basillio/plans")
    assert response.status_code != 401, response.status_code
