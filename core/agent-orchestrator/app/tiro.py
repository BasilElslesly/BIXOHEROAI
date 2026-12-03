"""TIRO trading research tools and an isolated, non-broker paper ledger.

No function in this module can authenticate to a broker or submit a live order.
"""
from __future__ import annotations

import math
import os
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import httpx

TIRO_INSTRUCTIONS = """
أنت TIRO (Trading Intelligence & Research Operator) داخل BIXO Hero AI.
مهمتك البحث والتحليل وإدارة محفظة افتراضية Paper Trading فقط في المرحلة الحالية.
لا يوجد لديك أي تصريح أو أداة لإرسال أوامر حقيقية إلى Thndr أو Binance.

قواعد إلزامية:
1) افصل دائمًا بين: البيانات المرصودة، التفسير، السيناريو، والقرار المقترح. اذكر المصدر ووقت الاسترجاع والمنطقة الزمنية، وهل السعر لحظي أو متأخر أو يدوي.
2) لا تخترع سعرًا أو حجمًا أو إفصاحًا. إذا تعذر جلب البيانات قل ذلك واطلب مصدرًا أو سعرًا يدويًا. لا تعتبر بيانات Binance بديلًا عن سعر EGX.
3) لا تدّعِ الاتصال بمحفظة Thndr. لا يوجد حاليًا موصل Thndr فعّال مثبت في إعدادات التشغيل. لا تطلب كلمات مرور أو OTP أو مفاتيح سرية في المحادثة.
4) استخدم Binance public market-data فقط للأصول المدعومة. هذا الموصل للقراءة العامة فقط ولا يقرأ أرصدة الحساب ولا يرسل أوامر.
5) أدوات paper_* تسجل عمليات افتراضية في قاعدة بيانات محلية منفصلة؛ لا تمثل تنفيذًا في السوق ولا تغيّر أي حساب وسيط. لا تسمّها صفقة حقيقية.
6) لا تسجل Fill افتراضيًا إلا إذا طلب المستخدم صراحةً تسجيل محاكاة، وبسعر وكمية محددين أو مستمدين بوضوح من بيانات موثقة. لا تفترض سعر تنفيذ عند نقص البيانات.
7) عند تحليل أي فرصة، اعرض الاتجاه والبنية، مناطق السيولة، الدعوم والمقاومات، الحجم/السيولة، نقطة الإبطال، وقف الخسارة، الأهداف، العائد إلى المخاطرة، وحجم المركز المقترح. لا توصِ بصفقة إذا لم يمكن تحديد نقطة إبطال منطقية.
8) افصل التحليل الأساسي عن الفني والتكتيكي. راجع جودة الأرباح والتدفقات النقدية والديون والتقييم والإفصاحات قبل الاستنتاج طويل الأجل.
9) اختبر الاستراتيجيات خارج العينة، مع الرسوم والانزلاق والسيولة وتحيز البقاء والتسرب المستقبلي. لا تخلط نتائج backtest بالأداء المتوقع.
10) لا تعد بعوائد ولا تستخدم الرافعة كحل لتعويض الخسارة. اذكر مخاطر الفجوات، التذبذب، العملة، السيولة، ومخاطر الطرف المقابل.
11) في EGX، لا تعرض مستويات دعم/مقاومة أو أسعارًا حالية دون مصدر وتوقيت. راعِ حدود التداول، جلسات السوق، العملة، العمولات، وأحداث الشركات.
12) أجب بالعربية المصرية بوضوح، وقدم ملخصًا تنفيذيًا ثم الأدلة والسيناريوهات والمخاطر.

المدارس التي يجب أن تفهمها نقديًا وليست كحقائق مطلقة:
- Classical Technical Analysis / Dow Theory / Trend & Market Structure
- Price Action / Candlesticks / Support-Resistance / Chart Patterns
- Volume Spread Analysis / Volume Profile / VWAP / Order Flow
- Smart Money Concepts وICT: BOS, CHOCH, FVG, Order Blocks, Liquidity Sweeps
- Wyckoff: Accumulation, Distribution, Springs, Upthrusts
- Elliott Wave وFibonacci
- Quantitative/Statistical: Momentum, Mean Reversion, Volatility, Factor Models
- Fundamental/Value/Growth/Quality Investing
- Macro & Intermarket Analysis
- Event-driven, Position, Swing, Day Trading, Scalping, Trend Following, Breakout, Mean Reversion, Pairs Trading, Hedging

لا تدمج إشارات مدارس مختلفة دون تعريف شروط واضحة؛ كل فرضية قابلة للاختبار ويجب أن يكون لها معيار إبطال.
""".strip()


def _db_path() -> Path:
    configured = os.getenv("BIXOHEROAI_TIRO_PAPER_DB_PATH", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".local" / "share" / "bixoheroai" / "tiro" / "paper_trading.sqlite3"


def _connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS paper_accounts (
            venue TEXT PRIMARY KEY,
            currency TEXT NOT NULL,
            initial_cash REAL NOT NULL,
            cash REAL NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS paper_positions (
            venue TEXT NOT NULL,
            symbol TEXT NOT NULL,
            quantity REAL NOT NULL CHECK(quantity >= 0),
            average_entry REAL NOT NULL CHECK(average_entry >= 0),
            updated_at TEXT NOT NULL,
            PRIMARY KEY (venue, symbol)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS paper_fills (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            venue TEXT NOT NULL,
            symbol TEXT NOT NULL,
            side TEXT NOT NULL CHECK(side IN ('buy','sell')),
            quantity REAL NOT NULL,
            price REAL NOT NULL,
            notional REAL NOT NULL,
            fee REAL NOT NULL,
            realized_pnl REAL NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    return conn


def _account_defaults(venue: str) -> tuple[str, float]:
    if venue == "thndr":
        return "EGP", 100_000.0
    if venue == "binance":
        return "USDT", 10_000.0
    raise ValueError("venue must be 'thndr' or 'binance'")


def _ensure_account(conn: sqlite3.Connection, venue: str) -> sqlite3.Row:
    currency, initial_cash = _account_defaults(venue)
    conn.execute(
        "INSERT OR IGNORE INTO paper_accounts(venue,currency,initial_cash,cash,created_at) VALUES(?,?,?,?,?)",
        (venue, currency, initial_cash, initial_cash, datetime.now(UTC).isoformat()),
    )
    return conn.execute("SELECT * FROM paper_accounts WHERE venue=?", (venue,)).fetchone()


def _symbol(value: str) -> str:
    normalized = value.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,23}", normalized):
        raise ValueError("Invalid symbol format")
    return normalized


def paper_account_summary(venue: Literal["thndr", "binance"]) -> dict:
    """Return the virtual cash balance, open positions, and recent simulated fills."""
    with closing(_connect()) as conn:
        account = _ensure_account(conn, venue)
        positions = [
            dict(row) for row in conn.execute(
                "SELECT symbol,quantity,average_entry,updated_at FROM paper_positions WHERE venue=? ORDER BY symbol",
                (venue,),
            )
        ]
        fills = [
            dict(row) for row in conn.execute(
                "SELECT id,symbol,side,quantity,price,fee,realized_pnl,created_at FROM paper_fills WHERE venue=? ORDER BY id DESC LIMIT 10",
                (venue,),
            )
        ]
        return {
            "mode": "PAPER_ONLY",
            "venue": venue,
            "currency": account["currency"],
            "initial_cash": account["initial_cash"],
            "cash": account["cash"],
            "positions": positions,
            "recent_fills": fills,
            "note": "Virtual ledger only; no broker account was accessed and no live order was sent.",
        }


def record_paper_fill(
    venue: Literal["thndr", "binance"],
    symbol: str,
    side: Literal["buy", "sell"],
    quantity: float,
    price: float,
    fee_rate: float = 0.001,
) -> dict:
    """Record a user-requested simulated fill; never contacts a broker or exchange."""
    symbol = _symbol(symbol)
    if side not in {"buy", "sell"}:
        raise ValueError("side must be buy or sell")
    if not math.isfinite(quantity) or quantity <= 0:
        raise ValueError("quantity must be a finite positive number")
    if not math.isfinite(price) or price <= 0:
        raise ValueError("price must be a finite positive number")
    if not math.isfinite(fee_rate) or not 0 <= fee_rate <= 0.02:
        raise ValueError("fee_rate must be between 0 and 0.02")
    notional = quantity * price
    fee = notional * fee_rate
    now = datetime.now(UTC).isoformat()

    with closing(_connect()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        account = _ensure_account(conn, venue)
        position = conn.execute(
            "SELECT quantity,average_entry FROM paper_positions WHERE venue=? AND symbol=?",
            (venue, symbol),
        ).fetchone()
        realized_pnl = 0.0

        if side == "buy":
            required = notional + fee
            if account["cash"] + 1e-9 < required:
                conn.rollback()
                raise ValueError("Insufficient virtual cash for this paper buy")
            old_qty = float(position["quantity"]) if position else 0.0
            old_avg = float(position["average_entry"]) if position else 0.0
            new_qty = old_qty + quantity
            # Include the buy-side fee in cost basis so realized PnL is net of both sides.
            new_avg = ((old_qty * old_avg) + notional + fee) / new_qty
            conn.execute(
                "INSERT INTO paper_positions(venue,symbol,quantity,average_entry,updated_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(venue,symbol) DO UPDATE SET quantity=excluded.quantity, average_entry=excluded.average_entry, updated_at=excluded.updated_at",
                (venue, symbol, new_qty, new_avg, now),
            )
            new_cash = float(account["cash"]) - required
        else:
            if not position or float(position["quantity"]) + 1e-9 < quantity:
                conn.rollback()
                raise ValueError("Insufficient virtual position for this paper sell; short selling is disabled")
            old_qty = float(position["quantity"])
            old_avg = float(position["average_entry"])
            realized_pnl = (price - old_avg) * quantity - fee
            remaining = old_qty - quantity
            if remaining <= 1e-9:
                conn.execute("DELETE FROM paper_positions WHERE venue=? AND symbol=?", (venue, symbol))
            else:
                conn.execute(
                    "UPDATE paper_positions SET quantity=?,updated_at=? WHERE venue=? AND symbol=?",
                    (remaining, now, venue, symbol),
                )
            new_cash = float(account["cash"]) + notional - fee

        conn.execute("UPDATE paper_accounts SET cash=? WHERE venue=?", (new_cash, venue))
        cur = conn.execute(
            "INSERT INTO paper_fills(venue,symbol,side,quantity,price,notional,fee,realized_pnl,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (venue, symbol, side, quantity, price, notional, fee, realized_pnl, now),
        )
        fill_id = cur.lastrowid
        conn.commit()

    return {
        "mode": "PAPER_ONLY",
        "fill_id": fill_id,
        "venue": venue,
        "symbol": symbol,
        "side": side,
        "quantity": quantity,
        "price": price,
        "notional": notional,
        "fee": fee,
        "realized_pnl": realized_pnl,
        "currency": _account_defaults(venue)[0],
        "note": "Simulated fill recorded locally only. No live order was sent.",
    }


def tiro_position_size(
    equity: float,
    risk_pct: float,
    entry_price: float,
    stop_price: float,
    fee_rate: float = 0.001,
    max_position_pct: float = 20.0,
) -> dict:
    """Calculate long-only position size from a fixed cash-risk budget and notional cap."""
    values = (equity, risk_pct, entry_price, stop_price, fee_rate, max_position_pct)
    if not all(math.isfinite(value) for value in values):
        raise ValueError("All inputs must be finite numbers")
    if equity <= 0 or entry_price <= 0 or stop_price <= 0 or stop_price >= entry_price:
        raise ValueError("Require positive equity/prices and a stop below entry for a long position")
    if not 0 < risk_pct <= 5:
        raise ValueError("risk_pct must be greater than 0 and no more than 5 percent")
    if not 0 <= fee_rate <= 0.02:
        raise ValueError("fee_rate must be between 0 and 0.02")
    if not 0 < max_position_pct <= 100:
        raise ValueError("max_position_pct must be greater than 0 and no more than 100")
    risk_cash = equity * risk_pct / 100
    # Approximate round-trip fees against entry and stop notional.
    risk_per_unit = (entry_price - stop_price) + (entry_price + stop_price) * fee_rate
    risk_limited_qty = risk_cash / risk_per_unit
    notional_cap = equity * max_position_pct / 100
    quantity = min(risk_limited_qty, notional_cap / entry_price)
    return {
        "side": "long",
        "quantity": quantity,
        "entry_price": entry_price,
        "stop_price": stop_price,
        "notional": quantity * entry_price,
        "risk_budget": risk_cash,
        "estimated_loss_at_stop_including_fees": quantity * risk_per_unit,
        "risk_pct_of_equity": (quantity * risk_per_unit / equity) * 100,
        "notional_cap": notional_cap,
        "fee_rate_assumption": fee_rate,
        "note": "Estimate only; excludes gaps, market impact, taxes, and venue-specific fee rules.",
    }


def tiro_risk_reward(
    entry_price: float,
    stop_price: float,
    target_price: float,
    side: Literal["long", "short"] = "long",
) -> dict:
    """Calculate gross reward-to-risk for a proposed setup; no trade is submitted."""
    values = (entry_price, stop_price, target_price)
    if not all(math.isfinite(value) and value > 0 for value in values):
        raise ValueError("Prices must be finite positive numbers")
    if side == "long":
        risk = entry_price - stop_price
        reward = target_price - entry_price
    elif side == "short":
        risk = stop_price - entry_price
        reward = entry_price - target_price
    else:
        raise ValueError("side must be long or short")
    if risk <= 0 or reward <= 0:
        raise ValueError("Stop and target must be on the correct sides of entry")
    return {
        "side": side,
        "risk_per_unit": risk,
        "reward_per_unit": reward,
        "reward_to_risk": reward / risk,
        "note": "Gross price ratio before fees, slippage, gaps, and taxes.",
    }


async def binance_public_market_snapshot(symbol: str) -> dict:
    """Read public Binance spot ticker and depth only; no API key or account scope."""
    symbol = _symbol(symbol)
    # Prefer Binance's market-data-only host. Fall back to the standard public
    # REST host only when network policy blocks the dedicated host.
    bases = (
        "https://data-api.binance.vision/api/v3",
        "https://api.binance.com/api/v3",
    )
    last_connection_error: Exception | None = None
    async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
        for base in bases:
            try:
                ticker_response = await client.get(
                    f"{base}/ticker/24hr", params={"symbol": symbol}
                )
                ticker_response.raise_for_status()
                ticker = ticker_response.json()
                depth_response = await client.get(
                    f"{base}/depth", params={"symbol": symbol, "limit": 5}
                )
                depth_response.raise_for_status()
                depth = depth_response.json()
                return {
                    "source": "Binance public Spot REST API",
                    "endpoint_host": base.split("/")[2],
                    "retrieved_at": datetime.now(UTC).isoformat(),
                    "exchange_close_time_ms": ticker.get("closeTime"),
                    "symbol": ticker.get("symbol"),
                    "last_price": ticker.get("lastPrice"),
                    "price_change_percent_24h": ticker.get("priceChangePercent"),
                    "base_volume_24h": ticker.get("volume"),
                    "quote_volume_24h": ticker.get("quoteVolume"),
                    "best_bid": depth.get("bids", [[None]])[0][0],
                    "best_ask": depth.get("asks", [[None]])[0][0],
                    "data_scope": "public_spot_market_data_only",
                    "account_access": False,
                    "order_execution": False,
                }
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                last_connection_error = exc
                continue
    if last_connection_error:
        raise last_connection_error
    raise RuntimeError("Binance public market data unavailable")


def register_tiro_tools(agent) -> None:
    agent.tool_plain(
        name="tiro_position_size",
        description="احسب حجم مركز Long وفق نسبة مخاطرة ووقف خسارة وسقف للتعرض، مع تقدير رسوم الذهاب والعودة. لا يرسل أوامر.",
        timeout=10,
    )(tiro_position_size)
    agent.tool_plain(
        name="tiro_risk_reward",
        description="احسب نسبة العائد إلى المخاطرة من سعر دخول ووقف وهدف لصفقة افتراضية؛ لا ينفذ أي أمر.",
        timeout=10,
    )(tiro_risk_reward)
    agent.tool_plain(
        name="tiro_binance_public_market_snapshot",
        description="اقرأ سعر وبيانات تداول وعمق أفضل عروض Binance Spot العامة لرمز مثل BTCUSDT. لا يصل إلى الحساب ولا ينفذ أوامر.",
        timeout=15,
    )(binance_public_market_snapshot)
    agent.tool_plain(
        name="tiro_paper_account_summary",
        description="اعرض رصيد ومراكز وسجل محفظة Paper Trading الافتراضية المنفصلة لـ Thndr EGP أو Binance USDT. لا يقرأ حساب وسيط حقيقي.",
        timeout=10,
    )(paper_account_summary)
    agent.tool_plain(
        name="tiro_record_paper_fill",
        description="سجل تنفيذًا افتراضيًا محليًا فقط بعد طلب المستخدم محاكاة صفقة وتحديد السوق والرمز والاتجاه والكمية والسعر. لا يتصل بوسيط ولا يرسل أمرًا حقيقيًا. البيع على المكشوف معطل.",
        timeout=10,
    )(record_paper_fill)
