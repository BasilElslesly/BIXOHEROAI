"""Tests for the shared skill registry merged from Hermes Agent (MIT)."""
from __future__ import annotations

import pytest

from app.agents import agent_for_domain
from app.skill_registry import (
    AGENT_MISSION,
    INDEX,
    HERMES_INDEX_ALL,
    LOCAL_INDEX,
    ACTIVE_INDEX,
    OWNED_SKILLS,
    SKILL_OWNER,
    owned_skills_for_agent,
    list_skills_for_agent,
    read_skill_for_agent,
    skills_for_agent,
)


def test_hermes_skill_library_is_indexed():
    assert len(INDEX) >= 40
    assert "systematic-debugging" in INDEX
    assert INDEX["systematic-debugging"].category == "software-development"
    assert INDEX["grounded-citations"].category == "research"


def test_every_indexed_skill_is_owned_exactly_once():
    owners = list(SKILL_OWNER.values())
    owned: list[str] = []
    for names, _ in OWNED_SKILLS.values():
        owned.extend(names)
    assert len(owned) == len(set(owned)), "a skill must have exactly one owning agent"
    active_owned = [name for name in owned if name in ACTIVE_INDEX]
    assert set(active_owned) == set(ACTIVE_INDEX), "every active skill must be owned exactly once"
    assert len(active_owned) == len(set(active_owned))
    assert len(owners) == len(HERMES_INDEX_ALL) + len(LOCAL_INDEX) + 6
    # GEAR-12: both Hermes tiers are indexed (40 core + 141 optional).
    # الـ7 المتداخلة (mlops/models, mlops/inference, …) كانت تسقط من المسح قبل الإصلاح.
    assert len(HERMES_INDEX_ALL) == 181
    assert len(LOCAL_INDEX) == 6
    assert len(ACTIVE_INDEX) == len(HERMES_INDEX_ALL) + len(LOCAL_INDEX)


def test_supervisor_skills_are_reference_only_and_never_duplicated():
    # BASILLIO can read its own cross-specialty set; specialists keep the rest.
    basillio_owned = {s.name for s in owned_skills_for_agent("basillio")}
    bixo_owned = {s.name for s in owned_skills_for_agent("bixo")}
    assert basillio_owned.isdisjoint(bixo_owned)
    assert "systematic-debugging" in bixo_owned
    assert "email-inbox-triage" in basillio_owned
    # A specialist can consult supervisor-scope skills without owning them.
    bixo_view = {s.name for s in skills_for_agent("bixo")}
    assert "email-inbox-triage" in bixo_view


def test_specialists_receive_mission_matched_skills():
    assert "systematic-debugging" in {s.name for s in owned_skills_for_agent("bixo")}
    assert "claude-design" in {s.name for s in owned_skills_for_agent("diva")}
    assert "arxiv" in {s.name for s in owned_skills_for_agent("sira")}
    # المالك يعيد التوزيع الحيّ عبر البوت، فلا نُثبّت وكيلًا بعينه هنا:
    # نتحقق أن المهارة مملوكة لوكيل معتمد واحد وتظهر عنده، أيًا كان من اختاره المالك.
    owner = SKILL_OWNER["competitor-news-monitor"]
    assert owner and owner != "xira"
    assert "competitor-news-monitor" in {s.name for s in owned_skills_for_agent(owner)}
    assert "xurl" in {s.name for s in owned_skills_for_agent("wavica")}
    # sdlc-review أعاد المالك توزيعها حيًّا إلى مالك آخر؛ نفس قاعدة المهارات
    # المعاد توزيعها: مملوكة لوكيل معتمد واحد وتظهر عنده.
    sdlc_owner = SKILL_OWNER["sdlc-review"]
    assert sdlc_owner and sdlc_owner != "xira"
    assert "sdlc-review" in {s.name for s in owned_skills_for_agent(sdlc_owner)}
    assert "document-to-action-items" in {s.name for s in owned_skills_for_agent("fino")}


def test_basillio_covers_cross_specialty_work_without_a_dedicated_owner():
    basillio = {s.name for s in owned_skills_for_agent("basillio")}
    for name in ("email-inbox-triage", "google-workspace", "weekly-review-planning", "pdf", "maps"):
        assert name in basillio


def test_removed_host_specific_skills_are_not_in_the_catalog():
    for removed in ("apple-notes", "imessage", "findmy", "apple-reminders"):
        assert removed not in SKILL_OWNER
        assert removed not in HERMES_INDEX_ALL
        assert removed not in INDEX


def test_agent_cannot_read_another_agents_skill():
    with pytest.raises(ValueError):
        read_skill_for_agent("bixo", "claude-design")
    with pytest.raises(ValueError):
        read_skill_for_agent("sira", "test-driven-development")


def test_reading_own_skill_returns_procedure_without_granting_permissions():
    text = read_skill_for_agent("bixo", "systematic-debugging")
    assert "systematic-debugging" in text
    assert "vendor/hermes-agent/skills" in text
    assert "لا تمنح أدوات أو صلاحيات" in text


def test_skill_listing_is_scoped_per_agent():
    bixo_list = list_skills_for_agent("bixo")
    assert "systematic-debugging" in bixo_list
    assert "claude-design" not in bixo_list
    # Specialist view includes supervisor-scope reference skills, but not another specialist's.
    assert "email-inbox-triage" in bixo_list
    assert "arxiv" not in bixo_list
    assert "لا توجد مهارات" in list_skills_for_agent("unknown-agent")


@pytest.mark.parametrize(
    ("domain", "agent"),
    [
        ("coding", "bixo"),
        ("niro", "niro"),
        ("trading", "tiro"),
        ("research", "sira"),
        ("marketing", "niro"),
        ("fino", "wavica"),
        ("automation", "bixo"),
        ("security", "vira"),
        ("general", "basillio"),
    ],
)
def test_domain_owner_mapping_routes_skills_to_the_right_agent(domain, agent):
    assert agent_for_domain(domain) == agent


def test_owner_authored_local_skills_are_active_and_scoped():
    """المهارات المحلية نشطة ومقيّدة بمالك معتمد.

    لا نُثبّت اسم المالك لكل مهارة هنا: المالك يعيد التوزيع حيًّا من البوت
    (`/v1/inventory/{seq}/assign`)، وتثبيت الاسم يجعل الاختبار يفشل بقرار مالك
    صحيح. الثابت المقصود: مالك معتمد، مفهرسة، وظاهرة في مكتبة مالكها فقط.
    """
    local_names = {
        "audio-tts", "egx-thndr-analysis", "ffmpeg-automation",
        "rss-news-aggregator", "semantic-memory", "writing-style",
    }
    known_agents = set(AGENT_MISSION)
    assert "xira" not in known_agents
    for name in local_names:
        owner = SKILL_OWNER[name]
        assert owner in known_agents, name
        assert name in LOCAL_INDEX, name
        assert name in {s.name for s in owned_skills_for_agent(owner)}, name
    assert "audio-tts" not in {s.name for s in skills_for_agent("tiro")}


def test_every_vendored_skill_file_is_indexed():
    """لا يُسقط المسح أي مهارة: الفئات المتداخلة (mlops/models/…) كانت تُفقد."""
    from app.skill_registry import HERMES_INDEX_ALL, OPTIONAL_SKILLS_ROOT, SKILLS_ROOT

    files = [
        path
        for root in (SKILLS_ROOT, OPTIONAL_SKILLS_ROOT)
        for path in root.rglob("SKILL.md")
        if not path.is_symlink()
    ]
    assert len(files) == len(HERMES_INDEX_ALL)
    nested = {"axolotl", "unsloth", "dspy", "segment-anything-model", "llama-cpp", "serving-llms-vllm", "evaluating-llms-harness"}
    assert nested <= set(HERMES_INDEX_ALL)


def test_local_skill_can_be_read_by_its_owner():
    text = read_skill_for_agent("diva", "audio-tts")
    assert "مهارة محلية أنشأها المالك" in text
    assert "skills/audio-tts/SKILL.md" in text


def test_single_catalog_contains_all_active_skills_and_provenance():
    from app.skill_registry import SKILL_CATALOG
    entries = SKILL_CATALOG["skills"]
    counts = SKILL_CATALOG["counts"]
    assert len(entries) == counts["registered_total"]
    # Both Hermes tiers are represented, and the totals are self-consistent.
    assert counts["hermes_total"] == counts["hermes_core"] + counts["hermes_optional"]
    assert counts["hermes_core"] == 40
    assert counts["hermes_optional"] == 141  # أُضيفت 7 مهارات متداخلة كانت تسقط من المسح
    assert counts["learned"] == 6
    assert counts["local"] == 6
    assert counts["active_total"] == sum(1 for item in entries if item.get("status") == "active")
    learned = [item for item in entries if item["source"] == "learned"]
    assert len(learned) == 6
    assert all(item["internet_source_verified"] is False for item in learned)
