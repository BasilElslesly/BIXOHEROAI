from app.config import Settings
from app.iteration_budget import usage_limits_for_domain


def test_general_agent_run_has_finite_default_limits():
    limits = usage_limits_for_domain("general", Settings())
    assert limits.request_limit == 100
    assert limits.tool_calls_limit == 200


def test_coding_gets_a_larger_but_still_finite_budget():
    limits = usage_limits_for_domain("coding", Settings())
    assert limits.request_limit == 150
    assert limits.tool_calls_limit == 300


def test_research_budget_is_between_general_and_coding():
    settings = Settings(agent_request_limit=20, agent_tool_calls_limit=40)
    limits = usage_limits_for_domain("research", settings)
    assert limits.request_limit == 25
    assert limits.tool_calls_limit == 50


def test_invalid_or_extreme_settings_are_clamped():
    settings = Settings(agent_request_limit=999, agent_tool_calls_limit=-5)
    limits = usage_limits_for_domain("coding", settings)
    assert limits.request_limit == 500
    assert limits.tool_calls_limit == 2


def test_unknown_domain_uses_finite_base_budget():
    limits = usage_limits_for_domain("unknown-domain", Settings())
    assert limits.request_limit is not None and limits.request_limit <= 500
    assert limits.tool_calls_limit is not None and limits.tool_calls_limit <= 1000
