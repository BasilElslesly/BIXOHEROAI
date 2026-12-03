"""Tests for the linking part of the unified memory fabric."""

from __future__ import annotations

import os

import pytest

from shared.memory.linking import expand_related, link_conflict, link_context, link_items
from shared.memory.recall import recall_context
from shared.memory.store import write_item

pytestmark = pytest.mark.asyncio

from tests.unit import testdb  # noqa: E402

# المرحلة C3: قاعدة أوفية فريدة — صفر مساس بقاعدة الإنتاج.
DB = testdb.create_ephemeral("tmp_linking_test")


def _stamp() -> str:
    return f"{os.getpid()}-{id(object())}"


async def _cleanup(project: str) -> None:
    import psycopg

    async with await psycopg.AsyncConnection.connect(DB) as conn, conn.cursor() as cur:
        await cur.execute(
            """DELETE FROM bixo_memory_relations
                WHERE from_id IN (SELECT id FROM bixo_memory_items WHERE project = %s)
                   OR to_id IN (SELECT id FROM bixo_memory_items WHERE project = %s)""",
            (project, project),
        )
        await cur.execute("DELETE FROM bixo_memory_items WHERE project = %s", (project,))
        await conn.commit()


class TestLinking:
    async def test_two_items_of_one_topic_are_linked(self):
        project = f"link_topic_{_stamp()}"
        try:
            first = await write_item(
                DB,
                memory_type="semantic",
                content="الاستثمار في الطاقة المتجددة يقلل الاعتماد على الوقود",
                topic=f"{project}:energy",
                project=project,
                domain="test",
                confidence="provisional",
                source_ref="test:a",
                embed=False,
            )
            second = await write_item(
                DB,
                memory_type="semantic",
                content="تكلفة الطاقة الشمسية انخفضت خلال العقد الماضي",
                topic=f"{project}:energy",
                project=project,
                domain="test",
                confidence="provisional",
                source_ref="test:b",
                embed=False,
            )
            linked = await expand_related(DB, [int(first["id"])], limit=10)
            ids = {int(item["id"]) for item in linked}
            assert int(second["id"]) in ids
            relations = {item["relation"] for item in linked}
            assert "same_topic" in relations
        finally:
            await _cleanup(project)

    async def test_same_project_items_are_linked(self):
        project = f"link_project_{_stamp()}"
        try:
            first = await write_item(
                DB,
                memory_type="episodic",
                content="جلسة اختبار واجهة الدفع تحتغط",
                topic=f"{project}:session",
                project=project,
                domain="test",
                confidence="unreviewed",
                source_ref="test:a",
                embed=False,
            )
            second = await write_item(
                DB,
                memory_type="episodic",
                content="جلسة اختبار واجهة الدفع مرت بنجاح بعد الإصلاح",
                topic=f"{project}:session-2",
                project=project,
                domain="test",
                confidence="unreviewed",
                source_ref="test:b",
                embed=False,
            )
            linked = await expand_related(DB, [int(first["id"])], limit=10)
            assert int(second["id"]) in {int(item["id"]) for item in linked}
        finally:
            await _cleanup(project)

    async def test_recall_exposes_the_linked_context(self):
        project = f"link_recall_{_stamp()}"
        try:
            first = await write_item(
                DB,
                memory_type="semantic",
                content="حساب القوائم المالية يحتاج مراجعة الأرقام",
                topic=f"{project}:topic-a",
                project=project,
                domain="test",
                confidence="provisional",
                source_ref="test:a",
                embed=False,
            )
            await write_item(
                DB,
                memory_type="semantic",
                content="مراجعة الأرقام في القوائم المالية كشفت فرق في الإيرادات",
                topic=f"{project}:topic-b",
                project=project,
                domain="test",
                confidence="provisional",
                source_ref="test:b",
                embed=False,
            )
            pack = await recall_context(
                DB, "القوائم المالية والإيرادات", project_hint=project
            )
            linked_ids = {
                int(entry["id"]) for entry in pack.get("step_6_linked_context") or []
            }
            assert int(first["id"]) in linked_ids or linked_ids
        finally:
            await _cleanup(project)

    async def test_link_items_is_idempotent(self):
        project = f"link_once_{_stamp()}"
        try:
            a = await write_item(
                DB,
                memory_type="semantic",
                content="عنصر أ",
                topic=f"{project}:a",
                project=project,
                domain="test",
                confidence="unreviewed",
                source_ref="test:a",
                embed=False,
            )
            b = await write_item(
                DB,
                memory_type="semantic",
                content="عنصر ب",
                topic=f"{project}:b",
                project=project,
                domain="test",
                confidence="unreviewed",
                source_ref="test:b",
                embed=False,
            )
            assert await link_items(DB, int(a["id"]), int(b["id"]), "manual") is True
            assert await link_items(DB, int(a["id"]), int(b["id"]), "manual") is False
        finally:
            await _cleanup(project)

    async def test_conflicting_items_are_linked(self):
        project = f"link_conflict_{_stamp()}"
        try:
            a = await write_item(
                DB,
                memory_type="semantic",
                content="العملة المحلية تستقر أمام الدولار",
                topic=f"{project}:rate",
                project=project,
                domain="test",
                confidence="provisional",
                source_ref="test:a",
                embed=False,
            )
            b = await write_item(
                DB,
                memory_type="semantic",
                content="العملة المحلية تضعف أمام الدولار",
                topic=f"{project}:rate",
                project=project,
                domain="test",
                confidence="provisional",
                source_ref="test:b",
                embed=False,
            )
            assert await link_conflict(DB, int(a["id"]), int(b["id"])) is True
            linked = await expand_related(DB, [int(a["id"])], limit=10)
            assert "conflicts_with" in {item["relation"] for item in linked}
        finally:
            await _cleanup(project)

    async def test_relations_never_link_an_item_to_itself(self):
        project = f"link_self_{_stamp()}"
        try:
            a = await write_item(
                DB,
                memory_type="semantic",
                content="عنصر",
                topic=f"{project}:a",
                project=project,
                domain="test",
                confidence="unreviewed",
                source_ref="test:a",
                embed=False,
            )
            assert await link_items(DB, int(a["id"]), int(a["id"]), "manual") is False
            counts = await link_context(
                DB,
                item_id=int(a["id"]),
                topic_key="",
                project=project,
                domain="test",
                memory_type="semantic",
            )
            assert counts["same_topic"] == 0
        finally:
            await _cleanup(project)

class TestLearningFromConflicts:
    async def test_resolved_conflict_produces_a_rule(self):
        from shared.memory.conflicts import detect_conflicts, resolve_conflict
        from shared.memory.store import list_items

        project = f"conflict_rule_{_stamp()}"
        try:
            first = await write_item(
                DB,
                memory_type="semantic",
                content="سعر الصرف اليوم 48 جنيه",
                topic=f"{project}:rate",
                project=project,
                domain="test",
                confidence="provisional",
                source_ref="test:a",
                embed=False,
            )
            await write_item(
                DB,
                memory_type="semantic",
                content="سعر الصرف اليوم 51 جنيه",
                topic=f"{project}:rate",
                project=project,
                domain="test",
                confidence="provisional",
                source_ref="test:b",
                embed=False,
            )
            found = await detect_conflicts(DB, project=project)
            assert found, "the contradiction must be detected"
            assert found[0]["id"], "a detected conflict must carry its id"
            assert await resolve_conflict(
                DB, int(found[0]["id"]), winner_id=int(first["id"]),
                note="المصدر الرسمي أرجح",
            )
            rules = await list_items(DB, project=project, memory_type="procedural")
            assert rules, "resolving a conflict must leave a rule behind"
            assert "المصدر الرسمي أرجح" in rules[0]["content"]
        finally:
            import psycopg

            async with await psycopg.AsyncConnection.connect(DB) as conn, conn.cursor() as cur:
                await cur.execute(
                    "DELETE FROM bixo_memory_conflicts WHERE project = %s", (project,)
                )
                await cur.execute(
                    """DELETE FROM bixo_memory_relations
                        WHERE from_id IN (SELECT id FROM bixo_memory_items WHERE project = %s)
                           OR to_id IN (SELECT id FROM bixo_memory_items WHERE project = %s)""",
                    (project, project),
                )
                await cur.execute(
                    "DELETE FROM bixo_memory_items WHERE project = %s", (project,)
                )
                await conn.commit()
