"""Read-only MCP bridge to the production FINO Accounting REST API.

This server never connects to FINO's database and exposes no write operations.
It authenticates as a dedicated FINO viewer account and calls /api/v1 only.
"""
from __future__ import annotations

import asyncio
import os
import time
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer

BASE_URL = os.getenv("FINO_API_BASE_URL", "http://127.0.0.1:8001").rstrip("/")
API_PREFIX = "/api/v1"
USERNAME = os.getenv("FINO_MCP_USERNAME", "").strip()
PASSWORD = os.getenv("FINO_MCP_PASSWORD", "")

server = MCPServer(
    name="bixoheroai-fino-accounting",
    version="1.0.0",
    description="Read-only authenticated tools for the production FINO accounting and POS application.",
)

_PRIVATE_KEYS = {
    "phone", "mobile", "email", "address", "national_id", "tax_id",
    "tax_number", "bank_account", "password", "password_hash",
    "access_token", "refresh_token", "token",
}


def sanitize_payload(value: Any) -> Any:
    """Remove contact details and credentials while retaining accounting identifiers and values."""
    if isinstance(value, dict):
        return {
            str(key): sanitize_payload(item)
            for key, item in value.items()
            if str(key).casefold() not in _PRIVATE_KEYS
        }
    if isinstance(value, list):
        return [sanitize_payload(item) for item in value]
    return value


def _limit(value: int, maximum: int = 100) -> int:
    return max(1, min(int(value), maximum))


class FinoAPI:
    def __init__(self) -> None:
        self._access_token = ""
        self._refresh_token = ""
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def _login(self, client: httpx.AsyncClient) -> None:
        if not USERNAME or not PASSWORD:
            raise RuntimeError("FINO MCP viewer credentials are not configured.")
        response = await client.post(
            f"{API_PREFIX}/auth/login",
            json={"username": USERNAME, "password": PASSWORD},
        )
        response.raise_for_status()
        payload = response.json()
        self._access_token = str(payload["access_token"])
        self._refresh_token = str(payload["refresh_token"])
        self._expires_at = time.monotonic() + max(60, int(payload.get("expires_in", 1800)))

    async def _refresh_or_login(self, client: httpx.AsyncClient, force: bool = False) -> str:
        async with self._lock:
            if not force and self._access_token and time.monotonic() < self._expires_at - 60:
                return self._access_token
            if self._refresh_token:
                try:
                    response = await client.post(
                        f"{API_PREFIX}/auth/refresh",
                        json={"refresh_token": self._refresh_token},
                    )
                    response.raise_for_status()
                    payload = response.json()
                    self._access_token = str(payload["access_token"])
                    self._refresh_token = str(payload["refresh_token"])
                    self._expires_at = time.monotonic() + max(60, int(payload.get("expires_in", 1800)))
                    return self._access_token
                except httpx.HTTPError:
                    self._access_token = ""
                    self._refresh_token = ""
            await self._login(client)
            return self._access_token

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if not path.startswith("/"):
            raise ValueError("FINO API path must be absolute.")
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=20.0) as client:
            token = await self._refresh_or_login(client)
            response = await client.get(
                f"{API_PREFIX}{path}",
                params={key: value for key, value in (params or {}).items() if value is not None},
                headers={"Authorization": f"Bearer {token}"},
            )
            if response.status_code == 401:
                token = await self._refresh_or_login(client, force=True)
                response = await client.get(
                    f"{API_PREFIX}{path}",
                    params={key: value for key, value in (params or {}).items() if value is not None},
                    headers={"Authorization": f"Bearer {token}"},
                )
            response.raise_for_status()
            return sanitize_payload(response.json())

    async def health(self) -> dict[str, Any]:
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=8.0) as client:
            response = await client.get("/health")
            response.raise_for_status()
            return response.json()


api = FinoAPI()


@server.tool()
async def fino_health() -> dict:
    """تحقق من حالة تطبيق FINO الإنتاجي دون قراءة بيانات محاسبية."""
    return await api.health()


@server.tool()
async def fino_dashboard_summary() -> dict:
    """ملخص لوحة FINO: المبيعات والنقد وميزان المراجعة والأصناف الناقصة."""
    return await api.get("/dashboard/summary")


@server.tool()
async def fino_list_accounts(q: str | None = None, account_type: str | None = None,
                             is_active: bool | None = True, limit: int = 100,
                             offset: int = 0) -> Any:
    """ابحث في دليل الحسابات؛ قراءة فقط، مع حد أقصى 200 حساب في الاستدعاء."""
    return await api.get("/accounts", {
        "q": q, "account_type": account_type, "is_active": is_active,
        "limit": _limit(limit, 200), "offset": max(0, int(offset)),
    })


@server.tool()
async def fino_trial_balance(as_of: str | None = None) -> Any:
    """اعرض ميزان المراجعة حتى تاريخ محدد بصيغة YYYY-MM-DD أو حتى اليوم."""
    return await api.get("/reports/trial-balance", {"as_of": as_of})


@server.tool()
async def fino_balance_sheet(as_of: str | None = None) -> Any:
    """اعرض قائمة المركز المالي حتى تاريخ محدد بصيغة YYYY-MM-DD."""
    return await api.get("/reports/balance-sheet", {"as_of": as_of})


@server.tool()
async def fino_income_statement(date_from: str | None = None, date_to: str | None = None) -> Any:
    """اعرض قائمة الدخل لفترة؛ التاريخان بصيغة YYYY-MM-DD."""
    return await api.get("/reports/income-statement", {"date_from": date_from, "date_to": date_to})


@server.tool()
async def fino_general_ledger(account_id: int, date_from: str | None = None,
                              date_to: str | None = None) -> Any:
    """اعرض حركة حساب محدد في الأستاذ العام خلال فترة."""
    return await api.get("/reports/general-ledger", {
        "account_id": int(account_id), "date_from": date_from, "date_to": date_to,
    })


@server.tool()
async def fino_aging(party_type: str | None = None, as_of: str | None = None) -> Any:
    """اعرض أعمار الذمم المدينة أو الدائنة؛ party_type يمكن أن يكون customer أو supplier."""
    if party_type not in (None, "customer", "supplier"):
        raise ValueError("party_type must be customer or supplier.")
    return await api.get("/reports/aging", {"party_type": party_type, "as_of": as_of})


@server.tool()
async def fino_inventory_valuation() -> Any:
    """اعرض تقييم المخزون الحالي من تطبيق FINO."""
    return await api.get("/reports/inventory-valuation")


@server.tool()
async def fino_sales_summary(date_from: str | None = None, date_to: str | None = None) -> Any:
    """اعرض ملخص المبيعات لفترة محددة."""
    return await api.get("/reports/sales-summary", {"date_from": date_from, "date_to": date_to})


@server.tool()
async def fino_cash_flow(date_from: str | None = None, date_to: str | None = None) -> Any:
    """اعرض تقرير التدفقات النقدية المتاح داخل FINO للفترة المحددة."""
    return await api.get("/reports/cash-flow", {"date_from": date_from, "date_to": date_to})


@server.tool()
async def fino_monthly_trend(months: int = 6) -> Any:
    """اعرض الاتجاه الشهري للمبيعات والمؤشرات لفترة من 1 إلى 24 شهرًا."""
    return await api.get("/reports/monthly-trend", {"months": max(1, min(int(months), 24))})


@server.tool()
async def fino_list_products(q: str | None = None, low_stock: bool = False,
                             limit: int = 100, offset: int = 0) -> Any:
    """ابحث في الأصناف والمخزون؛ لا ينفذ أي تعديل على الكميات أو الأسعار."""
    return await api.get("/products", {
        "q": q, "low_stock": bool(low_stock), "limit": _limit(limit, 200),
        "offset": max(0, int(offset)),
    })


@server.tool()
async def fino_product_moves(product_id: int) -> Any:
    """اعرض سجل حركات صنف محدد في المخزون."""
    return await api.get(f"/products/{int(product_id)}/moves")


@server.tool()
async def fino_list_invoices(invoice_type: str | None = None, invoice_status: str | None = None,
                             date_from: str | None = None, date_to: str | None = None,
                             limit: int = 50, offset: int = 0) -> Any:
    """اعرض فواتير FINO بحد أقصى 100 فاتورة؛ لا ينشئ أو يرحّل فواتير."""
    return await api.get("/invoices", {
        "invoice_type": invoice_type, "invoice_status": invoice_status,
        "date_from": date_from, "date_to": date_to, "limit": _limit(limit, 100),
        "offset": max(0, int(offset)),
    })


@server.tool()
async def fino_get_invoice(invoice_id: int) -> Any:
    """اعرض فاتورة واحدة برقمها الداخلي، مع حجب بيانات الاتصال الشخصية."""
    return await api.get(f"/invoices/{int(invoice_id)}")


@server.tool()
async def fino_list_journals(date_from: str | None = None, date_to: str | None = None,
                             journal_type: str | None = None, source: str | None = None,
                             limit: int = 50, offset: int = 0) -> Any:
    """اعرض قيود اليومية؛ لا ينشئ أو يرحّل أو يعكس أي قيد."""
    return await api.get("/journals", {
        "date_from": date_from, "date_to": date_to, "journal_type": journal_type,
        "source": source, "limit": _limit(limit, 100), "offset": max(0, int(offset)),
    })


@server.tool()
async def fino_list_payments(payment_type: str | None = None, date_from: str | None = None,
                             date_to: str | None = None, limit: int = 50,
                             offset: int = 0) -> Any:
    """اعرض المقبوضات والمدفوعات مع حجب بيانات الاتصال الشخصية."""
    return await api.get("/payments", {
        "payment_type": payment_type, "date_from": date_from, "date_to": date_to,
        "limit": _limit(limit, 100), "offset": max(0, int(offset)),
    })


@server.tool()
async def fino_pos_z_report(report_date: str | None = None) -> Any:
    """اعرض تقرير إغلاق يوم نقطة البيع Z-Report لتاريخ YYYY-MM-DD."""
    return await api.get("/pos/z-report", {"report_date": report_date})


@server.tool()
async def fino_list_periods() -> Any:
    """اعرض الفترات المحاسبية وحالة كل فترة؛ لا يفتح أو يغلق أي فترة."""
    return await api.get("/periods")


@server.tool()
async def fino_list_categories(limit: int = 200) -> Any:
    """اعرض تصنيفات الأصناف في FINO."""
    return await api.get("/categories", {"limit": _limit(limit, 500)})


@server.tool()
async def fino_search_partners(q: str, partner_type: str | None = None,
                               limit: int = 20) -> Any:
    """ابحث عن عميل أو مورد بالاسم/الكود؛ يعيد الاسم والكود والمعرف فقط دون الهاتف أو البريد أو العنوان."""
    query = q.strip()
    if len(query) < 2:
        raise ValueError("اكتب حرفين على الأقل للبحث عن العميل أو المورد.")
    return await api.get("/partners", {
        "q": query, "partner_type": partner_type, "limit": _limit(limit, 50),
    })


# ------------------------------------------------- نطاق الاستشارات (قراءة فقط)
@server.tool()
async def fino_decision_pack(portfolio: str | None = None) -> Any:
    """حزمة قرار تجمع الدفتر والمحفظة وسلسلة الأثر الاقتصادي وآخر موجز مجلس النقاش."""
    return await api.get("/advisory/decision-pack", {"portfolio": portfolio})


@server.tool()
async def fino_transmission_chain() -> Any:
    """الموقف الاقتصادي المتسلسل: شروط عالمية ← مصر ← البورصة المصرية، مع سجل أثر قابل للتدقيق."""
    return await api.get("/advisory/transmission-chain")


@server.tool()
async def fino_list_signals(scope: str | None = None, limit: int = 50) -> Any:
    """اعرض الإشارات الاقتصادية المسجلة؛ النطاق global أو egypt أو egx."""
    return await api.get("/advisory/signals", {"scope": scope, "limit": _limit(limit, 200)})


@server.tool()
async def fino_list_council_briefs(limit: int = 10) -> Any:
    """اعرض موجزات مجلس النقاش بين SIRA وTIRO مع حالة الاتفاق والاعتراضات."""
    return await api.get("/advisory/council-briefs", {"limit": _limit(limit, 50)})


@server.tool()
async def fino_get_council_brief(brief_id: int) -> Any:
    """اعرض موجز مجلس نقاش محدد بتفاصيل الحجج والاعتراضات ومصدر كل معلومة."""
    return await api.get(f"/advisory/council-briefs/{int(brief_id)}")


@server.tool()
async def fino_list_theses() -> Any:
    """اعرض الأطروحات الاستثمارية المسجلة وحالتها ودرجة ثقتها."""
    return await api.get("/advisory/theses")


@server.tool()
async def fino_list_portfolios() -> Any:
    """اعرض المحافظ الورقية المسجلة في FINO."""
    return await api.get("/advisory/portfolios")


@server.tool()
async def fino_portfolio_valuation(portfolio_id: int) -> Any:
    """قيّم محفظة ورقية: القيمة الحالية والعادلة وتنبيه انتهاء حداثة الأسعار."""
    return await api.get(f"/advisory/portfolios/{int(portfolio_id)}/valuation")


@server.tool()
async def fino_list_projects() -> Any:
    """اعرض مشاريع باسل المسجلة مع الميزانية والصرف الفعلي."""
    return await api.get("/advisory/projects")


@server.tool()
async def fino_project_performance(project_id: int) -> Any:
    """اعرض أداء مشروع: الميزانية مقابل الصرف الفعلي ومعدل الإنجاز."""
    return await api.get(f"/advisory/projects/{int(project_id)}/performance")


async def main() -> None:
    await server.run_stdio_async()


if __name__ == "__main__":
    asyncio.run(main())
