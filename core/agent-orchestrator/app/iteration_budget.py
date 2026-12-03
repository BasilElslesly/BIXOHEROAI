"""Bound each BIXO agent run to a finite request/tool-call budget.

Adapted from Hermes' per-agent iteration budget, using Pydantic AI's native
UsageLimits instead of introducing a second runtime or custom tool dispatcher.
The limits apply independently to each provider attempt; exhaustion is terminal
for the current run and must not trigger a fresh provider attempt.
"""
from __future__ import annotations

from math import ceil

from pydantic_ai import UsageLimits

# More complex domains receive a larger, still finite budget. These multipliers
# are intentionally conservative and can be tuned via Settings without code edits.
_DOMAIN_MULTIPLIERS: dict[str, tuple[float, float]] = {
    "coding": (1.5, 1.5),
    "software_maintenance": (1.5, 1.5),
    "backend_development": (1.5, 1.5),
    "system_design": (1.5, 1.5),
    "integrations": (1.5, 1.5),
    "accounting_systems": (1.25, 1.25),
    "accounting_automation": (1.25, 1.25),
    "research": (1.25, 1.25),
    "technical_research": (1.25, 1.25),
    "niro": (1.25, 1.25),
    "sira": (1.25, 1.25),
    "security_research": (1.25, 1.25),
    "cybersecurity_research": (1.25, 1.25),
    "fact_check": (1.25, 1.25),
    "content_design": (1.25, 1.25),
    "creative_production": (1.25, 1.25),
    "trading": (1.0, 1.0),
    "market_intelligence": (1.0, 1.0),
}


def _bounded_int(value: object, default: int, maximum: int) -> int:
    try:
        parsed = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        parsed = default
    return max(1, min(parsed, maximum))


def usage_limits_for_domain(domain: str, settings: object) -> UsageLimits:
    """Return hard run limits for one domain; never returns an unbounded budget."""
    base_requests = _bounded_int(getattr(settings, "agent_request_limit", 100), 100, 500)
    base_tools = _bounded_int(getattr(settings, "agent_tool_calls_limit", 200), 200, 1000)
    request_scale, tool_scale = _DOMAIN_MULTIPLIERS.get(str(domain), (1.0, 1.0))
    request_limit = min(500, max(1, ceil(base_requests * request_scale)))
    tool_calls_limit = min(1000, max(1, ceil(base_tools * tool_scale)))
    return UsageLimits(request_limit=request_limit, tool_calls_limit=tool_calls_limit)
