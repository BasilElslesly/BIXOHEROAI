"""اختبارات ملف المستخدم وتجميع الذاكرة وحل التعارضات (Honcho → Basil Memories).

كل الاختبارات هنا حتمية وبلا قاعدة بيانات، عدا اختبارين يضبطان اتصالًا وهميًا
لpsycopg (نفس نمط tests/unit/test_sira.py) للتأكد من عدم الكتابة على قاعدة
الإنتاج.
"""

from __future__ import annotations

from datetime import UTC, datetime


from shared import memory_profile as mp


def row(
    row_id: int,
    title: str,
    *,
    content: str = "",
    memory_type: str = "preference",
    metadata: dict | None = None,
    created_at: datetime | None = None,
) -> mp.MemoryRow:
    return mp.MemoryRow(
        id=row_id,
        user_id="basil",
        memory_type=memory_type,
        title=title,
        content=content,
        metadata=metadata or {},
        created_at=created_at or datetime(2026, 11, 1, tzinfo=UTC),
    )


class TestNormalization:
    def test_arabic_diacritics_and_alef_forms_are_unified(self):
        assert mp.normalize("المحكَم") == mp.normalize("المحكم")

    def test_ta_marbuta_matches_heh(self):
        assert mp.normalize("لغة") == mp.normalize("لغه")

    def test_definite_article_is_removed_for_matching(self):
        assert mp.normalize("المفضلة") == mp.normalize("مفضلة")

    def test_latin_text_is_preserved(self):
        assert mp.normalize("Pref-Response Language") == "pref-response language"


class TestConflictDetection:
    def test_same_value_is_duplication_not_conflict(self):
        rows = [
            row(1, "لغة الرد: العربية"),
            row(2, "لغة الرد: العربية"),
        ]
        assert mp.detect_contradictions(rows) == []

    def test_refinement_is_not_conflict(self):
        rows = [
            row(1, "لغة الرد: العربية"),
            row(2, "لغة الرد: العربية الفصحى"),
        ]
        assert mp.detect_contradictions(rows) == []

    def test_real_contradiction_is_detected(self):
        rows = [
            row(1, "لغة الرد: العربية"),
            row(2, "لغة الرد: الإنجليزية"),
        ]
        conflicts = mp.detect_contradictions(rows)
        assert len(conflicts) == 1
        assert conflicts[0].subject == "لغة الرد"

    def test_different_memory_type_is_not_a_conflict(self):
        rows = [
            row(1, "لغة الرد: العربية", memory_type="preference"),
            row(2, "لغة الرد: الإنجليزية", memory_type="fact"),
        ]
        assert mp.detect_contradictions(rows) == []

    def test_superseded_rows_are_ignored(self):
        rows = [
            row(1, "لغة الرد: العربية"),
            row(2, "لغة الرد: الإنجليزية", metadata={"status": "superseded"}),
        ]
        assert mp.detect_contradictions(rows) == []

    def test_values_conflict_helper(self):
        assert mp.values_conflict("العربية", "الإنجليزية") is True
        assert mp.values_conflict("العربية", "العربية") is False
        assert mp.values_conflict("العربية", "العربية الفصحى") is False
        assert mp.values_conflict("", "الإنجليزية") is False


class TestWinnerSelection:
    def test_higher_confidence_wins_even_when_older(self):
        older = row(
            1,
            "لغة الرد: العربية",
            metadata={"confidence": "verified"},
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        newer = row(
            2,
            "لغة الرد: الإنجليزية",
            metadata={"confidence": "unreviewed"},
            created_at=datetime(2026, 11, 1, tzinfo=UTC),
        )
        conflict = mp.detect_contradictions([older, newer])[0]
        assert conflict.winner().id == 1

    def test_newer_wins_when_confidence_is_equal(self):
        older = row(1, "لغة الرد: العربية", created_at=datetime(2026, 1, 1, tzinfo=UTC))
        newer = row(2, "لغة الرد: الإنجليزية", created_at=datetime(2026, 11, 1, tzinfo=UTC))
        conflict = mp.detect_contradictions([older, newer])[0]
        assert conflict.winner().id == 2

    def test_owner_confirmed_conflict_is_flagged_for_owner(self):
        confirmed = row(
            1,
            "لغة الرد: العربية",
            metadata={"confidence": "verified", "owner_decision": "confirmed"},
        )
        other = row(2, "لغة الرد: الإنجليزية")
        conflict = mp.detect_contradictions([confirmed, other])[0]
        assert conflict.needs_owner_decision() is True

    def test_plan_defers_when_owner_confirmed(self):
        confirmed = row(
            1,
            "لغة الرد: العربية",
            metadata={"owner_decision": "confirmed"},
        )
        other = row(2, "لغة الرد: الإنجليزية")
        plan = mp.plan_resolution(mp.detect_contradictions([confirmed, other]))
        assert plan[0]["action"] == "defer"
        assert plan[0]["pending_id"] == 2

    def test_plan_supersedes_otherwise(self):
        rows = [
            row(1, "لغة الرد: العربية", metadata={"confidence": "verified"}),
            row(2, "لغة الرد: الإنجليزية"),
        ]
        plan = mp.plan_resolution(mp.detect_contradictions(rows))
        assert plan[0]["action"] == "supersede"
        assert plan[0]["loser_id"] == 2
        assert plan[0]["winner_id"] == 1

    def test_plan_can_focus_on_one_memory(self):
        rows = [
            row(1, "لغة الرد: العربية"),
            row(2, "لغة الرد: الإنجليزية"),
            row(3, "لغة الرد: الفرنسية"),
        ]
        plan = mp.plan_resolution(mp.detect_contradictions(rows), focus_id=3)
        assert all(step["winner_id"] == 3 or step["loser_id"] == 3 for step in plan)
        assert plan


class TestConsolidation:
    def test_group_requires_minimum_size(self):
        rows = [row(i, f"درس: Fowler", memory_type="learning") for i in (1, 2)]
        assert mp.consolidate_groups(rows, min_group=3) == []

    def test_group_is_built_and_recorded(self):
        rows = [
            row(i, "درس: Fowler", memory_type="learning", metadata={"topic": "Fowler"})
            for i in (1, 2, 3)
        ]
        groups = mp.consolidate_groups(rows, min_group=3)
        assert len(groups) == 1
        assert groups[0]["count"] == 3
        assert groups[0]["source_ids"] == [1, 2, 3]
        assert groups[0]["source_id"].startswith("consolidated:")

    def test_consolidated_output_is_not_consolidated_again(self):
        rows = [
            row(i, "درس: Fowler", memory_type="learning", metadata={"topic": "Fowler"})
            for i in (1, 2, 3)
        ]
        rows.append(
            row(4, "درس: Fowler", memory_type="learning", metadata={"consolidated_from": [1, 2]})
        )
        groups = mp.consolidate_groups(rows, min_group=3)
        assert groups[0]["source_ids"] == [1, 2, 3]

    def test_topic_prefers_metadata(self):
        rows = [
            row(i, f"درس {i}", memory_type="learning", metadata={"topic": "Refactoring"})
            for i in (1, 2, 3)
        ]
        groups = mp.consolidate_groups(rows, min_group=3)
        assert groups[0]["topic"] == "Refactoring"


class TestProfile:
    def test_profile_collects_preferences_and_topics(self):
        rows = [
            row(1, "لغة الرد: العربية", content="أرد بالعربية"),
            row(2, "لغة الرد: العربية", content="أرد بالعربية"),
            row(3, "مشروع: BIXO", memory_type="project", content="المنصة"),
        ]
        profile = mp.build_profile(rows)
        assert len(profile["preferences"]) == 2
        assert profile["counts"]["types"]["project"] == 1
        assert profile["topics"]

    def test_profile_excludes_superseded_rows(self):
        rows = [
            row(1, "لغة الرد: العربية", metadata={"status": "superseded"}),
            row(2, "لغة الرد: الإنجليزية"),
        ]
        profile = mp.build_profile(rows)
        assert len(profile["preferences"]) == 1

    def test_profile_reports_pending_conflicts(self):
        rows = [
            row(1, "لغة الرد: العربية", metadata={"owner_decision": "confirmed"}),
            row(2, "لغة الرد: الإنجليزية"),
        ]
        profile = mp.build_profile(rows)
        assert profile["conflicts"]["total"] == 1
        assert profile["conflicts"]["pending_owner_decision"] == 1


class TestDatabasePaths:
    async def test_resolve_contradictions_dry_run_writes_nothing(self, monkeypatch):
        executed: list[str] = []

        class FakeCursor:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def execute(self, query, params=None):
                executed.append(query)
                self._rows = []

            async def fetchall(self):
                return [
                    (1, "basil", "preference", "لغة الرد: العربية", "", {"confidence": "verified"}, None),
                    (2, "basil", "preference", "لغة الرد: الإنجليزية", "", {"confidence": "unreviewed"}, None),
                ]

            async def fetchone(self):
                return None

        class FakeConn:
            def cursor(self):
                return FakeCursor()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def commit(self):
                return None

        class FakeAsyncConnection:
            @staticmethod
            async def connect(*args, **kwargs):
                return FakeConn()

        monkeypatch.setattr(mp.psycopg, "AsyncConnection", FakeAsyncConnection)
        result = await mp.resolve_contradictions("postgresql://test", dry_run=True)
        assert result["conflicts"] == 1
        assert result["superseded"][0]["loser_id"] == 2
        assert not any("UPDATE bixo_memories" in query for query in executed)

    async def test_consolidation_dry_run_writes_nothing(self, monkeypatch):
        executed: list[str] = []

        class FakeCursor:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def execute(self, query, params=None):
                executed.append(query)

            async def fetchall(self):
                return [
                    (i, "basil", "learning", "درس: Fowler", "محتوى", {"topic": "Fowler"}, None)
                    for i in (1, 2, 3)
                ]

            async def fetchone(self):
                return None

        class FakeConn:
            def cursor(self):
                return FakeCursor()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def commit(self):
                return None

        class FakeAsyncConnection:
            @staticmethod
            async def connect(*args, **kwargs):
                return FakeConn()

        monkeypatch.setattr(mp.psycopg, "AsyncConnection", FakeAsyncConnection)
        result = await mp.consolidate_memories("postgresql://test", min_group=3, dry_run=True)
        assert result["groups"] == 1
        assert not any("INSERT INTO" in query for query in executed)
