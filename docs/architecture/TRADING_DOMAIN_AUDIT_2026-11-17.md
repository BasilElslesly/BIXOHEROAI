# Trading Domain Audit — 2026-11-17

## Scope and method
Read-only inspection of the current `/home/basil/BIXOHEROAI` working tree. No trading code, data, credentials, or Git history was modified. Existing uncommitted changes were preserved.

## Verified current state

### Trading application
- `apps/trading/app/main.py` is the only substantive Python application module found in the trading app. It exposes:
  - `GET /`: renders a Jinja dashboard.
  - `POST /account`: stores received JSON as account history.
- The dashboard refreshes every second and displays the stored account-history rows.
- `apps/trading/server/server.py` is a separate minimal HTTP server on 127.0.0.1:18010 that prints POST bodies; it is not a market-data or broker integration.
- 18 tracked trading source/assets are empty files, including all four agent modules, routes, config, logging, both database modules, models, MT5 bridge, service modules, dashboard module, and static app.js.
- `apps/trading/app/main.py.save` is empty.
- The SQLite database currently contains only `account_history` (2 rows) and SQLite's internal `sqlite_sequence`; no portfolio, instruments, orders, executions, candles, or risk tables were found.
- No trading-specific requirements file was found.
- Import smoke test failed because FastAPI is not installed in the repository root virtual environment. Trading app dependencies and startup procedure are not currently defined in the root project configuration.

### Existing trading intelligence
- `core/agent-orchestrator/app/agents.py` defines a risk-first trading agent and explicitly prefers the official Thndr MCP for portfolio, quotes, market watch, price history, dividends, and trading statistics.
- The same file explicitly says Thndr tool access remains disabled until owner interactive sign-in and tool selection are completed.
- `core/agent-orchestrator/app/mcp_auth.py` contains an encrypted OAuth setup for `https://mcp.thndr.app/mcp`, but this alone does not prove that OAuth is configured or that tools are available.
- The master specification explicitly excludes automatic trading execution.

### Self-development foundation
- `core/agent-orchestrator/app/self_development.py` provides a patch application tool and a predefined project-check tool.
- Its documented/implemented guardrails disallow arbitrary shell commands, deletion/moves, secrets, databases, runtime data, Git metadata, package installation, system/security changes, publishing, and financial actions.
- This is a useful controlled code-editing foundation, but the full audit → plan → implement → test → evaluate → learn → repeat loop is not yet verified as an autonomous scheduled workflow.

## Test evidence
- Architecture guardrail suite: **11 passed**.
- Trading Python compile check: passed, but this only checks syntax and does not prove runtime behavior.
- Full `tests/architecture tests/unit` collection: blocked before execution by missing dependencies/import paths:
  - `langgraph` missing for agent orchestrator tests.
  - `httpx` missing for ChatGPT import tests.
  - `app` package import path missing for several orchestrator unit tests.
- Pytest also reports unknown asyncio configuration options/markers in the root environment.

## Priority findings

### P0 — Establish a reproducible baseline
1. Preserve all existing dirty Git changes; do not clean/reset/checkout.
2. Define one documented trading-app environment and dependency manifest.
3. Make trading app import/startup deterministic from the repository root.
4. Add a minimal trading smoke-test suite before implementing new behavior.

### P1 — Make market data trustworthy
1. Complete owner-authorized Thndr OAuth and verify actual tool discovery/read-only calls.
2. Record source, exchange timestamp, retrieval timestamp, currency, and delay/real-time status for every quote.
3. Do not label delayed or cached data as live.
4. If Thndr cannot provide a field, evaluate a licensed/official alternative before building a scraper.
5. Do not reverse-engineer private broker endpoints or bypass access controls.

### P1 — Build the trading domain in test-first slices
1. Instrument/security master and EGX symbol mapping.
2. Market-data provider interface and normalized OHLCV/quote models.
3. Portfolio and position snapshots (read-only first).
4. Fundamental, technical, and tactical analysis with source lineage.
5. Risk engine: position sizing, concentration, liquidity, stop/risk scenarios.
6. Watchlists, alerts, and research journal.
7. Paper-trading simulation with fees, slippage, and realistic execution assumptions.

### P2 — Integrate self-improvement
1. Schedule read-only trading-app and data-pipeline audits.
2. Generate prioritized tasks with evidence and acceptance criteria.
3. Create isolated Git branches/worktrees for code changes.
4. Require or generate tests before each code change.
5. Run focused tests, regression tests, and quality checks.
6. Keep a verified learning record of changes, test evidence, and rollback status.
7. Promote changes only after the defined quality gates pass.

## Non-negotiable safety boundaries
- Autonomous research, code development, test creation, paper trading, and read-only portfolio analysis can be automated within available permissions.
- Real orders, withdrawals, broker account changes, and any action that moves money must remain explicitly user-approved in the broker's own authorization flow.
- Model-generated code or market data must never be treated as verified without tests or source/timestamp validation.
- Do not install tools, packages, or download executables automatically without a controlled allowlist, integrity checks, and an isolated test environment.

## Recommended immediate next task
Do not refactor the empty trading files in bulk. First establish the trading app's dependency/startup baseline and a focused test harness, then complete the read-only Thndr data connection. Once real data access is verified, implement the market-data contract and risk-first analysis path in small tested increments.
