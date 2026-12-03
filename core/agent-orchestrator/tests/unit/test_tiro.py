import pytest

from app import tiro


def test_paper_accounts_are_separate_by_venue(tmp_path, monkeypatch):
    monkeypatch.setenv("BIXOHEROAI_TIRO_PAPER_DB_PATH", str(tmp_path / "paper.sqlite3"))
    egx = tiro.paper_account_summary("thndr")
    crypto = tiro.paper_account_summary("binance")

    assert egx["mode"] == crypto["mode"] == "PAPER_ONLY"
    assert (egx["currency"], egx["initial_cash"]) == ("EGP", 100_000.0)
    assert (crypto["currency"], crypto["initial_cash"]) == ("USDT", 10_000.0)
    assert egx["cash"] == egx["initial_cash"]
    assert crypto["cash"] == crypto["initial_cash"]


def test_paper_buy_sell_updates_cash_position_and_realized_pnl(tmp_path, monkeypatch):
    monkeypatch.setenv("BIXOHEROAI_TIRO_PAPER_DB_PATH", str(tmp_path / "paper.sqlite3"))
    buy = tiro.record_paper_fill("binance", "btcusdt", "buy", 0.1, 50_000)
    after_buy = tiro.paper_account_summary("binance")

    assert buy["mode"] == "PAPER_ONLY"
    assert buy["symbol"] == "BTCUSDT"
    assert buy["fee"] == pytest.approx(5.0)
    assert after_buy["cash"] == pytest.approx(4_995.0)
    assert after_buy["positions"][0]["quantity"] == pytest.approx(0.1)

    sell = tiro.record_paper_fill("binance", "BTCUSDT", "sell", 0.1, 51_000)
    after_sell = tiro.paper_account_summary("binance")

    assert sell["realized_pnl"] == pytest.approx(89.9)
    assert after_sell["positions"] == []
    assert after_sell["cash"] == pytest.approx(10_089.9)


def test_paper_ledger_rejects_short_selling_and_invalid_prices(tmp_path, monkeypatch):
    monkeypatch.setenv("BIXOHEROAI_TIRO_PAPER_DB_PATH", str(tmp_path / "paper.sqlite3"))
    with pytest.raises(ValueError, match="short selling is disabled"):
        tiro.record_paper_fill("thndr", "COMI", "sell", 1, 100)
    with pytest.raises(ValueError, match="positive"):
        tiro.record_paper_fill("binance", "BTCUSDT", "buy", 1, 0)
    with pytest.raises(ValueError, match="Invalid symbol"):
        tiro.record_paper_fill("binance", "BTC/USDT", "buy", 1, 100)


def test_paper_ledger_rejects_insufficient_virtual_cash(tmp_path, monkeypatch):
    monkeypatch.setenv("BIXOHEROAI_TIRO_PAPER_DB_PATH", str(tmp_path / "paper.sqlite3"))
    with pytest.raises(ValueError, match="Insufficient virtual cash"):
        tiro.record_paper_fill("binance", "BTCUSDT", "buy", 1, 20_000)


def test_position_size_respects_risk_budget_and_exposure_cap():
    result = tiro.tiro_position_size(
        equity=100_000,
        risk_pct=1,
        entry_price=100,
        stop_price=95,
        fee_rate=0.001,
        max_position_pct=20,
    )
    assert result["notional"] <= 20_000
    assert result["estimated_loss_at_stop_including_fees"] <= 1_000
    assert result["quantity"] > 0


def test_risk_reward_calculation_and_invalid_setup():
    result = tiro.tiro_risk_reward(100, 95, 115, "long")
    assert result["reward_to_risk"] == pytest.approx(3.0)
    with pytest.raises(ValueError, match="correct sides"):
        tiro.tiro_risk_reward(100, 105, 115, "long")


def test_tiro_has_only_public_or_local_paper_integrations():
    import json
    from pathlib import Path

    from app.agents import DOMAIN_TOOLSET_ALLOWLIST

    config_path = Path(__file__).parents[2] / "config" / "mcp_servers.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    assert "thndr" not in config["mcpServers"]
    # نطاق TIRO للبحث: أدوات قراءة عامة فقط (أخبار وبحث ويب)، بلا broker أو تنفيذ أوامر.
    trading_allowlist = DOMAIN_TOOLSET_ALLOWLIST["trading"]
    assert set(trading_allowlist) <= {"news", "web_research"}
    assert "news" in trading_allowlist
    for forbidden in ("thndr", "fino", "host_projects", "desktop_commander"):
        assert forbidden not in trading_allowlist


@pytest.mark.asyncio
async def test_tiro_reads_the_same_owner_memory_categories_as_other_agents(monkeypatch):
    from app.config import Settings
    from app.graph import load_memory

    captured = {}

    async def fake_search(settings, user_id, query, limit, memory_types):
        captured["user_id"] = user_id
        captured["memory_types"] = memory_types
        return []

    monkeypatch.setattr("app.graph.search_memories", fake_search)
    await load_memory(Settings(), "basil", "portfolio risk", domain="trading")

    assert captured["user_id"] == "basil"
    assert "personal_data" in captured["memory_types"]
    assert "conversation" in captured["memory_types"]
    assert "learning" in captured["memory_types"]


def test_tiro_has_no_live_order_or_account_access_tool():
    from app.agents import AgentFactory
    from app.config import Settings

    factory = AgentFactory(Settings(
        model_provider="ollama",
        ollama_model="qwen3:1.7b",
        ollama_fallback_enabled=False,
        mcp_config_path="/path/that/does/not/exist.json",
    ))
    trading_agent = factory.provider_chains["trading"][0][1]
    tool_names = set(trading_agent._function_toolset.tools)

    # أدوات TIRO الأساسية مطلوبة.
    assert {
        "tiro_position_size",
        "tiro_risk_reward",
        "tiro_binance_public_market_snapshot",
        "tiro_paper_account_summary",
        "tiro_record_paper_fill",
    } <= tool_names

    # أدوات مجلس النقاش بين SIRA وTIRO: محادثة وتحليل، بلا تنفيذ أوامر.
    assert {
        "council_open_session",
        "council_submit_claim",
        "council_challenge_claim",
        "council_get_brief",
        "council_publish_to_fino",
    } <= tool_names

    # الضمانة الأمنية: لا أداة أوامر حية ولا سحب أموال.
    forbidden = [
        name
        for name in tool_names
        if "live_order" in name
        or "withdraw" in name
        or "place_order" in name
        or "broker" in name
    ]
    assert forbidden == []
