"""Isolation and retrieval tests for the memory fabric and the capabilities.

Two questions the owner asked to be proven, not claimed:

1. **Isolation:** opening the memory tools for the agents must not mean that
   any agent can read or write another agent's private memory, and the
   executable capabilities must stay read-only.
2. **Retrieval:** opening the memory to more domains must not degrade what an
   agent gets back — the right project, the right sources, with provenance.
"""
from __future__ import annotations

import asyncio
import inspect
import os


from tests.unit import testdb  # noqa: E402

# المرحلة C3: قاعدة أوفية فريدة — صفر مساس بقاعدة الإنتاج.
DATABASE_URL = testdb.create_ephemeral("tmp_isolation_test")


# --------------------------------------------------------------------------- #
# Isolation
# --------------------------------------------------------------------------- #
def test_recall_is_scoped_to_the_requested_project():
    """Items written under one project do not leak into another project's recall."""
    from shared.memory.recall import recall_context
    from shared.memory.store import write_item

    async def run() -> tuple[int, int]:
        marker = "اختبار-عزل-المشاريع"
        await write_item(
            DATABASE_URL,
            memory_type="semantic",
            content=f"{marker}: معلومة خاصة بمشروع الاختبار العزل فقط",
            topic="isolation_probe:private",
            project="isolation_probe",
            domain="test",
            confidence="verified",
            source_ref="isolation_probe:1",
            tags=["isolation_probe"],
        )
        mine = await recall_context(
            DATABASE_URL, request=marker, project_hint="isolation_probe"
        )
        # اكتب عنصرًا في "trading" كي لا يقع الاستدعاء في مسار fallback الذي
        # يوسّع البحث لكل المشاريع عندما يكون المشروع المعروف فارغًا تمامًا
        # (سلوك موثق في recall.py — اكتشاف المرحلة C3، قرار المالك).
        await write_item(
            DATABASE_URL,
            memory_type="semantic",
            content="عنصر تداول للعزل: استراتيجية محفظة تجريبية",
            topic="trading_probe:wallet",
            source_ref="trading_probe:1",
            project="trading",
            domain="test",
            confidence="verified",
        )
        theirs = await recall_context(DATABASE_URL, request=marker, project_hint="trading")
        mine_ids = {entry["id"] for entry in mine.get("step_4_facts", [])}
        theirs_ids = {entry["id"] for entry in theirs.get("step_4_facts", [])}
        return len(mine_ids), len(theirs_ids & mine_ids)

    mine_count, leaked = asyncio.run(run())
    assert mine_count >= 1, "the item must be reachable inside its own project"
    assert leaked == 0, "a private item leaked into another project's context"


def test_memory_items_carry_owner_and_provenance():
    from shared.memory.store import write_item

    async def run() -> dict:
        item = await write_item(
            DATABASE_URL,
            memory_type="semantic",
            content="اختبار-مصدر-الذاكرة: عنصر بمصدر وتاريخ ودرجة ثقة",
            topic="isolation_probe:provenance",
            project="isolation_probe",
            domain="test",
            confidence="provisional",
            source_ref="isolation_probe:source",
            publisher="Example",
        )
        return item

    item = asyncio.run(run())
    assert item["source_ref"] == "isolation_probe:source"
    assert item["confidence"] == "provisional"
    assert item["validity"] == "valid"
    assert item["project"] == "isolation_probe"


def test_executable_capabilities_are_read_only():
    """No capability may write to the database, the filesystem, or a source."""
    from shared.sira import capabilities

    forbidden = {
        "write_item", "create_task", "update_task", "record_outcome", "store_finding",
        "create_review_claim", "create_learned_skill", "patch_learned_skill",
        "record_proposal", "mark_proposal", "resolve_conflict", "update_validity",
        "write_text", "unlink", "mkdir", "rmtree", "remove", "rename", "move",
    }
    for capability in capabilities.CAPABILITIES:
        source = inspect.getsource(capability.func)
        for name in forbidden:
            assert f".{name}(" not in source, (
                f"{capability.name} calls {name} — the capability must stay read-only"
            )
        assert "unlink" not in source and "rmtree" not in source


def test_capability_tool_registration_is_idempotent():
    """Registering twice on one agent must not raise or duplicate a tool."""
    from app.capability_tools import register_capability_tools

    class FakeAgent:
        def __init__(self):
            self.tools = {}

        def tool_plain(self, *, name, **kwargs):
            def register(function):
                self.tools[name] = function
                return function

            return register

    agent = FakeAgent()
    register_capability_tools(agent, "niro")
    first = set(agent.tools)
    register_capability_tools(agent, "niro")
    assert set(agent.tools) == first
    assert "verify_official_source" in first
    assert "request_sira_skill" in first


def test_skill_request_tool_only_queues_a_proposal():
    """An agent may propose a skill; it may not write into a skill folder."""
    from app import capability_tools

    source = inspect.getsource(capability_tools._request_sira_skill)
    assert "record_proposal" in source
    assert "create_learned_skill" not in source
    assert "patch_learned_skill" not in source


# --------------------------------------------------------------------------- #
# Retrieval
# --------------------------------------------------------------------------- #
def test_recall_returns_provenance_for_every_entry():
    from shared.memory.recall import recall_context

    context = asyncio.run(
        recall_context(DATABASE_URL, request="التحقق من المصادر الرسمية وتقاطعها")
    )
    for section in ("step_3_episodes", "step_4_lessons", "step_4_errors", "step_4_facts"):
        for entry in context.get(section, []):
            assert entry.get("source_ref") or entry.get("publisher"), (
                f"an entry in {section} came without provenance"
            )
            assert entry.get("confidence")
            assert entry.get("validity")


def test_profile_feed_uses_only_the_declared_sources():
    from shared.memory.profiles import PROJECT_PROFILES

    for key, profile_item in PROJECT_PROFILES.items():
        kinds = {source.kind for source in profile_item.available_sources()}
        assert kinds, f"{key} declares no available source"
        for source in profile_item.missing_sources():
            assert source.detail or profile_item.gaps, (
                f"{key}: a missing source must say why it is missing"
            )


def test_profile_reflects_the_owner_mapping():
    from shared.memory.profiles import PROJECT_PROFILES

    assert PROJECT_PROFILES["trading"].owner_agent == "tiro"
    assert PROJECT_PROFILES["accounting"].owner_agent == "fino"
    assert PROJECT_PROFILES["software"].owner_agent == "bixo"
    assert PROJECT_PROFILES["marketing"].owner_agent == "niro"
    assert PROJECT_PROFILES["content"].owner_agent == "diva"


def test_every_profile_declares_its_gaps():
    from shared.memory.profiles import all_profiles

    for item in all_profiles():
        assert item.gaps, f"{item.key} hides its gaps instead of declaring them"
        for gap in item.gaps:
            assert len(gap) > 20
