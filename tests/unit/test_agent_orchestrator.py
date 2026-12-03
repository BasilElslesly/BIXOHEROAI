from app.config import Settings
from app.agents import AgentFactory, classify_domain
from app.graph import build_graph, must_require_approval
from app.model_router import build_model_candidates
from app.schemas import AgentOutput, TaskPlan
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
import pytest


class FakeFactory:
    def __init__(self) -> None:
        self.run_calls = 0
        self.run_domains = []
        self.run_assistants = []
        self.run_user_ids = []

    async def plan(self, message: str) -> TaskPlan:
        return TaskPlan(domain="general", summary=message[:50])

    async def run(
        self,
        domain: str,
        message: str,
        memory_context: str = "",
        assistant: str = "bixo",
        allow_cloud_memory: bool = False,
        user_id: str = "basil",
    ) -> AgentOutput:
        self.run_calls += 1
        self.run_domains.append(domain)
        self.run_assistants.append(assistant)
        self.run_user_ids.append(user_id)
        answer = "coding: implementation reviewed" if domain == "coding" else f"{domain}: {message}"
        return AgentOutput(answer=answer, proposed_actions=["review"])


def test_approval_gate_only_triggers_on_side_effect_language() -> None:
    assert must_require_approval("احذف الملف القديم", "general")
    assert must_require_approval("publish the campaign", "marketing")
    assert not must_require_approval("حلل سهم فوري", "trading")
    assert not must_require_approval("اشرح طريقة إرسال بريد إلكتروني", "general")
    assert must_require_approval("نفذ أمر في التيرمينال", "software_maintenance")
    assert must_require_approval("run command in terminal", "general")


def test_model_routing_keeps_local_fallbacks_available() -> None:
    settings = Settings(
        model_provider="google", cloud_model="gemini-test", cloud_api_key="test-key"
    )
    names = [name for name, _ in build_model_candidates(settings, "general")]
    assert names[0] == "gemini-test"
    # النموذج المحلي الوحيد المعتمد (قرار المالك): qwen3.5:9b
    assert "ollama:qwen3.5:9b" in names


async def test_graph_runs_with_typed_output_and_memory_fallback() -> None:
    settings = Settings()
    graph = build_graph(FakeFactory(), settings, InMemorySaver())
    result = await graph.ainvoke(
        {"message": "اكتب خطة تسويق", "user_id": "basil", "domain": "marketing"},
        config={"configurable": {"thread_id": "test-thread"}},
    )
    assert result["output"].answer == "marketing: اكتب خطة تسويق"
    assert result["plan"].domain == "marketing"


async def test_graph_routes_coding_requests_through_development_team() -> None:
    settings = Settings()
    factory = FakeFactory()
    graph = build_graph(factory, settings, InMemorySaver())
    result = await graph.ainvoke(
        {
            "message": "افحص مشروع BIXO كاختبار لفريق التطوير دون تعديل ملفات",
            "user_id": "basil",
            "domain": "coding",
        },
        config={"configurable": {"thread_id": "development-team-thread"}},
    )
    domains = factory.run_domains
    assert domains[0] == "project_management"
    assert domains[1] == "sira"
    # "افحص مشروع BIXO كاختبار" is a routine low-risk task, so the paid pre-execution
    # design gate is skipped by policy; the post-execution review still runs.
    assert "coding" in domains
    assert domains.count("niro") >= 1
    assert domains[-1] == "project_management"
    assert "coding:" in result["output"].answer
    assert "sira:" in result["output"].answer


async def test_graph_pauses_before_running_an_approval_required_task() -> None:
    settings = Settings()
    factory = FakeFactory()
    graph = build_graph(factory, settings, InMemorySaver())
    config = {"configurable": {"thread_id": "approval-thread"}}
    pending = await graph.ainvoke(
        {"message": "احذف الملفات القديمة", "user_id": "basil", "domain": "general"},
        config=config,
    )
    assert pending.get("__interrupt__")
    assert "output" not in pending
    assert factory.run_calls == 0

    approved = await graph.ainvoke(Command(resume=True), config=config)
    assert approved["output"].answer == "general: احذف الملفات القديمة"
    assert factory.run_calls == 1


async def test_graph_rejection_does_not_run_the_agent() -> None:
    settings = Settings()
    factory = FakeFactory()
    graph = build_graph(factory, settings, InMemorySaver())
    config = {"configurable": {"thread_id": "rejected-thread"}}
    await graph.ainvoke(
        {"message": "publish the campaign", "user_id": "basil", "domain": "marketing"},
        config=config,
    )
    rejected = await graph.ainvoke(Command(resume=False), config=config)
    assert rejected["approval_denied"] is True
    assert "لم يتم تشغيل الوكيل" in rejected["output"].answer
    assert factory.run_calls == 0


async def test_diva_cannot_invoke_niro_or_run_any_agent() -> None:
    settings = Settings()
    factory = FakeFactory()
    graph = build_graph(factory, settings, InMemorySaver())
    result = await graph.ainvoke(
        {
            "message": "NIRO: evaluate model selection",
            "user_id": "diva:" + "c" * 32,
            "assistant": "diva",
            "domain": "niro",
        },
        config={"configurable": {"thread_id": "diva-niro-denied"}},
    )
    assert result["approval_denied"] is True
    assert "لا تملك صلاحية استدعاء NIRO" in result["output"].answer
    assert factory.run_calls == 0


async def test_diva_risky_request_is_denied_without_owner_approval_or_agent_run() -> (
    None
):
    settings = Settings()
    factory = FakeFactory()
    graph = build_graph(factory, settings, InMemorySaver())
    result = await graph.ainvoke(
        {
            "message": "delete the old customer records",
            "user_id": "diva:" + "c" * 32,
            "assistant": "diva",
            "domain": "general",
        },
        config={"configurable": {"thread_id": "diva-readonly-thread"}},
    )
    assert not result.get("__interrupt__")
    assert result["approval_denied"] is True
    assert "صلاحياتها للقراءة" in result["output"].answer
    assert factory.run_calls == 0



def test_creative_requests_route_to_content_design_domain():
    assert classify_domain("أنشئ صورة إعلانية لمنتج جديد") == "content_design"
    assert classify_domain("Create a short vertical video") == "content_design"


def test_diva_uses_separate_content_design_provider_chain():
    factory = AgentFactory.__new__(AgentFactory)
    bixo_agent = object()
    diva_agent = object()
    factory.provider_chains = {"content_design": [("bixo-provider", bixo_agent)]}
    factory.diva_provider_chains = {"content_design": [("diva-provider", diva_agent)]}

    assert factory.provider_chain_for("content_design", "bixo") == [
        ("bixo-provider", bixo_agent)
    ]
    assert factory.provider_chain_for("content_design", "diva") == [
        ("diva-provider", diva_agent)
    ]


@pytest.mark.asyncio
async def test_diva_creative_task_receives_server_derived_user_scope():
    settings = Settings()
    factory = FakeFactory()
    graph = build_graph(factory, settings, InMemorySaver())
    user_id = "diva:" + "d" * 32

    result = await graph.ainvoke(
        {
            "message": "أنشئ صورة إبداعية",
            "user_id": user_id,
            "assistant": "diva",
            "domain": "content_design",
        },
        config={"configurable": {"thread_id": "diva-creative-media"}},
    )

    assert result["output"].answer.startswith("content_design:")
    assert factory.run_assistants == ["diva"]
    # The authenticated principal is forwarded verbatim: a signed secondary DIVA
    # tenant must never inherit the owner's media/memory scope.
    assert factory.run_user_ids == [user_id]


@pytest.mark.asyncio
async def test_owner_diva_channel_keeps_the_owner_scope():
    settings = Settings()
    factory = FakeFactory()
    graph = build_graph(factory, settings, InMemorySaver())

    result = await graph.ainvoke(
        {
            "message": "أنشئ صورة إبداعية",
            "user_id": "basil",
            "assistant": "diva",
            "domain": "content_design",
        },
        config={"configurable": {"thread_id": "diva-owner-media"}},
    )

    assert result["output"].answer.startswith("content_design:")
    assert factory.run_user_ids == ["basil"]



def test_diva_media_tools_and_owner_memory_recall_are_registered_only_on_diva():
    factory = AgentFactory(
        Settings(
            model_provider="ollama",
            ollama_model="qwen3:1.7b",
            ollama_fallback_enabled=False,
        )
    )
    diva_agent = factory.provider_chain_for("content_design", "diva")[0][1]
    bixo_agent = factory.provider_chain_for("content_design", "bixo")[0][1]

    diva_tools = set(diva_agent._function_toolset.tools)
    # DIVA keeps its media tools plus the shared-skill tools (read + learning loop).
    assert diva_tools == {
        "diva_generate_image",
        "diva_edit_image",
        "diva_generate_video",
        "diva_generate_voice",
        "diva_transcribe_audio",
        "diva_describe_image",
        "list_bixo_skills",
        "read_bixo_skill",
        "list_bixo_skill_resources",
        "read_bixo_skill_resource",
        "create_skill_lesson",
        "patch_skill_lesson",
        "list_learned_skills",
        "read_learned_skill",
        "record_skill_use",
        "get_skill_usage_report",
        "list_skill_package_files",
        "read_skill_package_file",
        "search_bixo_sessions",
        "list_owner_memory_folders",
        "search_owner_memory",
        "ask_sira_knowledge",
        "learn_sira_document",
    }
    # BIXO's content-design agent must never get DIVA's media generation tools.
    assert not {
        "diva_generate_image",
        "diva_generate_video",
        "diva_generate_voice",
    } & set(bixo_agent._function_toolset.tools)
