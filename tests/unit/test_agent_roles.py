"""اختبارات قبول إعادة توزيع الأدوار: لا خلط مسؤوليات ولا اعتماد ذاتي."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "core" / "agent-orchestrator") not in sys.path:
    sys.path.insert(0, str(ROOT / "core" / "agent-orchestrator"))

from app import verification_matrix as vm  # noqa: E402
from app.agent_roles import ROLES, delegable_agent_ids, domain_owner_map, validate_distribution  # noqa: E402
from app.niro_growth import GROWTH_INSTRUCTIONS  # noqa: E402


def test_engineering_and_marketing_ownership_are_disjoint():
    owners = domain_owner_map()
    vira = set(ROLES["vira"].domains)
    niro = set(ROLES["niro"].domains)
    assert {"security", "appsec", "secure_code_review", "hardening", "system_design"} <= vira
    assert {"marketing", "sales", "ecommerce", "campaign_management", "social_media_management"} <= niro
    assert not vira & {"marketing", "sales", "ecommerce", "accounting", "fino"}
    assert not niro & {"coding", "security", "appsec", "accounting", "fino"}
    bixo = set(ROLES["bixo"].domains)
    sira = set(ROLES["sira"].domains)
    assert {"automation", "workflow_engineering", "integrations", "system_integration"} <= bixo
    assert {"technical_research", "tool_research"} <= sira
    assert "automation" not in vira and "technical_research" not in vira
    assert owners["marketing"] == "niro" and owners["security"] == "vira"
    assert owners["automation"] == "bixo" and owners["technical_research"] == "sira"


def test_fino_is_a_wavica_system_not_a_delegable_agent():
    assert ROLES["fino"].system_only is True
    assert ROLES["fino"].delegable is False
    assert "fino" not in delegable_agent_ids()
    assert "fino" not in domain_owner_map().values()
    assert domain_owner_map()["accounting"] == "wavica"
    from app.basillio_runtime import AGENT_DOMAIN, DELEGABLE_AGENTS

    assert "fino" not in DELEGABLE_AGENTS and "wavica" in DELEGABLE_AGENTS
    assert "fino" not in AGENT_DOMAIN and AGENT_DOMAIN["wavica"] == "accounting"


def test_no_domain_has_two_owners():
    assert validate_distribution() == []
    owners = domain_owner_map()
    assert len(owners) == len(set(owners))
    assert len(owners) == 46


def test_vira_cannot_verify_her_own_security_review():
    assert vm.verifier_for("security", "vira") == ""
    assert vm.verifier_for("coding", "bixo") == "vira"


def test_niro_growth_instructions_exclude_code_review_authority():
    lowered = GROWTH_INSTRUCTIONS.casefold()
    assert "code review" in lowered and "vira" in lowered
    assert "never present another agent" in lowered
