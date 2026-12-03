"""اختبارات مراجعة سجل القدرات: الجرد، القرار، التدقيق، ومنع التكرار.

بعد إلغاء وكيل XIRA (2026-11-22) صار البند بلا مالك يحمل "unassigned".

لا تلمس هذه الاختبارات السجل الحقيقي: كل اختبار يستخدم نسخة مؤقتة من
الكتالوجين ويستبدل التحقق الفعلي بدالة صريحة.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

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
    monkeypatch.setattr(rev, "PROPOSALS_FILE", tmp_path / "capabilities" / "proposals.json")
    monkeypatch.setattr(rev, "AUDIT_FILE", tmp_path / "capabilities" / "audit.jsonl")
    monkeypatch.setattr(rev, "REQUESTS_FILE", tmp_path / "capabilities" / "requests.jsonl")
    return {"registry": registry, "catalog": catalog, "root": tmp_path}


def test_review_covers_every_registry_item(sandbox):
    review = rev.build_review()
    assert review["total"] == len(xr.all_items())
    assert review["total"] >= 200
    required = {
        "item_id",
        "name",
        "description",
        "source_path",
        "source_exists",
        "catalog_state",
        "merge_state",
        "requires_credentials",
        "risks",
        "classification",
        "classification_reason",
        "proposed_owner",
        "assistant_agents",
        "owner_reason",
        "proposed_decision",
        "decision_reason",
        "version",
        "action_priority",
    }
    for proposal in review["items"]:
        assert required <= set(proposal), proposal["item_id"]
        assert proposal["classification"] in rev.CLASSES, proposal["item_id"]
        assert proposal["proposed_decision"] in rev.DECISIONS, proposal["item_id"]
        assert proposal["proposed_owner"] in set(xr.SETTLE_TARGETS) | {"unassigned"}, proposal["item_id"]
        assert proposal["version"], proposal["item_id"]


def test_review_never_changes_files(sandbox):
    before = {path: path.read_bytes() for path in sandbox.values() if path.is_file()}
    rev.build_review()
    for path, payload in before.items():
        assert path.read_bytes() == payload, f"build_review must stay read-only: {path}"


def test_every_item_has_measured_evidence(sandbox):
    review = rev.build_review()
    for proposal in review["items"]:
        assert Path(proposal["source_path"]).exists(), proposal["item_id"]
        assert proposal["source_exists"] is True, proposal["item_id"]
        assert proposal["description"].strip(), proposal["item_id"]
        assert proposal["merge_state"] in {
            "merged",
            "indexed_only",
            "present_not_indexed",
            "missing_source",
        }, proposal["item_id"]
        assert isinstance(proposal["risks"], list)


def test_rejected_items_are_not_given_a_new_owner(sandbox):
    review = rev.build_review()
    rejected = [p for p in review["items"] if p["proposed_decision"] == "reject"]
    assert rejected
    for proposal in rejected:
        assert proposal["proposed_owner"] == "unassigned", proposal["item_id"]


def test_approve_transfers_ownership_without_claiming_merge(sandbox, monkeypatch):
    monkeypatch.setattr(
        rev,
        "_verify_visibility",
        lambda owner, name: {"visible": True, "loaded_chars": 10, "mentions_skill": True, "lists_skill": True},
    )
    review = rev.build_review()
    target = next(
        p for p in review["items"] if p["proposed_decision"] == "approve" and p["kind"] == "skill"
    )
    result = rev.decide(target["item_id"], "approve", version=target["version"])
    assert result["status"] == "applied", result
    assert result["owner"] == target["proposed_owner"]
    assert result["merge_state"] == "not_merged"

    registry = json.loads(sandbox["registry"].read_text(encoding="utf-8"))
    row = next(item for item in registry["items"] if item["id"] == target["item_id"])
    assert row["planned_owner"] == target["proposed_owner"]
    assert row["status"] != "ported"

    catalog = json.loads(sandbox["catalog"].read_text(encoding="utf-8"))
    entry = next(s for s in catalog["skills"] if s["name"] == target["name"])
    assert entry["owner"] == target["proposed_owner"]

    audit = rev.audit_records()
    assert audit and audit[-1]["status"] == "applied" and audit[-1]["verdict"] == "approve"


def test_duplicate_approval_is_refused(sandbox, monkeypatch):
    monkeypatch.setattr(rev, "_verify_visibility", lambda owner, name: {"visible": True})
    target = next(p for p in rev.build_review()["items"] if p["proposed_decision"] == "approve")
    first = rev.decide(target["item_id"], "approve", version=target["version"])
    assert first["status"] == "applied"
    again = rev.decide(target["item_id"], "approve", version=rev.proposal_for(target["item_id"])["version"])
    assert again["status"] == "duplicate"
    assert len([r for r in rev.audit_records() if r["item_id"] == target["item_id"] and r["status"] == "applied"]) == 1


def test_stale_version_is_refused(sandbox):
    target = rev.build_review()["items"][0]
    result = rev.decide(target["item_id"], "approve", version="deadbeefdeadbeef")
    assert result["status"] == "stale"
    assert rev.audit_records() == []


def test_failed_verification_rolls_back(sandbox, monkeypatch):
    monkeypatch.setattr(
        rev, "_verify_visibility", lambda owner, name: {"visible": False, "error": "not readable"}
    )
    target = next(
        p for p in rev.build_review()["items"] if p["proposed_decision"] == "approve" and p["kind"] == "skill"
    )
    registry_before = sandbox["registry"].read_bytes()
    catalog_before = sandbox["catalog"].read_bytes()
    result = rev.decide(target["item_id"], "approve", version=target["version"])
    assert result["status"] == "failed"
    assert result["rolled_back"] is True
    assert sandbox["registry"].read_bytes() == registry_before
    assert sandbox["catalog"].read_bytes() == catalog_before
    assert rev.audit_records()[-1]["status"] == "failed"


def test_reject_keeps_item_unassigned(sandbox):
    target = next(p for p in rev.build_review()["items"] if p["proposed_owner"] == "unassigned")
    result = rev.decide(target["item_id"], "reject", version=target["version"], comment="خارج النطاق")
    assert result["status"] == "applied" and result["verdict"] == "reject"
    registry = json.loads(sandbox["registry"].read_text(encoding="utf-8"))
    row = next(item for item in registry["items"] if item["id"] == target["item_id"])
    assert row["planned_owner"] == "unassigned"
    assert row["decision"]["verdict"] == "reject"


def test_approve_without_rightful_owner_is_refused(sandbox):
    target = next(p for p in rev.build_review()["items"] if p["proposed_owner"] == "unassigned")
    result = rev.decide(target["item_id"], "approve", version=target["version"])
    assert result["status"] == "no_rightful_owner"


def test_invalid_and_unknown_inputs(sandbox):
    assert rev.decide("skill:missing-item", "approve")["status"] == "not_found"
    assert rev.decide("skill:evm", "maybe")["status"] == "invalid_decision"


def test_request_log_records_delivery(sandbox):
    rev.log_request({"item_id": "skill:evm", "message_id": "77", "channel": "telegram"})
    record = json.loads(rev.REQUESTS_FILE.read_text(encoding="utf-8").splitlines()[-1])
    assert record["item_id"] == "skill:evm" and record["message_id"] == "77"
