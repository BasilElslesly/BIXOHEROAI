---
name: egx-thndr-analysis
description: Analyze EGX shares using authorized Thndr market/account tools, news context, and risk controls.
---
# EGX + Thndr Analysis

## Data source
Use only an investment/market MCP that appears in BIXO's active core/agent-orchestrator/config/mcp_servers.json and whose tools/list handshake has been verified. The active BIXO MCP configuration currently has no Thndr or Investing server. The Thndr endpoint in older drafts is not an active connection. Never assume portfolio access or claim that a broker connection exists. If no investment MCP is available, use the connected public news and web-research sources, cite each data point, and clearly state that private portfolio data is unavailable.

## Analysis structure
1. Confirm ticker/instrument identity and market status.
2. State data source, retrieval time, and any delay. Do not call a delayed quote live.
3. Technical: trend, structure, support/resistance, volume, liquidity, volatility, and invalidation level.
4. Fundamental: latest reported results, valuation context, leverage, cash flow, dividends, and corporate actions; cite filings/news separately.
5. Tactical: scenario, entry trigger, stop/invalidation, target zones, position sizing, and risk/reward.
6. Distinguish observed data from inference and forecasts.

## Execution policy
Never place orders autonomously. Only prepare a Thndr trade proposal after the user explicitly specifies the trade and confirms the side, ticker, quantity, and price/limit. Explain estimated fees and risk first. Thndr sends the proposal to the user's phone; the owner approves or declines it in the app. Never say a trade was executed without a verified status.
