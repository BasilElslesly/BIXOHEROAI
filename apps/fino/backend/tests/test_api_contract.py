"""اختبار عقد الواجهة: كل مسار تستدعيه الواجهة الأمامية موجود في الـ API.

يمنع انفصال الواجهة عن الخادم (Endpoint drift) عند تعديل أي منهما.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

FRONTEND_ENDPOINTS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "api" / "endpoints.ts"

pytestmark = pytest.mark.skipif(
    not FRONTEND_ENDPOINTS.is_file(), reason="ملف مسارات الواجهة غير موجود"
)


def _frontend_paths() -> list[str]:
    text = FRONTEND_ENDPOINTS.read_text(encoding="utf-8")
    literal_paths = re.findall(r'["`](/[A-Za-z0-9_\-/{}]+)["`]', text)
    return sorted(set(literal_paths))


def _normalise(path: str) -> str:
    """تحويل مسار فيه متغيّر (${id}) إلى صيغة OpenAPI، مع بادئة الـ API."""
    candidate = re.sub(r"\$\{[^}]+\}", "{param}", path)
    if candidate.startswith("/api/v1"):
        return candidate
    return f"/api/v1{candidate}"


def test_frontend_paths_exist_in_backend_openapi() -> None:
    from app.main import app

    spec = app.openapi()
    available = set(spec["paths"])

    missing: list[str] = []
    for path in _frontend_paths():
        candidate = _normalise(path)
        if candidate in available:
            continue
        # مطابقة مرنة: أي مسار OpenAPI يبدأ بنفس البادئة وينتهي بنفس الجزء
        prefix = candidate.split("{param}")[0]
        suffix = candidate.split("{param}")[-1]
        matched = any(
            existing.startswith(prefix) and existing.endswith(suffix) for existing in available
        )
        if not matched:
            missing.append(candidate)

    assert not missing, f"مسارات تستدعيها الواجهة وغير موجودة في الخادم: {missing}"


def test_backend_exposes_core_endpoints() -> None:
    from app.main import app

    spec = app.openapi()
    required = {
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/pos/sales",
        "/api/v1/pos/z-report",
        "/api/v1/invoices",
        "/api/v1/payments",
        "/api/v1/journals",
        "/api/v1/accounts",
        "/api/v1/periods",
        "/api/v1/reports/trial-balance",
        "/api/v1/reports/balance-sheet",
        "/api/v1/reports/income-statement",
        "/api/v1/reports/general-ledger",
        "/api/v1/reports/aging",
        "/api/v1/reports/inventory-valuation",
        "/api/v1/reports/sales-summary",
        "/api/v1/users",
        "/api/v1/audit-logs",
        "/api/v1/dashboard/summary",
    }
    assert required.issubset(set(spec["paths"])), required - set(spec["paths"])
