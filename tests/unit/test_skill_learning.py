"""Tests for the Skill Learning Loop (adapted from Hermes' skill review + guards)."""
from __future__ import annotations

import json

import pytest

from app import skill_learning, skill_registry
from app.schemas import AgentOutput
from app.skill_learning import (
    create_learned_skill,
    extract_lesson_candidates,
    find_duplicate_lesson,
    list_learned_skills,
    patch_learned_skill,
    read_learned_skill,
    render_skill_markdown,
    review_experience,
    record_skill_use,
    skill_usage_report,
    skill_learning_graph,
    validate_lesson,
)
from app.skill_registry import list_skills_for_agent, read_skill_for_agent

GOOD_SKILL = """---
name: arabic-digit-normalization
description: Normalize Arabic-Indic digits before numeric parsing in BIXO text utilities.
version: 1.0.0
---

# Arabic Digit Normalization

## When to Use

Use before any numeric parsing of Arabic text, because Arabic-Indic digits (٠-٩)
are not accepted by int() and silently produce ValueError.

## Procedure

1. Translate ٠-٩ to 0-9 with str.maketrans before calling int().
2. Keep other characters untouched so punctuation and letters survive.
3. Raise ValueError with a clear Arabic message when the input is empty.

## Pitfalls

- Do not strip whitespace silently; decimals fail differently from empty strings.
"""


@pytest.fixture(autouse=True)
def _isolated_learned_root(tmp_path, monkeypatch):
    monkeypatch.setattr(skill_learning, "LEARNED_ROOT", tmp_path / "learned")
    # The registry resolves learned skills from its own constant (one-way dependency),
    # so the isolation fixture must point both modules at the temp tree.
    monkeypatch.setattr(skill_registry, "LEARNED_ROOT", tmp_path / "learned")
    monkeypatch.setattr(skill_learning, "BACKUP_ROOT", tmp_path / "backups")
    monkeypatch.setattr(skill_learning, "LEDGER", tmp_path / "ledger.jsonl")
    yield


def test_valid_lesson_is_stored_with_provenance_and_private_permissions():
    result = create_learned_skill(
        "bixo", "arabic-digit-normalization", GOOD_SKILL, evidence="test evidence"
    )
    assert result["action"] == "create"
    body = read_learned_skill("bixo", "arabic-digit-normalization")
    assert "provenance: agent=bixo" in body
    assert "evidence_sha256=" in body
    assert (skill_learning.LEARNED_ROOT / "bixo" / "arabic-digit-normalization").is_dir()
    mode = (skill_learning.LEARNED_ROOT / "bixo" / "arabic-digit-normalization" / "SKILL.md").stat().st_mode
    assert mode & 0o777 == 0o600


@pytest.mark.parametrize("agent", ["bixo", "sira", "wavica", "tiro", "niro", "diva", "basillio"])
def test_every_registered_agent_can_learn_independently(agent):
    name = "shared-learning-procedure"
    content = GOOD_SKILL.replace("arabic-digit-normalization", name)
    create_learned_skill(agent, name, content)
    assert read_learned_skill(agent, name) is not None
    assert [row["name"] for row in list_learned_skills(agent)] == [name]
    # Isolation: another agent does not see it.
    other = "sira" if agent != "sira" else "wavica"
    assert name not in [row["name"] for row in list_learned_skills(other)]


def test_unknown_agent_is_rejected():
    with pytest.raises(ValueError):
        create_learned_skill("intruder", "some-skill-name", GOOD_SKILL)


@pytest.mark.parametrize(
    "bad_name",
    ["fix-bug", "issue-1234", "rise-e2b-fix", "today-debug", "singleword", "Too-Caps-name"],
)
def test_incident_level_names_are_rejected(bad_name):
    with pytest.raises(ValueError):
        validate_lesson("bixo", bad_name, GOOD_SKILL)


def test_secrets_are_never_stored():
    leaked = GOOD_SKILL + "\n- Use api key sk-abcdefghijklmnop1234 for the call.\n"
    with pytest.raises(ValueError, match="سر"):
        create_learned_skill("bixo", "arabic-digit-normalization", leaked)


def test_permanent_negative_claims_are_rejected():
    negative = GOOD_SKILL + "\n- The browser tool is broken and cannot use pages.\n"
    with pytest.raises(ValueError, match="سلبي"):
        create_learned_skill("bixo", "arabic-digit-normalization", negative)


def test_lesson_without_when_to_use_section_is_rejected():
    content = GOOD_SKILL.replace("## When to Use", "## Notes")
    with pytest.raises(ValueError, match="When to Use"):
        create_learned_skill("bixo", "arabic-digit-normalization", content)


def test_short_lesson_is_rejected():
    thin = "---\nname: too-short-lesson\ndescription: barely anything here\n---\n\n## When to Use\n\nfew words\n"
    with pytest.raises(ValueError):
        create_learned_skill("bixo", "too-short-lesson", thin)


def test_duplicate_knowledge_is_refused_so_a_lesson_is_stored_once():
    create_learned_skill("bixo", "arabic-digit-normalization", GOOD_SKILL)
    renamed = GOOD_SKILL.replace("arabic-digit-normalization", "digit-normalization-repeat")
    with pytest.raises(ValueError, match="نفس الدرس"):
        create_learned_skill("bixo", "digit-normalization-repeat", renamed)


def test_duplicate_detection_points_at_the_existing_owner_or_none():
    create_learned_skill("bixo", "arabic-digit-normalization", GOOD_SKILL)
    body = "\n".join(
        line.strip("- ") for line in GOOD_SKILL.splitlines() if len(line) > 25
    )
    assert find_duplicate_lesson("bixo", "different-name", body) == "arabic-digit-normalization"
    assert find_duplicate_lesson("bixo", "different-name", "totally new rule about caching keys") is None


def test_patching_bumps_version_and_keeps_a_reversible_backup():
    create_learned_skill("bixo", "arabic-digit-normalization", GOOD_SKILL)
    updated = GOOD_SKILL.replace(
        "- Do not strip whitespace silently; decimals fail differently from empty strings.",
        "- Do not strip whitespace silently; decimals fail differently from empty strings.\n"
        "- Reject mixed Arabic/Latin digit strings explicitly instead of guessing.",
    )
    result = patch_learned_skill("bixo", "arabic-digit-normalization", updated)
    assert result["action"] == "patch"
    body = read_learned_skill("bixo", "arabic-digit-normalization")
    assert "version: 1.0.1" in body
    assert "mixed Arabic/Latin" in body
    assert result["backup"] and "backups" in result["backup"]


def test_patch_requires_existing_skill():
    with pytest.raises(ValueError, match="غير موجودة"):
        patch_learned_skill("bixo", "arabic-digit-normalization", GOOD_SKILL)


def test_ledger_records_every_attempt_including_rejections():
    create_learned_skill("bixo", "arabic-digit-normalization", GOOD_SKILL)
    with pytest.raises(ValueError):
        create_learned_skill("bixo", "another-lesson-name", GOOD_SKILL)  # duplicate
    lines = skill_learning.LEDGER.read_text(encoding="utf-8").strip().splitlines()
    records = [json.loads(line) for line in lines]
    assert records[0]["result"] == "stored"
    assert any(record["result"] == "rejected" for record in records)


def test_learned_skill_appears_in_the_agent_skill_listing_and_is_unreadable_by_others():
    create_learned_skill("bixo", "arabic-digit-normalization", GOOD_SKILL)
    listing = list_skills_for_agent("bixo")
    assert "arabic-digit-normalization" in listing
    assert "مكتسبة من الخبرة" in listing
    text = read_skill_for_agent("bixo", "arabic-digit-normalization")
    assert "data/skills/learned/bixo" in text
    with pytest.raises(ValueError):
        read_skill_for_agent("sira", "arabic-digit-normalization")


def test_render_skill_markdown_builds_a_valid_lesson_from_a_proposal():
    proposal = {
        "name": "checkout-regression-sweep",
        "description": "Sweep checkout flows for regressions after pricing changes.",
        "when_to_use": "After any currency or tax change that touches checkout totals.",
        "steps": ["Run the focused pricing tests", "Verify the ledger totals", "Compare invoices"],
        "pitfalls": ["Tax rounding differs between invoice and cart"],
    }
    content = render_skill_markdown(proposal, "bixo")
    assert validate_lesson("bixo", "checkout-regression-sweep", content).ok
    create_learned_skill("bixo", "checkout-regression-sweep", content)


def test_skill_usage_is_agent_scoped_and_does_not_store_task_text(tmp_path, monkeypatch):
    monkeypatch.setattr(skill_learning, "USAGE_LEDGER", tmp_path / "usage.jsonl")
    result = record_skill_use("bixo", "systematic-debugging", "private customer incident details")
    assert result["recorded"] is True
    report = skill_usage_report("bixo")
    assert report["total_uses"] == 1
    assert report["skills"][0]["skill"] == "systematic-debugging"
    ledger = (tmp_path / "usage.jsonl").read_text(encoding="utf-8")
    assert "private customer incident details" not in ledger
    with pytest.raises(ValueError):
        record_skill_use("bixo", "claude-design", "wrong owner skill")
    with pytest.raises(ValueError):
        skill_usage_report("bixo", "sira")


def test_sira_and_basillio_can_inspect_cross_agent_skill_usage(tmp_path, monkeypatch):
    monkeypatch.setattr(skill_learning, "USAGE_LEDGER", tmp_path / "usage.jsonl")
    record_skill_use("bixo", "systematic-debugging", "debug")
    assert skill_usage_report("sira", "bixo")["total_uses"] == 1
    assert skill_usage_report("basillio", "bixo")["total_uses"] == 1


def test_learning_graph_is_owner_scoped_to_sira_and_includes_learned_skills():
    create_learned_skill("sira", "research-source-triangulation", GOOD_SKILL.replace(
        "arabic-digit-normalization", "research-source-triangulation"
    ))
    graph = skill_learning_graph("sira")
    assert graph["agent_count"] == 9
    assert graph["learned_skill_count"] >= 1
    assert any(node["name"] == "research-source-triangulation" and node["owner"] == "sira" for node in graph["nodes"])
    with pytest.raises(ValueError):
        skill_learning_graph("bixo")


def test_sira_research_with_multiple_sources_can_enter_the_learning_loop():
    result = extract_lesson_candidates(
        "ابحث في معيار أمني",
        "تحليل موثق من مصدرين https://cisa.gov/advisory وhttps://nvd.nist.gov/vuln",
        "NO_MARKER",
        agent_id="sira",
    )
    assert result["productive"] is True
    assert result["evidence_backed_research"] is True
    assert result["source_evidence_count"] == 2


def test_extract_lesson_candidates_marks_unproductive_runs():
    productive = extract_lesson_candidates(
        "أصلح الاختبار", "DONE tests=PASSED check=unit_tests exit_code=0", "DONE+TOOLS_CONFIRMED"
    )
    assert productive["productive"] is True
    assert "unit_tests" in productive["checks_run"]
    unproductive = extract_lesson_candidates("جرّب شيئًا", "كل المحاولات فشلت", "BLOCKED")
    assert unproductive["productive"] is False


class FakeFactory:
    """Mimics AgentFactory.run and returns a canned reviewer proposal."""

    def __init__(self, proposal: dict | None = None, fail: bool = False):
        self.proposal = proposal
        self.fail = fail
        self.calls: list[tuple[str, str]] = []

    async def run(self, domain, message, memory_context="", **kwargs):
        self.calls.append((domain, message))
        if self.fail:
            raise RuntimeError("provider down")
        payload = json.dumps(self.proposal, ensure_ascii=False)
        return AgentOutput(answer=f"```json\n{payload}\n```", provider="fake")


async def test_review_stores_a_proposal_from_the_model():
    factory = FakeFactory({
        "action": "create",
        "name": "arabic-digit-normalization",
        "description": "Normalize Arabic-Indic digits before numeric parsing.",
        "when_to_use": "Before any int() or Decimal() call on Arabic text input.",
        "steps": ["Translate ٠-٩ using str.maketrans", "Then parse with int()"],
        "pitfalls": ["Empty strings raise ValueError before parsing"],
        "evidence": "unit_tests passed after normalization",
    })
    result = await review_experience(
        factory, "bixo", "حول الأرقام العربية", "DONE tests=PASSED", allow_cloud_memory=True
    )
    assert result["action"] == "create"
    assert result["skill"] == "arabic-digit-normalization"
    assert read_learned_skill("bixo", "arabic-digit-normalization") is not None
    # The review ran in the agent's own domain.
    assert factory.calls[0][0] == "coding"


async def test_review_skips_unproductive_runs_without_calling_a_model():
    factory = FakeFactory({"action": "create", "name": "x-y"})
    result = await review_experience(factory, "bixo", "جرّب", "فشل كل شيء", allow_cloud_memory=True)
    assert result["action"] == "none"
    assert factory.calls == []


async def test_review_survives_a_provider_failure():
    factory = FakeFactory(fail=True)
    result = await review_experience(factory, "sira", "بحث", "DONE tests=PASSED", allow_cloud_memory=True)
    assert result["action"] == "none"
    assert "تعذر" in result["reason"]


async def test_review_rejects_incident_scoped_proposals():
    factory = FakeFactory({
        "action": "create",
        "name": "fix-issue-42",
        "description": "Fix the bug from ticket 42 in the parser.",
        "when_to_use": "When ticket 42 recurs.",
        "steps": ["Patch the parser"],
    })
    result = await review_experience(
        factory, "bixo", "أصلح", "DONE tests=PASSED", allow_cloud_memory=True
    )
    assert result["action"] == "none"
    assert read_learned_skill("bixo", "fix-issue-42") is None


async def test_review_returns_none_action_when_model_output_is_not_json():
    class NoJsonFactory(FakeFactory):
        async def run(self, domain, message, memory_context="", **kwargs):
            return AgentOutput(answer="لا يوجد درس واضح", provider="fake")

    result = await review_experience(
        NoJsonFactory(), "tiro", "حلل سهمًا", "DONE tests=PASSED", allow_cloud_memory=True
    )
    assert result["action"] == "none"


def test_skill_package_supporting_files_are_bounded_and_readable(tmp_path, monkeypatch):
    monkeypatch.setattr(skill_learning, "LEARNED_ROOT", tmp_path / "learned")
    body = """---
name: reusable-package-test
 description: A reusable test package for safe artifact storage.
version: 1.0.0
---
# Reusable package
## When to Use
Use this procedure to validate package artifact storage safely.
## Procedure
1. Store the skill instructions.
2. Store reference and template files.
3. Read them without executing them.
""".replace(" description:", "description:")
    result = skill_learning.create_learned_skill(
        "bixo", "reusable-package-test", body,
        artifacts={"templates/example.md": "template", "references/guide.md": "reference"},
    )
    assert set(result["artifacts"]) == {"templates/example.md", "references/guide.md"}
    assert skill_learning.read_skill_artifact("bixo", "reusable-package-test", "templates/example.md") == "template"
    assert len(skill_learning.list_skill_package("bixo", "reusable-package-test")["files"]) == 3
    import pytest
    with pytest.raises(ValueError):
        skill_learning.read_skill_artifact("bixo", "reusable-package-test", "../outside.txt")


def test_skill_usage_scope_records_loaded_and_productive_application(tmp_path, monkeypatch):
    monkeypatch.setattr(skill_learning, "USAGE_LEDGER", tmp_path / "usage.jsonl")
    token = skill_learning.begin_skill_usage_scope("bixo")
    skill_learning.record_skill_use("bixo", "systematic-debugging", "test task")
    result = skill_learning.finish_skill_usage_scope(token, productive=True, task_summary="test task")
    assert result["loaded"] == ["systematic-debugging"]
    assert result["applied"] == ["systematic-debugging"]
    report = skill_learning.skill_usage_report("bixo")
    assert report["total_loads"] == 1
    assert report["total_applications"] == 1
