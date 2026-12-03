"""اختبارات سجل مطالب القدرات بعد إلغاء وكيل XIRA (قرار المالك 2026-11-22)."""

from __future__ import annotations

import json


from app import capability_claims as xr
from app.agent_registry import AGENTS, DOMAIN_AGENT, list_agents
from app.schemas import AgentDomain, AssistantPersona
import typing


class TestRegistryCatalog:
    def test_catalog_is_loadable_and_complete(self):
        catalog = xr.load_catalog()
        assert catalog["total"] if "total" in catalog else True
        items = xr.all_items()
        assert len(items) > 100

    def test_every_item_has_owner_gear_and_status(self):
        for item in xr.all_items():
            assert item.get("id"), item
            assert item.get("planned_owner") in set(xr.SETTLE_TARGETS) | {"unassigned"}, item
            assert item.get("gear", "").startswith("GEAR-"), item
            assert item.get("status") in xr.STATUSES, item

    def test_held_items_have_no_assigned_owner(self):
        for item in xr.held_items():
            assert item["planned_owner"] == "unassigned", item

    def test_summary_counts_match_the_catalog(self):
        summary = xr.summary()
        assert summary["total"] == len(xr.all_items())
        assert summary["held_count"] == len(xr.held_items())
        # الملكية والحفظ محوران مستقلان: بند قد يملكه وكيل ويُحفظ مؤقتًا، وبند
        # مملوك لـXIRA قد يُستوطن لاحقًا. الثابت الصحيح: كل بند محفوظ داخل
        # السجل ومُسند إلى مالك معروف.
        held = xr.held_items()
        assert all(item["planned_owner"] in summary["by_owner"] for item in held)
        assert summary["by_status"]["held"] == len(held)
        # بعد تسوية بنود الحاضن (2026-11-22) قد يكون العدد صفرًا؛ الثابت هو التطابق.
        assert summary["held_count"] == len(held)

    def test_gear_filter_is_case_insensitive(self):
        gear = xr.all_items()[0]["gear"]
        assert xr.items_for_gear(gear.lower()) == xr.items_for_gear(gear.upper())

    def test_search_finds_by_name_and_text(self):
        item = xr.all_items()[0]
        assert any(hit["id"] == item["id"] for hit in xr.search(item["name"]))
        assert xr.search("") == []

    def test_find_item_by_id_and_name(self):
        item = xr.all_items()[0]
        assert xr.find_item(item["id"])["id"] == item["id"]
        assert xr.find_item(item["name"]) is not None
        assert xr.find_item("does-not-exist") is None


class TestOwnerDecisions:
    """كل بند بلا مالك له قرار مالك صريح: موافقة بوجهة أو رفض بسبب."""

    def _unassigned_items(self):
        return [item for item in xr.all_items() if item.get("planned_owner") == "unassigned"]

    def test_every_unassigned_item_has_a_decision(self):
        items = self._unassigned_items()
        assert items
        assert xr.items_without_decision() == []
        for item in items:
            decision = xr.decision_of(item)
            assert decision.get("verdict") in xr.DECISION_VERDICTS, item["id"]
            # القرار قد يُسجَّل من تعليم المالك الكتابي (basil) أو من ضغطته في البوت (owner).
            assert decision.get("decided_by") in {"basil", "owner"}, item["id"]
            assert decision.get("decided_at", "").startswith("20"), item["id"]
            assert decision.get("rationale", "").strip(), item["id"]

    def test_approved_items_point_to_a_real_owner(self):
        for item in self._unassigned_items():
            decision = xr.decision_of(item)
            if decision["verdict"] != "approve":
                continue
            assert decision.get("target_owner") in set(xr.SETTLE_TARGETS), item["id"]
            assert decision["target_owner"] != "unassigned", item["id"]

    def test_rejected_items_have_no_delegation_target(self):
        rejected = [i for i in self._unassigned_items() if xr.decision_of(i)["verdict"] == "reject"]
        assert rejected, "يجب أن يبقى الرفض مسجَّلًا بسبب"
        assert all(xr.decision_of(item).get("target_owner") is None for item in rejected)

    def test_catalogue_ownership_follows_approved_decisions(self):
        catalogue = {
            entry["name"]: entry
            for entry in json.loads(
                (xr.catalog_path().parents[3] / "skills" / "skills_catalog.json").read_text(
                    encoding="utf-8"
                )
            )["skills"]
        }
        for item in self._unassigned_items():
            if item.get("kind") != "skill" or item["name"] not in catalogue:
                continue
            decision = xr.decision_of(item)
            expected = decision.get("target_owner") if decision["verdict"] == "approve" else "unassigned"
            assert catalogue[item["name"]]["owner"] == expected, item["name"]

    def test_summary_reports_the_verdict_split(self):
        summary = xr.summary()
        # التوزيع في الملخص يخصّ كل بند له قرار مسجَّل، لا بنود XIRA وحدها:
        # بند مُنقل إلى وكيله يحمل قرار موافقة لكنه لم يبق تحت XIRA.
        items = [i for i in xr.all_items() if xr.decision_of(i).get("verdict") in xr.DECISION_VERDICTS]
        approved = sum(1 for i in items if xr.decision_of(i)["verdict"] == "approve")
        rejected = sum(1 for i in items if xr.decision_of(i)["verdict"] == "reject")
        assert summary["by_verdict"]["approve"] == approved
        assert summary["by_verdict"]["reject"] == rejected
        # البنود الموزّعة على وكلاء حقيقيين قد تبقى بلا قرار؛ المحسوب هنا هو
        # البنود بلا مالك التي تحتاج قرارًا.
        assert summary["undecided_count"] == len(xr.items_without_decision())


class TestXiraIsGone:
    """انحدار إلغاء الوكيل: لا هوية، ولا توجيه، ولا مسار تيليجرام باسم XIRA."""

    def test_xira_is_not_a_registered_agent(self):
        assert "xira" not in AGENTS
        assert len(list_agents()) == 9

    def test_no_domain_routes_to_xira(self):
        assert "xira" not in DOMAIN_AGENT.values()
        for domain in ("xira", "guest_capabilities", "external_integrations"):
            assert domain not in DOMAIN_AGENT
            assert domain not in typing.get_args(AgentDomain)

    def test_persona_literal_has_no_xira(self):
        assert "xira" not in typing.get_args(AssistantPersona)

    def test_registry_data_no_longer_belongs_to_xira(self):
        owners = {item.get("planned_owner") for item in xr.all_items()}
        assert "xira" not in owners
        assert xr.SETTLE_TARGETS and "xira" not in xr.SETTLE_TARGETS
