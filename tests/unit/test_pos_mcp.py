import asyncio
import importlib.util
from pathlib import Path

MODULE_PATH = Path(__file__).parents[2] / "integrations" / "pos" / "mcp_server.py"
spec = importlib.util.spec_from_file_location("bixoheroai_pos_mcp_test", MODULE_PATH)
pos = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pos)


def test_pos_inventory_tool_is_read_only_and_returns_stock_summary(monkeypatch):
    async def fake_get_all(path, max_records=5000):
        assert path == "/api/products"
        return [
            {"id": 1, "sku": "A1", "name": "Pen", "price": 10, "quantity": 4},
            {"id": 2, "sku": "A2", "name": "Notebook", "price": 20, "quantity": 30},
        ]

    monkeypatch.setattr(pos, "_get_all", fake_get_all)
    result = asyncio.run(pos.pos_inventory_overview(low_stock_threshold=5))
    assert result["ok"] is True
    assert result["product_count"] == 2
    assert result["total_units"] == 34
    assert result["low_stock_count"] == 1
    assert result["low_stock_products"][0]["sku"] == "A1"


def test_pos_customer_tool_excludes_personal_contact_fields(monkeypatch):
    async def fake_get_list(path, skip=0, limit=100):
        assert path == "/api/customers"
        return [{
            "id": 7,
            "name": "Customer",
            "phone": "private-phone",
            "email": "private-email",
            "address": "private-address",
        }]

    monkeypatch.setattr(pos, "_get_list", fake_get_list)
    result = asyncio.run(pos.pos_list_customers())
    assert result["ok"] is True
    assert result["customers"] == [{"id": 7, "name": "Customer"}]
    assert "phone" not in str(result)
    assert "email" not in str(result)
    assert "address" not in str(result)
