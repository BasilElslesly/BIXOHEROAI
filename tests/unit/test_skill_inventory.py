"""اختبارات الجرد الموحّد: 212 قدرة، تعيين الوكيل، التدقيق، والتراجع."""

from __future__ import annotations

import json
import shutil

import pytest

from app import skill_inventory as si
from app import capability_claims as xr
from app import capability_review as rev


@pytest.fixture()
def sandbox(tmp_path, monkeypatch):
    registry = tmp_path / "capability_claims.json"
    catalog = tmp_path / "skills_catalog.json"
    shutil.copy(xr.catalog_path(), registry)
    shutil.copy(rev.SKILLS_CATALOG, catalog)
    monkeypatch.setattr(xr, "catalog_path", lambda: registry)
    monkeypatch.setattr(xr, "_catalog_cache", None)
    monkeypatch.setattr(rev, "SKILLS_CATALOG", catalog)
    monkeypatch.setattr(rev, "REVIEW_ROOT", tmp_path / "capabilities")
    monkeypatch.setattr(rev, "AUDIT_FILE", tmp_path / "capabilities" / "audit.jsonl")
    monkeypatch.setattr(rev, "PROPOSALS_FILE", tmp_path / "capabilities" / "proposals.json")
    monkeypatch.setattr(si, "INVENTORY_ROOT", tmp_path / "capabilities")
    monkeypatch.setattr(si, "INVENTORY_FILE", tmp_path / "capabilities" / "inventory.json")
    monkeypatch.setattr(si, "SEQ_MAP_FILE", tmp_path / "capabilities" / "seq_map.json")
    monkeypatch.setattr(si, "TOOL_OWNERS_FILE", tmp_path / "capabilities" / "tool_owners.json")
    return {"registry": registry, "catalog": catalog}


def test_inventory_covers_every_layer(sandbox):
    inventory = si.build_inventory()
    counts = inventory["counts"]
    assert inventory["total"] == (
        counts["capability_claims"] + counts["owner_authored"] + counts["learned"]
        + counts["unregistered_plugins"] + counts["tools"]
    )
    assert counts["capability_claims"] == len(xr.all_items())
    assert counts["owner_authored"] >= 6
    assert counts["learned"] >= 6
    assert inventory["total"] == len(inventory["items"])
    assert inventory["agents"] == list(si.AGENT_CHOICES)


def test_seqs_and_keys_are_stable_and_unique(sandbox):
    first = si.build_inventory()
    second = si.build_inventory()
    # الترقيم ثابت وفريد وكامل، لكنه لا يتبع ترتيب القائمة (الترتيب محفوظ في seq_map).
    assert sorted(row["seq"] for row in first["items"]) == list(range(1, first["total"] + 1))
    assert {row["key"]: row["seq"] for row in first["items"]} == {
        row["key"]: row["seq"] for row in second["items"]
    }
    assert len({row["key"] for row in first["items"]}) == first["total"]
    for row in first["items"]:
        assert row["version"], row["key"]
        # current_owner قد يكون "unassigned" لبند بلا مالك؛ خيارات الإسناد تبقى وكلاء حقيقيين فقط.
        assert row["current_owner"] in set(si.AGENT_CHOICES) | {"unassigned"}, row["key"]
        assert row["source_path"]


def test_snapshot_is_persisted(sandbox):
    si.build_inventory()
    saved = json.loads(si.INVENTORY_FILE.read_text(encoding="utf-8"))
    assert saved["total"] == len(saved["items"])


def test_assign_moves_ownership_without_merge(sandbox, monkeypatch):
    monkeypatch.setattr(rev, "_verify_visibility", lambda owner, name: {"visible": True, "lists_skill": True})
    row = next(r for r in si.build_inventory()["items"] if r["kind"] == "skill")
    result = si.assign(row["seq"], "bixo", version=row["version"])
    assert result["status"] == "applied", result
    assert result["agent"] == "bixo" and result["merge_state"] == "not_merged"

    catalog = json.loads(sandbox["catalog"].read_text(encoding="utf-8"))
    entry = next(s for s in catalog["skills"] if s["name"] == row["name"])
    assert entry["owner"] == "bixo"
    registry = json.loads(sandbox["registry"].read_text(encoding="utf-8"))
    reg_row = next(i for i in registry["items"] if i["id"] == row["registry_id"])
    assert reg_row["planned_owner"] == "bixo"
    assert reg_row["status"] != "ported"
    assert rev.audit_records()[-1]["component"] == "inventory_assignment"


def test_reassigning_to_same_owner_is_a_noop(sandbox, monkeypatch):
    monkeypatch.setattr(rev, "_verify_visibility", lambda owner, name: {"visible": True})
    row = next(r for r in si.build_inventory()["items"] if r["kind"] == "skill")
    assert si.assign(row["seq"], row["current_owner"], version=row["version"])["status"] == "already_owner"
    assert rev.audit_records() == []


def test_assign_can_change_owner_twice_and_audits_both(sandbox, monkeypatch):
    monkeypatch.setattr(rev, "_verify_visibility", lambda owner, name: {"visible": True})
    row = next(r for r in si.build_inventory()["items"] if r["kind"] == "skill")
    assert si.assign(row["seq"], "sira", version=row["version"])["status"] == "applied"
    fresh = si.item_by_seq(row["seq"])
    assert si.assign(row["seq"], "vira", version=fresh["version"])["status"] == "applied"
    applied = [r for r in rev.audit_records() if r["status"] == "applied" and r["seq"] == row["seq"]]
    assert [r["agent"] for r in applied] == ["sira", "vira"]


def test_failed_verification_rolls_back(sandbox, monkeypatch):
    monkeypatch.setattr(rev, "_verify_visibility", lambda owner, name: {"visible": False, "error": "nope"})
    row = next(r for r in si.build_inventory()["items"] if r["kind"] == "skill")
    target = "vira" if row["current_owner"] != "vira" else "sira"
    before = sandbox["catalog"].read_bytes(), sandbox["registry"].read_bytes()
    result = si.assign(row["seq"], target, version=row["version"])
    assert result["status"] == "failed" and result["rolled_back"] is True
    assert (sandbox["catalog"].read_bytes(), sandbox["registry"].read_bytes()) == before
    assert rev.audit_records()[-1]["status"] == "failed"


def test_stale_version_and_invalid_agent_are_refused(sandbox):
    row = si.build_inventory()["items"][0]
    assert si.assign(row["seq"], "bixo", version="0000000000000000")["status"] == "stale"
    assert si.assign(row["seq"], "nobody")["status"] == "invalid_agent"
    assert si.assign(99999, "bixo")["status"] == "not_found"


def test_learned_experience_cannot_be_reassigned_by_a_button(sandbox):
    learned = next(r for r in si.build_inventory()["items"] if r["kind"] == "learned_skill")
    result = si.assign(learned["seq"], "bixo", version=learned["version"])
    assert result["status"] == "immutable"
    assert result["owner"] == learned["current_owner"]


def test_local_skill_assignment_updates_catalog(sandbox, monkeypatch):
    monkeypatch.setattr(rev, "_verify_visibility", lambda owner, name: {"visible": True})
    row = next(r for r in si.build_inventory()["items"] if r["kind"] == "local_skill")
    target = "niro" if row["current_owner"] != "niro" else "sira"
    result = si.assign(row["seq"], target, version=row["version"])
    assert result["status"] == "applied", result
    catalog = json.loads(sandbox["catalog"].read_text(encoding="utf-8"))
    assert next(s for s in catalog["skills"] if s["name"] == row["name"])["owner"] == target


def test_tool_layer_is_appended_after_existing_seqs(sandbox):
    inventory = si.build_inventory()
    tools = [row for row in inventory["items"] if row["kind"] == "tool"]
    others = [row for row in inventory["items"] if row["kind"] != "tool"]
    assert tools, "أدوات المنسق يجب أن تُجرد"
    assert inventory["counts"]["tools"] == len(tools)
    assert len({row["name"] for row in tools}) == len(tools), "أداة واحدة لكل اسم"
    assert max(row["seq"] for row in others) < min(row["seq"] for row in tools)


def test_tool_assignment_is_attribution_only(sandbox):
    tool = next(row for row in si.build_inventory()["items"] if row["kind"] == "tool")
    before_catalog = sandbox["catalog"].read_bytes()
    before_registry = sandbox["registry"].read_bytes()
    target = "vira" if tool["current_owner"] != "vira" else "sira"
    result = si.assign(tool["seq"], target, version=tool["version"])
    assert result["status"] == "applied", result
    assert result["effect"] == "attribution_only"
    # لا يُمَس كتالوج المهارات ولا سجل القدرات: الأداة ليست ملف ملكية.
    assert sandbox["catalog"].read_bytes() == before_catalog
    assert sandbox["registry"].read_bytes() == before_registry
    owners = json.loads(si.TOOL_OWNERS_FILE.read_text(encoding="utf-8"))
    assert owners[tool["name"]]["agent"] == target
