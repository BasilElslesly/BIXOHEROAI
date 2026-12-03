# TIRO Connector Readiness

## Binance
- Implemented in `app/tiro.py` using Binance's public Spot REST market-data host: `https://data-api.binance.vision/api/v3`.
- Reads 24-hour ticker and top-five depth.
- No API key, account endpoint, user-data endpoint, trade permission, or withdrawal permission.
- This is public market data, not a broker connection. The integration smoke test only confirms retrieval of public ticker/depth.

Official reference: https://developers.binance.com/en/docs/products/spot/rest-api

## Thndr / EGX
- The current orchestrator MCP configuration does not contain a Thndr server.
- The old local OAuth adapter is absent from the active source tree; do not assume an earlier ChatGPT/Thndr connection is available to BIXO.
- Official Thndr MCP endpoint: https://mcp.thndr.app/mcp
- Official setup: https://docs.thndr.app/ and https://docs.thndr.app/how-it-works
- Thndr documents account/portfolio/market read tools and separate change/proposal tools. Tool access is selected during OAuth onboarding. Prices may be delayed. Trade proposals require user approval in the Thndr app; the MCP cannot independently place orders or move funds.
- For the current Paper Trading phase, do not start OAuth and do not grant change/proposal tools. A future read-only integration should allow only account/positions/history/market-data read tools after the owner completes the official browser sign-in and in-app approval.
- Never ask the owner to paste a password, OTP, access token, or session cookie into chat.

## Paper ledgers
- Thndr virtual ledger: EGP 100,000 starting cash.
- Binance virtual ledger: USDT 10,000 starting cash.
- Separate SQLite ledgers; no broker balance is read or modified.
- Default simulated fee: 0.10% per fill. It is a placeholder, not the broker's official fee schedule.
- Long-only: no short selling, leverage, margin, futures, options, transfers, withdrawals, or live orders.
- Simulated fills require an explicit symbol, side, quantity, and price. Binance public ticker may inform a suggested reference price; it does not guarantee a fill.
