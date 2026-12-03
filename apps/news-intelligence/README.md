# BIXOHEROAI News Intelligence

A lightweight RSS/weather adapter exposed to the agent through MCP.

## Tools

- `egypt_news(limit=25)`: Google News RSS search feeds in Arabic and English, grouped into Egyptian economy, Egyptian politics, and international events with plausible impact channels for Egypt (Suez/Red Sea, oil, regional macro). Returns titles, publisher, source URL, category, and publication time.
- `tanta_weather()`: current conditions plus a three-day forecast for Tanta using Open-Meteo.

## Run locally

```bash
python3 news_intelligence.py weather
python3 news_intelligence.py news --limit 20
python3 mcp_server.py
```

No API keys are required. Open-Meteo free access is for non-commercial use; attribution is required. RSS headlines are discovery signals, not proof. JARVIS must open the linked source before asserting a material claim or assigning market impact.

## Limitations

- Google News RSS is an aggregator and can contain duplicate, stale, or low-quality publishers. Deduplication is by URL only.
- The tool does not infer bullish/bearish market impact in code. The reasoning model must explain the transmission path and confidence.
- Weather values are model forecasts, not a physical station reading.
