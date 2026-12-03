import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "core" / "agent-orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from app.agent_registry import AGENTS, list_agents, resolve_agent_for_domain


def test_registry_contains_nine_owner_identities_and_fino_is_system_only():
    rows = list_agents()
    assert len(rows) == 9
    assert set(AGENTS) == {"basillio", "bixo", "diva", "niro", "tiro", "sira", "wavica", "vira", "fino"}
    # FINO هوية نظام محاسبي تحت WAVICA، وليس وكيلًا مستقلًا (قرار المالك 2026-11-30).
    assert AGENTS["fino"].status == "system"
    assert AGENTS["fino"].may_receive_delegations is False
    assert AGENTS["fino"].system_only is True
    for agent_id, agent in AGENTS.items():
        if agent_id != "fino":
            assert agent.status == "active"
            assert agent.may_receive_delegations is True
    # انحدار: وكيل XIRA أُلغي بقرار المالك 2026-11-22 ولا يعود بأي اسم مستعار.
    assert not any("xira" in agent_id for agent_id in AGENTS)


def test_accounting_domains_are_owned_by_wavica_not_fino():
    assert resolve_agent_for_domain("accounting")[0] == "wavica"
    assert resolve_agent_for_domain("accounting_systems")[0] == "wavica"
    assert resolve_agent_for_domain("accounting_automation")[0] == "wavica"
    assert resolve_agent_for_domain("fino")[0] == "wavica"
    assert "accounting" in AGENTS["wavica"].assigned_domains
    # لا مجال واحد يُوجَّه إلى FINO ككيان مستقل.
    assert all(agent_id != "fino" for agent_id in __import__("app.agent_registry", fromlist=["DOMAIN_AGENT"]).DOMAIN_AGENT.values())


def test_owner_mandate_role_distribution_is_enforced():
    """منع خلط الأدوار: VIRA هندسة/أمن، NIRO نمو/تسويق، FINO ليس وكيلًا مستقلًا."""
    assert resolve_agent_for_domain("security")[0] == "vira"
    assert resolve_agent_for_domain("appsec")[0] == "vira"
    assert resolve_agent_for_domain("system_design")[0] == "vira"
    assert resolve_agent_for_domain("automation")[0] == "bixo"
    assert resolve_agent_for_domain("technical_research")[0] == "sira"
    assert resolve_agent_for_domain("marketing")[0] == "niro"
    assert resolve_agent_for_domain("sales")[0] == "niro"
    assert resolve_agent_for_domain("ecommerce")[0] == "niro"
    assert resolve_agent_for_domain("business_management")[0] == "niro"
    assert "security" in AGENTS["vira"].assigned_domains
    assert "marketing" in AGENTS["niro"].assigned_domains
    assert "security" not in AGENTS["niro"].assigned_domains
    assert "marketing" not in AGENTS["vira"].assigned_domains


def test_sira_owns_cybersecurity_research_not_security_execution():
    assert resolve_agent_for_domain("security_research")[0] == "sira"
    assert resolve_agent_for_domain("security")[0] == "vira"
    assert "security_research" in AGENTS["sira"].assigned_domains
    assert "appsec" in AGENTS["vira"].assigned_domains


def test_every_schema_domain_has_an_explicit_owner():
    """لا مجال في AgentDomain بلا مالك مكتوب (منع السقوط الصامت إلى BIXO)."""
    import typing

    from app.agent_registry import DOMAIN_AGENT
    from app.schemas import AgentDomain

    domains = set(typing.get_args(AgentDomain))
    assert domains, "AgentDomain is empty"
    missing = sorted(domains - set(DOMAIN_AGENT))
    assert not missing, f"unmapped domains: {missing}"
    assert set(DOMAIN_AGENT) == domains


def test_unknown_domain_is_rejected_not_defaulted_to_bixo():
    import pytest

    with pytest.raises(ValueError, match="unrouted_domain"):
        resolve_agent_for_domain("not_a_real_domain")
    with pytest.raises(ValueError, match="unrouted_domain"):
        resolve_agent_for_domain("")


def test_agent_for_domain_rejects_unknown_domains():
    import pytest

    from app.agents import agent_for_domain

    for domain, expected in (
        ("general", "basillio"),
        ("analytics", "sira"),
        ("project_management", "basillio"),
        ("coding", "bixo"),
        ("accounting", "wavica"),
        ("marketing", "niro"),
    ):
        assert agent_for_domain(domain) == expected
    with pytest.raises(ValueError, match="unrouted_domain"):
        agent_for_domain("does_not_exist")
