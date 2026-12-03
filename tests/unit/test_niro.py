from app.agent_registry import AGENTS, resolve_agent_for_domain
from app.agents import classify_domain, toolsets_for_domain
from app.config import Settings
from app.graph import load_memory
from app.niro import NIRO_INSTRUCTIONS


def test_niro_is_active_growth_director_without_engineering_domains():
    niro = AGENTS["niro"]
    assert niro.status == "active"
    assert niro.may_receive_delegations is True
    assert set(niro.assigned_domains) == {
        "niro", "marketing", "sales", "ecommerce", "business_management",
        "social_media_management", "campaign_management", "marketing_project_management",
    }
    assert "automation" not in niro.assigned_domains
    assert "marketing" in niro.assigned_domains
    assert "social_media_management" in niro.assigned_domains
    assert niro.memory_scope == "basil_memories_shared_owner"
    # الأتمتة التقنية لـBIXO، والتسويق لـNIRO.
    assert resolve_agent_for_domain("automation")[0] == "bixo"
    assert resolve_agent_for_domain("marketing") == ("niro", "assigned_specialist")
    assert resolve_agent_for_domain("niro") == ("niro", "assigned_specialist")
    assert resolve_agent_for_domain("coding")[0] == "bixo"


def test_niro_can_be_selected_explicitly_by_name():
    assert classify_domain("NIRO: evaluate the model registry") == "niro"
    assert classify_domain("نايرو راجع جودة الذاكرة") == "niro"
    assert classify_domain("NIRO: حلل سهم فوري") == "trading"
    assert classify_domain("TIRO: اكتب سكريبت Python") == "coding"
    assert classify_domain("DIVA: ابحث عن أحدث أبحاث الذكاء الاصطناعي") == "research"
    assert classify_domain("BIXO: صمم صورة إعلانية") == "content_design"


def test_niro_instructions_are_growth_only_and_defer_engineering_to_vira():
    assert "Growth & Marketing" in NIRO_INSTRUCTIONS
    assert "System engineering" in NIRO_INSTRUCTIONS and "VIRA" in NIRO_INSTRUCTIONS
    assert "You do not write application code" in NIRO_INSTRUCTIONS
    assert "Security approval" in NIRO_INSTRUCTIONS


def test_niro_receives_only_research_and_read_only_project_toolsets():
    tools = {
        "web_research": object(),
        "host_projects": object(),
        "pos": object(),
        "thndr": object(),
        "news": object(),
    }
    assert toolsets_for_domain("niro", tools) == [
        tools["web_research"],
        tools["host_projects"],
        tools["news"],
    ]


async def test_niro_memory_is_limited_to_project_and_shared_knowledge(monkeypatch):
    import app.graph as graph_module

    captured = {}

    async def fake_search(settings, user_id, query, limit=8, memory_types=None):
        captured.update(user_id=user_id, limit=limit, memory_types=memory_types)
        return []

    monkeypatch.setattr(graph_module, "search_memories", fake_search)
    await load_memory(Settings(), "basil", "evaluate retrieval quality", domain="niro")

    assert captured["user_id"] == "basil"
    assert captured["limit"] == 8
    assert "conversation" in captured["memory_types"]
    assert "learning" in captured["memory_types"]
    assert "personal_data" in captured["memory_types"]
