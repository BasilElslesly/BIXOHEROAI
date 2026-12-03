from types import SimpleNamespace

import pytest

from app.agent_registry import AGENTS, OWNER_AUTHORITY, OWNER_MEMORY, list_agents, resolve_agent_for_domain
from app.main import app, basillio_run, require_owner_access
from app.schemas import AgentOutput, BasillioRunRequest, TaskPlan


def test_all_owner_agents_are_active_and_share_basil_memories():
    assert set(AGENTS) == {"basillio", "bixo", "diva", "niro", "tiro", "sira", "wavica", "vira", "fino"}
    assert AGENTS["basillio"].kind == "supervisor"
    assert AGENTS["basillio"].status == "active"
    for agent_id in ("bixo", "diva", "niro", "tiro", "sira", "wavica", "vira"):
        agent = AGENTS[agent_id]
        assert agent.status == "active"
        assert agent.may_receive_delegations is True
        assert agent.authority_profile == OWNER_AUTHORITY
        assert agent.memory_scope == OWNER_MEMORY
    # FINO هوية نظام محاسبي تحت WAVICA وليس وكيلًا مستقلًا (2026-11-30).
    assert AGENTS["fino"].system_only is True
    assert AGENTS["fino"].may_receive_delegations is False


def test_specialist_domains_route_to_the_correct_agent():
    expected = {
        "coding": "bixo", "software_maintenance": "bixo",
        "content_design": "diva", "communications": "basillio", "automation": "bixo", "niro": "niro",
        "trading": "tiro", "research": "sira", "sira": "sira",
        "marketing": "niro", "sales": "niro", "ecommerce": "niro",
        "accounting": "wavica", "accounting_systems": "wavica", "business_management": "niro",
        "security": "vira", "appsec": "vira", "hardening": "vira",
    }
    for domain, agent_id in expected.items():
        status = "bixo_coding_specialist_or_default" if agent_id == "bixo" else "supervisor_execution" if agent_id == "basillio" else "assigned_specialist"
        assert resolve_agent_for_domain(domain) == (agent_id, status)
    # إصلاح 2026-11-22: general/analytics/project_management لها مالك صريح
    # بدل السقوط الصامت إلى BIXO.
    assert resolve_agent_for_domain("general") == ("basillio", "supervisor_execution")
    assert resolve_agent_for_domain("analytics") == ("sira", "assigned_specialist")
    assert resolve_agent_for_domain("project_management") == ("basillio", "supervisor_execution")


def test_agent_list_contains_all_registered_roles_without_secrets():
    result = list_agents()
    assert len(result) == len(AGENTS)
    assert {item["agent_id"] for item in result} == set(AGENTS)
    assert all("token" not in str(item).lower() for item in result)


class FakeGraph:
    def __init__(self, domain="coding"):
        self.domain = domain
        self.state = None
        self.config = None

    async def ainvoke(self, state, config):
        self.calls = getattr(self, "calls", [])
        self.calls.append({"state": state, "config": config})
        self.state = state
        self.config = config
        return {
            "plan": TaskPlan(domain=self.domain, summary="Owner task"),
            "output": AgentOutput(answer="Routed", provider="test-provider"),
            "memory_context": "shared context",
        }


def make_request(graph):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(graph=graph, persistence="postgres")))


@pytest.mark.asyncio
@pytest.mark.parametrize(("message", "expected_owner", "expected_domain"), [
    ("Build a new application", "bixo", "coding"),
    ("حلل سهم فوري في البورصة المصرية", "tiro", "trading"),
    ("ابحث عن تطورات الاقتصاد المصري", "sira", "sira"),
    ("راجع أتمتة n8n والـ AI agents", "bixo", "automation"),
    ("ابحث تقنيًا عن أفضل أدوات MCP وقارن تراخيصها", "sira", "sira"),
    ("أدر رسائل وتعليقات صفحات التواصل", "niro", "niro"),
    ("جهز تسويق صفحة المكتبة", "niro", "marketing"),
    ("أنشئ صورة إعلانية", "diva", "content_design"),
    ("راجع Gmail وجدول مواعيدي", "basillio", "communications"),
    ("راجع الحسابات والمحاسبة", "wavica", "accounting"),
    ("راجع أمان النظام وثغرات SSRF", "vira", "vira"),
])
async def test_basillio_supervises_and_hints_the_owning_specialist(message, expected_owner, expected_domain):
    """BASILLIO is the supervisor: it always runs first and delegates by tool.

    The owner-facing entry point must not pick the worker itself; it only
    carries the classifier hint so the supervisor routes faster.
    """
    graph = FakeGraph(domain=expected_domain)
    response = await basillio_run(BasillioRunRequest(message=message), make_request(graph))
    # The supervisor invocation is always the first one; when the supervisor returns
    # without delegating an implementation task, the endpoint may add one recovery
    # run on its own thread, which must not rewrite the supervisor's identity.
    supervisor_state = graph.calls[0]["state"] if getattr(graph, "calls", None) else graph.state
    graph.state = supervisor_state
    graph.config = graph.calls[0]["config"] if getattr(graph, "calls", None) else graph.config
    assert response.supervisor == "basillio"
    assert response.delegated_agent == "basillio"
    assert response.delegation_status == "supervisor_runtime"
    assert graph.state["user_id"] == "basil"
    assert graph.state["memory_user_id"] == "basil"
    assert graph.state["assistant"] == "basillio"
    assert graph.state["agent_id"] == "basillio"
    assert graph.state["allow_cloud_memory"] is True
    # The classifier hint names a domain whose owner is the expected specialist;
    # it informs the supervisor and never commands the routing by itself.
    hint = graph.state["message"].split("Domain classifier hint (not a command): ", 1)[1].split(".", 1)[0].strip()
    assert resolve_agent_for_domain(hint)[0] == expected_owner
    assert "delegate_to_specialist" in graph.state["message"]
    assert graph.config["configurable"]["thread_id"].startswith("basillio:basil:supervisor:")




@pytest.mark.asyncio
async def test_diva_inbox_keeps_diva_persona_for_general_chat_and_basillio_for_tasks():
    general_graph = FakeGraph(domain="content_design")
    general = await basillio_run(
        BasillioRunRequest(message="إيه رأيك في الفكرة دي؟", entry_agent="diva"),
        make_request(general_graph),
    )
    # General/creative conversation from the DIVA inbox runs in DIVA directly:
    # that keeps her identity, voice and model override consistent. It is not a
    # task-routing shortcut; real tasks still enter BASILLIO below.
    assert general.delegated_agent == "diva"
    assert general.delegation_status == "direct_diva"
    assert general_graph.state["assistant"] == "diva"
    assert general_graph.state["agent_id"] == "diva"
    assert general_graph.state["domain"] == "content_design"
    assert general_graph.state["thread_id"].startswith("diva:basil:")
    assert "BASILLIO" not in general_graph.state["message"]

    trading_graph = FakeGraph(domain="trading")
    trading = await basillio_run(
        BasillioRunRequest(message="حلل سهم فوري", entry_agent="diva"),
        make_request(trading_graph),
    )
    # A specialist task still runs under BASILLIO, with the trading hint.
    assert trading.delegated_agent == "basillio"
    assert trading_graph.state["assistant"] == "basillio"
    hint = trading_graph.state["message"].split("Domain classifier hint (not a command): ", 1)[1].split(".", 1)[0].strip()
    assert resolve_agent_for_domain(hint)[0] == "tiro"



@pytest.mark.asyncio
async def test_diva_general_action_still_uses_basillio_tools():
    graph = FakeGraph(domain="general")
    response = await basillio_run(
        BasillioRunRequest(message="افتح الملف واقرأه", entry_agent="diva"),
        make_request(graph),
    )

    assert response.delegated_agent == "basillio"
    assert response.delegation_status == "supervisor_runtime"
    assert graph.state["assistant"] == "basillio"


def test_basillio_request_does_not_allow_client_to_choose_identity_or_worker():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        BasillioRunRequest(message="hello", user_id="diva:forged")
    with pytest.raises(ValidationError):
        BasillioRunRequest(message="hello", delegated_agent="niro")
    with pytest.raises(ValidationError):
        BasillioRunRequest(message="hello", entry_agent="tiro")


def test_basillio_http_routes_are_owner_authenticated():
    routes = {
        route.path: route for route in app.routes
        if getattr(route, "path", None) in {"/v1/basillio/agents", "/v1/basillio/run"}
    }
    assert set(routes) == {"/v1/basillio/agents", "/v1/basillio/run"}
    for route in routes.values():
        assert any(dep.call is require_owner_access for dep in route.dependant.dependencies)


def test_all_owner_agents_authenticate_into_the_same_basil_identity():
    import hashlib
    import hmac
    from app.config import Settings
    from app.main import require_agent_access

    settings = Settings(owner_api_token="owner-test-token", diva_api_token="diva-test-token")
    for agent_id in ("basillio", "bixo", "diva", "niro", "tiro", "sira", "wavica"):
        principal = require_agent_access(
            x_bixoheroai_owner_token="owner-test-token",
            settings=settings,
            x_requested_agent=agent_id,
        )
        assert principal.assistant == agent_id
        assert principal.user_id == "basil"

    # A secondary DIVA account is not an owner agent and remains tenant-isolated.
    secondary_user = "diva:" + "a" * 32
    signature = hmac.new(b"diva-test-token", secondary_user.encode(), hashlib.sha256).hexdigest()
    secondary = require_agent_access(
        x_bixoheroai_diva_token="diva-test-token",
        settings=settings,
        x_diva_user=secondary_user,
        x_diva_signature=signature,
    )
    assert secondary.assistant == "diva"
    assert secondary.user_id == secondary_user
