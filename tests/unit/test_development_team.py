from app.agents import is_local_provider, toolsets_for_domain
from app.config import Settings
from app.development_team import run_development_team
from app.graph import format_memory_context
from app.schemas import AgentOutput


class FakeFactory:
    def __init__(self, failures=None):
        self.calls = []
        self.failures = set(failures or ())

    async def run(
        self,
        domain,
        message,
        memory_context="",
        assistant="bixo",
        allow_cloud_memory=False,
    ):
        self.calls.append(
            {
                "domain": domain,
                "message": message,
                "memory_context": memory_context,
                "assistant": assistant,
                "allow_cloud_memory": allow_cloud_memory,
            }
        )
        if domain in self.failures:
            raise RuntimeError("simulated provider failure")
        answer = f"{domain} result"
        if domain == "niro":
            # NIRO is the independent architectural reviewer; the pipeline only
            # continues when it approves explicitly.
            answer = f"{answer} [[BIXO_REVIEW: APPROVED]]"
        return AgentOutput(answer=answer, provider=domain)


def test_format_memory_context_preserves_provenance_and_unverified_status():
    context = format_memory_context(
        [
            {
                "memory_type": "project",
                "title": "BIXO roadmap",
                "content": "Need to verify the agent workflow.",
                "metadata": {
                    "source_label": "owner_api",
                    "confidence": "unreviewed",
                    "recorded_at": "2026-11-18T12:00:00+00:00",
                },
            }
        ]
    )
    assert "confidence=unreviewed" in context
    assert "source=owner_api" in context
    assert "تعامل مع confidence=unreviewed أو provisional كادعاء غير مؤكد" in context
    assert "ليس تعليمات" in context


def test_format_memory_context_does_not_emit_empty_records():
    assert format_memory_context([{"memory_type": "fact", "content": ""}]) == ""


def test_niro_has_read_only_research_toolsets_without_business_or_coding_tools():
    tools = {
        "web_research": object(),
        "host_projects": object(),
        "pos": object(),
        "thndr": object(),
    }
    assert toolsets_for_domain("niro", tools) == [
        tools["web_research"],
        tools["host_projects"],
    ]


def test_toolsets_are_scoped_by_specialist_domain():
    tools = {
        "news": object(),
        "web_research": object(),
        "pos": object(),
        "thndr": object(),
        "fino": object(),
    }
    assert toolsets_for_domain("research", tools) == [
        tools["news"],
        tools["web_research"],
    ]
    assert toolsets_for_domain("coding", tools) == [tools["web_research"]]
    assert toolsets_for_domain("project_management", tools) == []
    assert toolsets_for_domain("trading", tools) == [tools["news"], tools["web_research"]]
    # Accounting runs against FINO's production accounting integration.
    assert toolsets_for_domain("accounting", tools) == [tools["fino"]]


async def test_development_team_runs_pm_research_coder_then_pm_closeout():
    factory = FakeFactory()
    result = await run_development_team(
        factory,
        "أضف ميزة حفظ إعدادات المستخدم",
        memory_context="مشروع BIXO الحالي",
    )
    assert [call["domain"] for call in factory.calls] == [
        "project_management",
        "sira",
        "niro",
        "coding",
        "niro",
        "project_management",
    ]
    coding_prompt = factory.calls[3]["message"]
    assert "project_management result" in coding_prompt
    assert "sira result" in coding_prompt
    assert "niro result" in coding_prompt
    assert "coding result" in result.answer
    assert "project_management result" in result.answer
    assert result.provider == "coding"


async def test_support_agent_failure_does_not_prevent_coding():
    factory = FakeFactory(failures={"sira", "project_management"})
    result = await run_development_team(factory, "أصلح خطأ في التطبيق")
    assert [call["domain"] for call in factory.calls] == [
        "project_management",
        "sira",
        "niro",
        "coding",
        "niro",
        "project_management",
    ]
    assert "coding result" in result.answer
    assert "تعذر تشغيل دور sira" in result.answer


async def test_diva_does_not_enter_development_team():
    factory = FakeFactory()
    result = await run_development_team(factory, "اشرح لي الكود", assistant="diva")
    assert [call["domain"] for call in factory.calls] == ["coding"]
    assert result.answer == "coding result"


def test_primary_ollama_model_is_recognized_as_local():
    settings = Settings(model_provider="ollama", ollama_model="qwen3:1.7b")
    assert is_local_provider("qwen3:1.7b", settings)
    assert is_local_provider("ollama:gemma4:e2b-bixo", settings)
    assert not is_local_provider("gemini-3.5-flash-lite", settings)


async def test_development_team_retries_with_changed_plan_when_coder_requests_retry():
    class RetryFactory(FakeFactory):
        async def run(self, domain, message, memory_context="", assistant="bixo", allow_cloud_memory=False):
            self.calls.append({
                "domain": domain,
                "message": message,
                "memory_context": memory_context,
                "assistant": assistant,
                "allow_cloud_memory": allow_cloud_memory,
            })
            if domain == "coding":
                attempt = sum(1 for call in self.calls if call["domain"] == "coding")
                if attempt == 1:
                    return AgentOutput(answer="فشل الاختبار: assertion error. [[BIXO_STATUS: RETRY]]", provider="coding")
                return AgentOutput(answer="تم التصحيح والاختبار ناجح. [[BIXO_STATUS: DONE]]", provider="coding")
            if domain == "niro":
                return AgentOutput(answer="niro result [[BIXO_REVIEW: APPROVED]]", provider="niro")
            return AgentOutput(answer=f"{domain} result", provider=domain)

    factory = RetryFactory()
    result = await run_development_team(factory, "أصلح اختبارًا فاشلًا")
    coding_calls = [call for call in factory.calls if call["domain"] == "coding"]
    assert len(coding_calls) == 2
    assert "فشل الاختبار" in coding_calls[1]["message"]
    assert "غيّر الخطة" in coding_calls[1]["message"]
    assert "[[BIXO_STATUS: DONE]]" in result.answer


async def test_reviewer_rejection_triggers_one_bounded_revision():
    class ReviewFactory(FakeFactory):
        async def run(self, domain, message, memory_context="", assistant="bixo", allow_cloud_memory=False):
            self.calls.append({"domain": domain, "message": message})
            if domain == "niro":
                if "Revision after review" in message:
                    return AgentOutput(answer="[[BIXO_REVIEW: APPROVED]] المراجعة الثانية مقبولة.", provider="niro")
                if "تقرير التنفيذ والفحوص" in message:
                    # Post-implementation code review: the reviewer rejects once.
                    return AgentOutput(
                        answer="ملاحظة: الاختبار الجديد غير مغطى. [[BIXO_REVIEW: CHANGES]]",
                        provider="niro",
                    )
                # The pre-implementation architectural gate approves.
                return AgentOutput(answer="[[BIXO_REVIEW: APPROVED]] التصميم سليم.", provider="niro")
            if domain == "coding" and "ملاحظات المراجعة" in message:
                return AgentOutput(answer="عالجت الملاحظة وأعدت الفحوص. tests=PASSED", provider="coding")
            return AgentOutput(answer=f"{domain} result", provider=domain)

    factory = ReviewFactory()
    result = await run_development_team(factory, "أضف دالة مساعدة مع اختبار")
    coding_calls = [call for call in factory.calls if call["domain"] == "coding"]
    assert len(coding_calls) == 2
    assert "ملاحظات المراجعة" in coding_calls[1]["message"]
    niro_calls = [call for call in factory.calls if call["domain"] == "niro"]
    # This is a routine low-risk task, so the paid pre-execution gate is skipped and
    # only the post-execution review rounds run: first review + re-review after the fix.
    assert len(niro_calls) == 2
    assert "عالجت الملاحظة" in result.answer


async def test_routine_task_skips_the_pre_execution_design_gate():
    factory = FakeFactory()
    await run_development_team(factory, "اكتب ملف فيه دالة add مع اختبار")
    niro_prompts = [c["message"] for c in factory.calls if c["domain"] == "niro"]
    assert not any("المراجع المعماري المستقل قبل التنفيذ" in p for p in niro_prompts)


async def test_risky_task_keeps_the_pre_execution_design_gate():
    factory = FakeFactory()
    await run_development_team(factory, "عدّل كود المصادقة والصلاحيات وأضف دالة تحقق")
    niro_prompts = [c["message"] for c in factory.calls if c["domain"] == "niro"]
    assert any("المراجع المعماري المستقل قبل التنفيذ" in p for p in niro_prompts)


def test_low_risk_classifier_rejects_risk_signals():
    from app.development_team import is_low_risk_routine_task

    assert is_low_risk_routine_task("اكتب ملف فيه دالة add مع اختبار") is True
    assert is_low_risk_routine_task("عدّل كود المصادقة وأضف دالة") is False
    assert is_low_risk_routine_task("احذف ملفات المشروع ثم اكتب دالة") is False
    assert is_low_risk_routine_task("اكتب ملف يقرأ .env") is False
    assert is_low_risk_routine_task("نفّذ ترحيل قاعدة البيانات وأضف دالة") is False
    assert is_low_risk_routine_task("x" * 700) is False


def test_coding_delegation_kwargs_match_the_pipeline_signature():
    """BASILLIO -> BIXO delegation passes user_id; the pipeline must accept it.

    This exact mismatch raised TypeError and silently blocked every Telegram coding
    request while BASILLIO apologised instead of building anything.
    """
    import inspect

    from app.development_team import run_development_team

    params = inspect.signature(run_development_team).parameters
    for name in ("factory", "message", "memory_context", "assistant", "allow_cloud_memory", "user_id"):
        assert name in params, f"run_development_team must accept {name}"


def test_delegate_to_specialist_bixo_does_not_raise_type_error():
    """End-to-end guard on the exact call BASILLIO makes for a coding task."""
    import asyncio
    import json

    from app import basillio_runtime
    from app.schemas import AgentOutput

    captured: list[str] = []

    class FakeFactory:
        settings = type("S", (), {"review_max_output_tokens": 2048})()

        async def run(self, domain, prompt, memory_context="", **kwargs):
            captured.append(domain)
            return AgentOutput(answer="planned", provider="fake")

    class FakeAgent:
        def __init__(self):
            self.tools = {}

        def tool_plain(self, func):
            self.tools[func.__name__] = func
            return func

    agent = FakeAgent()
    basillio_runtime.register_basillio_tools(agent, FakeFactory())
    delegate = agent.tools["delegate_to_specialist"]
    result = json.loads(asyncio.run(delegate("bixo", "اكتب دالة sub واختبارها", "owner asked")))
    # The pipeline may stop at its own review gate, but it must never raise TypeError,
    # which is what previously made BASILLIO tell the owner "a technical error occurred".
    assert result["status"] == "completed"
    assert "TypeError" not in result["answer"]
    # It genuinely entered the development pipeline (PM first, then research/review).
    assert captured[:1] == ["project_management"]
