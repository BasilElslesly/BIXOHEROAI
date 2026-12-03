# BIXO Intelligence & Self-Learning Roadmap
**Date:** 2026-11-17
**Status:** Strategic execution specification — implementation not yet started

## Mission
Evolve BIXO into a domain-specialized, evidence-driven AI platform that continuously improves its capabilities in this order:
1. Egyptian Exchange (EGX) and investment research.
2. AI research, model evaluation, and tool discovery.
3. Software engineering and autonomous project maintenance.
4. Digital marketing and business intelligence.

Self-learning initially means persistent, source-attributed knowledge, retrieval, experiments, evaluations, and feedback loops. It does not mean automatic model-weight training.

## Verified baseline
- Trading app is currently a minimal dashboard/account-history receiver, not a complete trading platform.
- Trading-specific dependency/startup configuration and a reliable trading test suite are missing.
- Existing SQLite trading database contains only account_history (2 rows).
- Trading agents, risk, market-data, MT5 bridge, models, and service modules are largely empty placeholders.
- Existing EGX + Thndr skill defines a sensible analysis format and says Thndr MCP access requires owner OAuth/tool selection.
- Existing self-development tools can apply constrained patches and run predefined checks, but a complete autonomous scheduled improvement loop is not yet verified.
- The current working tree contains many pre-existing uncommitted changes. Preserve them; never reset, clean, or overwrite them.

## Target capability architecture
1. **Research & Source Registry** — approved sources, licenses/terms, provenance, update cadence, reliability, and retrieval timestamps.
2. **Domain Knowledge Engine** — structured knowledge for EGX instruments, market mechanics, accounting, financial statements, technical analysis, quantitative methods, risk, and execution.
3. **Historical Data Pipeline** — ingest authorized OHLCV, corporate actions, dividends, financials, and market calendars; normalize, validate, deduplicate, and version data.
4. **Strategy Lab** — formal strategy definitions, parameterized backtests, walk-forward/out-of-sample validation, transaction costs, slippage, liquidity constraints, and benchmark comparisons.
5. **Trading Research Agent** — fundamental, technical, quantitative, event-driven, and tactical analysis with source/time labels and uncertainty.
6. **Model & Tool Evaluator** — compare configured models and tools on a fixed BIXO task benchmark, including accuracy, groundedness, tool success, latency, cost, and failure rate.
7. **Self-Development Loop** — audit → gap detection → prioritized plan → isolated implementation → tests → evaluation → verified learning record → repeat.
8. **Human Governance** — approval for production changes, credentials, destructive actions, broker account changes, and all real-money orders.

## EGX learning curriculum
BIXO should build and test knowledge in these areas:
- EGX market structure, trading sessions, tick sizes, price limits, settlement, liquidity, fees, and corporate actions.
- Fundamental analysis: financial statements, earnings quality, cash flow, debt, margins, valuation, dividends, and sector comparisons.
- Technical analysis: trend/market structure, support/resistance, volume, volatility, momentum, price action, and invalidation.
- Quantitative/statistical methods: return distributions, volatility, correlation, drawdown, regime detection, factor testing, and overfitting controls.
- Risk and portfolio management: sizing, concentration, liquidity risk, stop logic, exposure, and scenario analysis.
- Strategy families: trend following, mean reversion, momentum, breakout, value, quality, dividend, event-driven, and hybrid systems.
For every strategy, record its hypothesis, rules, instruments/timeframe, required data, costs, risks, market regimes, test period, out-of-sample result, and known failure modes. Never present a strategy as profitable based only on an in-sample backtest.

## Historical market data requirements
- Start with official/authorized Thndr read-only data after owner OAuth and tool selection.
- Evaluate EGX/exchange disclosures and licensed data providers for missing history or fundamentals.
- Respect provider terms, rate limits, and redistribution restrictions. Do not scrape private endpoints or bypass access controls.
- Every record must preserve instrument identifier, source, exchange timestamp, retrieval timestamp, timezone, currency, adjustment status, and real-time/delayed status.
- Validate missing sessions, duplicates, split/dividend adjustments, outliers, symbol changes, and survivorship bias.
- Never call delayed, cached, or stale information live.

## Strategy validation standard
- Write tests for data normalization before strategy code.
- Use chronological train/validation/test splits and walk-forward evaluation.
- Include fees, taxes where applicable, spread, slippage, liquidity/market-impact assumptions, and realistic execution timing.
- Report CAGR/total return, volatility, Sharpe/Sortino where appropriate, max drawdown, turnover, win/loss profile, exposure, and benchmark-relative results.
- Compare against simple baselines (buy-and-hold and relevant index/sector benchmark).
- Reject strategies that fail out-of-sample, are too sensitive to parameters, or rely on unavailable data.
- Begin with paper trading; no autonomous real-money orders.

## Model and tool benchmarking
BIXO may study public documentation and observable outputs of ChatGPT, Gemini, Claude, Grok, and other systems. It must not assume access to their private internals or attempt to reproduce hidden chain-of-thought.
Build a repeatable benchmark from representative BIXO tasks:
- EGX quote/source verification and timestamp handling.
- Fundamental analysis with cited filings.
- Technical and tactical scenario analysis.
- Historical data cleaning and strategy backtesting.
- Python debugging, code changes, and test writing.
- Web research and source synthesis.
- Tool selection, multi-step task completion, and safe refusal/escalation.
Score correctness, evidence quality, completeness, calibration, tool-call success, latency, and cost. Keep a versioned benchmark dataset and compare model versions before changing routing defaults. Route by measured task performance, capability, availability, and budget—not brand reputation.

## Safe tool discovery
- Search and evaluate tools automatically; install only from trusted official registries or repositories after license, provenance, security, dependency, and sandbox review.
- Prefer isolated containers/virtual environments and pinned versions with hashes where feasible.
- If install permissions are unavailable, produce a reproducible install proposal and continue with independent tasks.
- Never automatically grant new system privileges, expose secrets, or run untrusted downloaded code on the host.

## Execution order
### P0 — Establish a trustworthy trading foundation
1. Preserve the current Git working tree.
2. Define the trading app's reproducible dependency manifest and startup command.
3. Add smoke tests and data-contract tests before implementing features.
4. Complete authorized, read-only Thndr connection and verify actual available tools.
5. Build a source/timestamp-aware market-data contract.

### P1 — Build EGX knowledge and data
1. Create the instrument/security master and symbol mapping.
2. Build historical data ingestion and quality checks using authorized sources.
3. Store fundamentals, corporate actions, and market calendar data with provenance.
4. Create the structured EGX knowledge curriculum and retrieval tests.

### P2 — Build research and strategy evaluation
1. Implement fundamental, technical, and tactical analysis modules.
2. Implement portfolio/risk calculations.
3. Build a reproducible backtesting and walk-forward evaluation harness.
4. Compare strategies against baselines and paper-trade only after tests pass.

### P3 — Make BIXO measurably smarter
1. Create a versioned BIXO model/tool benchmark.
2. Evaluate configured providers on identical tasks.
3. Add task-based routing and cost/latency controls using benchmark results.
4. Store verified solutions, failures, and human corrections with provenance.

### P4 — Autonomous engineering and expansion
1. Make repository audits repeatable.
2. Generate prioritized backlog items with evidence and acceptance criteria.
3. Implement one isolated, test-first change at a time.
4. Run focused and regression tests; rollback failed changes.
5. Extend the same research/evaluation cycle to programming and marketing.

## Acceptance gates
A capability is not complete because files or classes exist. It must have:
- Defined behavior and acceptance criteria.
- Tests that fail before the implementation and pass after it, where applicable.
- Source provenance and timestamps for external data.
- Reproducible execution instructions.
- Error handling and rollback strategy.
- Recorded evaluation results and known limitations.

## Immediate next task
Do not create the entire architecture in one pass. Start with P0. First produce a reproducible trading-app baseline and smoke tests; then verify read-only Thndr access. Do not bulk-refactor empty files or build speculative provider skeletons. The existing uncommitted changes must remain untouched.

## Non-negotiable boundaries
Research, read-only market analysis, data validation, backtesting, paper trading, coding in isolated branches, and test creation can be automated within available permissions. Real orders, withdrawals, broker-account changes, production deployment, destructive database operations, secrets, and host-level security changes require explicit authorization.
