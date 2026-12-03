"""Read-only MCP adapter for the local POS API.

This integration deliberately exposes GET-only inventory, customer-name, and sales
summary tools. It never creates, edits, deletes, or adjusts POS records.
"""
from __future__ import annotations

import asyncio
import os
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer

BASE_URL = os.getenv("BIXOHEROAI_POS_API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
TIMEOUT = httpx.Timeout(8.0, connect=2.0)
MAX_PAGE_SIZE = 100

server = MCPServer(
    name="bixoheroai-pos-readonly",
    version="1.0.0",
    description="Read-only access to BIXO's local point-of-sale inventory, customers, and sales summaries",
)


async def _get_list(path: str, skip: int = 0, limit: int = 100) -> list[dict[str, Any]]:
    safe_skip = max(0, int(skip))
    safe_limit = max(1, min(int(limit), MAX_PAGE_SIZE))
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.get(
            f"{BASE_URL}{path}",
            params={"skip": safe_skip, "limit": safe_limit},
        )
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, list):
        raise TypeError("POS API returned an unexpected response format.")
    return [item for item in payload if isinstance(item, dict)]


async def _get_all(path: str, max_records: int = 5000) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for skip in range(0, max_records, MAX_PAGE_SIZE):
        page = await _get_list(path, skip=skip, limit=MAX_PAGE_SIZE)
        records.extend(page)
        if len(page) < MAX_PAGE_SIZE:
            break
    return records[:max_records]


def _error(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, httpx.HTTPStatusError):
        return {"ok": False, "error": "POS API rejected the read request.", "status_code": exc.response.status_code}
    if isinstance(exc, httpx.TimeoutException):
        return {"ok": False, "error": "POS API read timed out."}
    if isinstance(exc, httpx.HTTPError):
        return {"ok": False, "error": "POS API is unreachable."}
    return {"ok": False, "error": "POS API returned invalid data."}


@server.tool()
async def pos_health() -> dict[str, Any]:
    """Check whether the local POS API is responding; read-only."""
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.get(f"{BASE_URL}/")
            response.raise_for_status()
            payload = response.json()
        return {"ok": True, "service": "pos", "status_code": response.status_code, "details": payload}
    except Exception as exc:
        return _error(exc)


@server.tool()
async def pos_inventory_overview(low_stock_threshold: int = 5) -> dict[str, Any]:
    """Summarize product count, total units, and low-stock products without changing inventory."""
    try:
        products = await _get_all("/api/products")
        threshold = max(0, min(int(low_stock_threshold), 1000))
        quantities = [max(0, int(p.get("quantity", 0) or 0)) for p in products]
        low_stock = [
            {
                "id": p.get("id"),
                "sku": p.get("sku"),
                "name": p.get("name"),
                "quantity": max(0, int(p.get("quantity", 0) or 0)),
            }
            for p in products
            if int(p.get("quantity", 0) or 0) <= threshold
        ]
        return {
            "ok": True,
            "product_count": len(products),
            "total_units": sum(quantities),
            "low_stock_threshold": threshold,
            "low_stock_count": len(low_stock),
            "low_stock_products": low_stock,
        }
    except Exception as exc:
        return _error(exc)


@server.tool()
async def pos_search_products(query: str, limit: int = 20) -> dict[str, Any]:
    """Search local POS products by name, SKU, or description; returns price and stock only."""
    term = query.strip().casefold()
    if not term:
        return {"ok": False, "error": "A non-empty search term is required."}
    try:
        products = await _get_all("/api/products")
        matches = [
            {
                "id": p.get("id"),
                "sku": p.get("sku"),
                "name": p.get("name"),
                "description": p.get("description"),
                "price": p.get("price"),
                "quantity": p.get("quantity"),
            }
            for p in products
            if term in str(p.get("name", "")).casefold()
            or term in str(p.get("sku", "")).casefold()
            or term in str(p.get("description", "")).casefold()
        ]
        safe_limit = max(1, min(int(limit), 50))
        return {"ok": True, "count": len(matches[:safe_limit]), "products": matches[:safe_limit]}
    except Exception as exc:
        return _error(exc)


@server.tool()
async def pos_list_customers(skip: int = 0, limit: int = 50) -> dict[str, Any]:
    """List customer IDs and names only. Phone, email, and address are intentionally excluded."""
    try:
        customers = await _get_list("/api/customers", skip=skip, limit=limit)
        return {
            "ok": True,
            "count": len(customers),
            "customers": [{"id": c.get("id"), "name": c.get("name")} for c in customers],
        }
    except Exception as exc:
        return _error(exc)


@server.tool()
async def pos_sales_overview() -> dict[str, Any]:
    """Summarize recorded POS sales and total value; does not expose customer contact details."""
    try:
        sales = await _get_all("/api/sales")
        totals = [float(s.get("total", 0) or 0) for s in sales]
        return {
            "ok": True,
            "sales_count": len(sales),
            "total_sales_value": round(sum(totals), 2),
            "average_sale_value": round(sum(totals) / len(totals), 2) if totals else 0,
        }
    except Exception as exc:
        return _error(exc)


@server.tool()
async def pos_list_sales(skip: int = 0, limit: int = 50) -> dict[str, Any]:
    """List sale IDs, customer IDs, and totals only; no customer personal information."""
    try:
        sales = await _get_list("/api/sales", skip=skip, limit=limit)
        return {
            "ok": True,
            "count": len(sales),
            "sales": [
                {"id": s.get("id"), "customer_id": s.get("customer_id"), "total": s.get("total")}
                for s in sales
            ],
        }
    except Exception as exc:
        return _error(exc)


async def main() -> None:
    await server.run_stdio_async()


if __name__ == "__main__":
    asyncio.run(main())
