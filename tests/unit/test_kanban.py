"""اختبارات لوحة المهام (GEAR-07): القواعد الخالصة وعمليات القراءة/الكتابة.

كل الاختبارات بلا قاعدة بيانات حقيقية وبلا شبكة: عمليات قاعدة البيانات
تُختبر بوصل psycopg مزيف (نمط tests/unit/test_sira.py).
"""

from __future__ import annotations

import pathlib

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for path in (str(ROOT), str(ROOT / "core" / "agent-orchestrator")):
    if path not in sys.path:
        sys.path.insert(0, path)

from app import kanban as board  # noqa: E402
from app import kanban_tools  # noqa: E402


def _card(**overrides) -> board.Card:
    """بطاقة اختبار بقيم افتراضية سليمة."""
    data = {
        "id": 1,
        "title": "تنفيذ ترس لوحة المهام",
        "body": "",
        "column": "backlog",
        "owner_agent": "bixo",
        "created_by": "basillio",
        "created_at": datetime(2026, 11, 21, 9, 0, tzinfo=UTC),
        "updated_at": datetime(2026, 11, 21, 9, 0, tzinfo=UTC),
        "tags": [],
    }
    data.update(overrides)
    return board.Card(**data)


class TestAllowedTransitions:
    """الانتقالات المسموحة لكل عمود."""

    def test_backlog_goes_to_doing_or_blocked(self):
        assert "doing" in board.allowed_transitions("backlog")
        assert "blocked" in board.allowed_transitions("backlog")
        assert "done" not in board.allowed_transitions("backlog")
        assert "review" not in board.allowed_transitions("backlog")

    def test_doing_goes_to_review_or_blocked(self):
        assert "review" in board.allowed_transitions("doing")
        assert "blocked" in board.allowed_transitions("doing")
        assert "done" not in board.allowed_transitions("doing")

    def test_review_goes_to_done_or_back_to_doing(self):
        assert "done" in board.allowed_transitions("review")
        assert "doing" in board.allowed_transitions("review")

    def test_done_and_cancelled_are_terminal(self):
        assert board.allowed_transitions("done") == ()
        assert board.allowed_transitions("cancelled") == ()

    def test_blocked_returns_to_doing(self):
        assert "doing" in board.allowed_transitions("blocked")

    def test_unknown_column_has_no_transitions(self):
        assert board.allowed_transitions("غير_معرف") == ()


class TestValidateTransition:
    """قواعد الانتقال ورسائل الأخطاء العربية."""

    def test_backlog_to_doing_is_allowed(self):
        assert board.validate_transition(_card(column="backlog"), "doing", "basillio") is None

    def test_done_requires_approved_review_verdict(self):
        card = _card(column="review", review_verdict=None)
        problem = board.validate_transition(card, "done", "vira")
        assert problem is not None
        assert "اعتماد المراجع" in problem

    def test_done_with_changes_verdict_is_rejected(self):
        card = _card(column="review", review_verdict="changes")
        problem = board.validate_transition(card, "done", "vira")
        assert problem is not None
        assert "تعديلات مطلوبة" in problem

    def test_done_with_approved_verdict_is_allowed(self):
        card = _card(column="review", review_verdict="approved", reviewer_agent="vira")
        assert board.validate_transition(card, "done", "vira") is None

    def test_done_cannot_skip_review(self):
        card = _card(column="doing", review_verdict="approved")
        problem = board.validate_transition(card, "done", "basillio")
        assert problem is not None
        assert "لا يمكن" in problem

    def test_review_to_doing_requires_changes_verdict(self):
        card = _card(column="review", review_verdict="approved", reviewer_agent="vira")
        problem = board.validate_transition(card, "doing", "vira")
        assert problem is not None
        assert "تعديلات مطلوبة" in problem

    def test_review_to_doing_allowed_with_changes_verdict(self):
        card = _card(column="review", review_verdict="changes", reviewer_agent="vira")
        assert board.validate_transition(card, "doing", "vira") is None

    def test_owner_can_take_card_back_to_doing_after_changes(self):
        """بعد حكم «تعديلات مطلوبة» يعيد المالك البطاقة إلى التنفيذ."""
        card = _card(
            column="review",
            owner_agent="bixo",
            reviewer_agent="vira",
            review_verdict="changes",
        )
        assert board.validate_transition(card, "doing", "bixo") is None

    def test_outsider_cannot_act_on_a_card_in_review(self):
        card = _card(
            column="review",
            owner_agent="bixo",
            reviewer_agent="vira",
            review_verdict="changes",
        )
        problem = board.validate_transition(card, "doing", "sira")
        assert problem is not None
        assert "BASILLIO" in problem

    def test_doing_to_review_requires_owner(self):
        card = _card(column="doing", owner_agent=None)
        problem = board.validate_transition(card, "review", "basillio")
        assert problem is not None
        assert "مالك" in problem

    def test_doing_to_review_with_owner_is_allowed(self):
        card = _card(column="doing", owner_agent="bixo")
        assert board.validate_transition(card, "review", "basillio") is None

    def test_blocked_card_returns_to_doing_only_after_clearing_reason(self):
        card = _card(column="blocked", blocked_reason="تعذر الوصول لقاعدة البيانات")
        problem = board.validate_transition(card, "doing", "basillio")
        assert problem is not None
        assert "سبب الحطر" in problem
        # الرفع requires documenting how the fault was lifted.
        assert (
            board.validate_transition(card, "doing", "basillio", note="رُفع العطل")
            is None
        )

    def test_unknown_target_column_is_rejected(self):
        problem = board.validate_transition(_card(), "غير_معرف", "basillio")
        assert problem is not None
        assert "عمود غير معروف" in problem

    def test_unknown_actor_is_rejected(self):
        problem = board.validate_transition(_card(column="backlog"), "doing", "وكيل_مجهول")
        assert problem is not None
        assert "ليس ضمن وكلاء BIXO" in problem

    def test_cancel_requires_a_reason(self):
        card = _card(column="doing")
        problem = board.validate_transition(card, "cancelled", "basillio")
        assert problem is not None
        assert "سبب الإلغاء" in problem
        assert (
            board.validate_transition(card, "cancelled", "basillio", note="تغيّر الطلب")
            is None
        )

    def test_blocking_requires_a_reason(self):
        card = _card(column="doing")
        problem = board.validate_transition(card, "blocked", "basillio")
        assert problem is not None
        assert "سبب الحطر" in problem
        assert (
            board.validate_transition(
                card, "blocked", "basillio", note="تعذر الوصول لقاعدة البيانات"
            )
            is None
        )


class TestReviewLogic:
    """منطق المراجعة: VIRA يراجع أعمال BIXO، ومراجعة BIXO لعمل VIRA غير مسموحة."""

    def test_vira_reviews_bixo_work(self):
        """الاتجاه المعتمد: VIRA يراجع عمل BIXO."""
        card = _card(
            column="review",
            owner_agent="bixo",
            reviewer_agent="vira",
            review_verdict="approved",
        )
        assert board.can_review("vira", "bixo") is None
        assert board.validate_transition(card, "done", "vira") is None

    def test_bixo_cannot_review_vira_work(self):
        """الاتجاه المعاكس غير مسموح: VIRA read-only فلا يُراجَع عمله."""
        card = _card(
            column="review",
            owner_agent="vira",
            reviewer_agent="bixo",
            review_verdict="approved",
        )
        problem = board.validate_transition(card, "done", "bixo")
        assert problem is not None
        assert "VIRA" in problem

    def test_agent_cannot_review_its_own_work(self):
        assert board.can_review("bixo", "bixo") is not None
        assert board.can_review("vira", "vira") is not None

    def test_basillio_is_the_default_reviewer(self):
        assert board.can_review("basillio", "bixo") is None

    def test_unknown_reviewer_is_rejected(self):
        assert board.can_review("وكيل_مجهول", "bixo") is not None


class TestFinancialApprovalGate:
    """فرق «لا يمكن» عن «يجب موافقة» في بطاقات العمل المالي."""

    def test_financial_card_cannot_be_closed_without_owner_approval(self):
        card = _card(column="review", owner_agent="tiro", review_verdict="approved")
        problem = board.validate_transition(card, "done", "basillio")
        assert problem is not None
        assert problem.startswith(board.APPROVAL_PREFIX)
        assert board.classify_error(problem) == "approval_required"

    def test_financial_card_closes_with_recorded_owner_approval(self):
        card = _card(column="review", owner_agent="fino", review_verdict="approved")
        assert (
            board.validate_transition(
                card, "done", "basillio", owner_approval_ref="رسالة-المالك-123"
            )
            is None
        )

    def test_non_financial_card_needs_no_owner_approval(self):
        card = _card(column="review", owner_agent="bixo", review_verdict="approved")
        assert board.validate_transition(card, "done", "basillio") is None

    def test_plain_denial_is_not_approval_required(self):
        card = _card(column="review", owner_agent="bixo", review_verdict=None)
        problem = board.validate_transition(card, "done", "vira")
        assert board.classify_error(problem) == "denied"


class TestBoardVocabulary:
    """مصطلحات اللوحة: أعمدة معروفة ووكاء معروفون وأثر لا يُحذف."""

    def test_columns_include_the_blocked_and_cancelled_states(self):
        assert set(board.COLUMNS) == {
            "backlog",
            "doing",
            "review",
            "done",
            "blocked",
            "cancelled",
        }

    def test_all_bixo_agents_are_accepted_as_owners(self):
        for agent in board.AGENTS:
            card = _card(column="doing", owner_agent=agent)
            assert board.validate_transition(card, "review", "basillio") is None

    def test_no_transition_removes_a_card(self):
        """لا يوجد انتقال إلى حالة حذف: الإلغاء批发市场."""

        assert "deleted" not in board.COLUMNS
        assert "cancelled" in board.allowed_transitions("doing")

    def test_card_json_exposes_arabic_column_label(self):
        card = _card(column="doing")
        assert card.to_dict()["column_label"] == "قيد التنفيذ"


class TestStaleHeartbeat:
    """كشف البطاقات المتعثرة النبض."""

    def test_fresh_heartbeat_is_not_stale(self):
        now = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)
        card = _card(heartbeat_at=now - timedelta(hours=2))
        assert board.is_stale(card, now) is False

    def test_old_heartbeat_is_stale(self):
        now = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)
        card = _card(heartbeat_at=now - timedelta(hours=30))
        assert board.is_stale(card, now) is True

    def test_updated_at_is_used_when_no_heartbeat(self):
        now = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)
        card = _card(heartbeat_at=None, updated_at=now - timedelta(hours=48))
        assert board.is_stale(card, now) is True

    def test_custom_max_hours(self):
        now = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)
        card = _card(heartbeat_at=now - timedelta(hours=5))
        assert board.is_stale(card, now, max_hours=1) is True
        assert board.is_stale(card, now, max_hours=24) is False


# ---------------------------------------------------------------------------
# اختبارات عمليات قاعدة البيانات بوصل psycopg مزيف
# ---------------------------------------------------------------------------


class FakeCursor:
    """مزيف بسيط: يسجّل الاستعلامات ويجيب بصفوف جاهزة."""

    def __init__(self, behaviours):
        self._behaviours = behaviours
        self.executed: list[tuple[str, tuple]] = []
        self._result: list[tuple] = []

    async def execute(self, query, params=None):
        self.executed.append((query, params or ()))
        self._result = self._behaviours(query, params or ())

    async def fetchone(self):
        return self._result[0] if self._result else None

    async def fetchall(self):
        return list(self._result)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class FakeConnection:
    def __init__(self, behaviours, log):
        self._behaviours = behaviours
        self._log = log

    def cursor(self):
        cursor = FakeCursor(self._behaviours)
        self._log.append(cursor)
        return cursor

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def commit(self):
        return None


def _card_row(card_id: int = 7, **overrides) -> tuple:
    """صف بطاقة بترتيب أعمدة الثابت."""
    data = {
        "id": card_id,
        "title": "بطاقة اختبار",
        "body": "وصف",
        "column": "backlog",
        "owner_agent": "bixo",
        "created_by": "basillio",
        "created_at": datetime(2026, 11, 21, 9, 0, tzinfo=UTC),
        "updated_at": datetime(2026, 11, 21, 9, 0, tzinfo=UTC),
        "due_at": None,
        "tags": '["ساعة"]',
        "source_ref": None,
        "review_verdict": None,
        "reviewer_agent": None,
        "blocked_reason": None,
        "heartbeat_at": None,
    }
    data.update(overrides)
    return tuple(data[name] for name in board.CARD_FIELDS)


def _install_fake_psycopg(monkeypatch, behaviours):
    """يربط psycopg مزيفًا ويعيد قائمة المؤشرات المسجّلة."""
    cursors: list[FakeCursor] = []

    class FakeAsyncConnection:
        @staticmethod
        async def connect(*args, **kwargs):
            return FakeConnection(behaviours, cursors)

    monkeypatch.setattr(board.psycopg, "AsyncConnection", FakeAsyncConnection)
    return cursors


class TestDatabaseOperations:
    """عمليات القراءة والكتابة بلا قاعدة بيانات حقيقية."""

    @pytest.mark.asyncio
    async def test_create_card_returns_card(self, monkeypatch):
        rows = [_card_row()]

        def behaviours(query, params):
            if "INSERT INTO bixo_kanban_cards" in query:
                return rows
            return []

        cursors = _install_fake_psycopg(monkeypatch, behaviours)
        card = await board.create_card(
            "postgresql://fake",
            title="بطاقة اختبار",
            body="وصف",
            owner_agent="bixo",
            tags=["ساعة"],
        )
        assert card.id == 7
        assert card.title == "بطاقة اختبار"
        assert card.tags == ["ساعة"]
        assert card.column == "backlog"
        insert_query = cursors[0].executed[0][0]
        assert "INSERT INTO bixo_kanban_cards" in insert_query

    @pytest.mark.asyncio
    async def test_create_card_requires_title(self, monkeypatch):
        def behaviours(query, params):
            return []

        _install_fake_psycopg(monkeypatch, behaviours)
        with pytest.raises(board.KanbanError) as excinfo:
            await board.create_card("postgresql://fake", title="   ")
        assert "عنوان البطاقة مطلوب" in excinfo.value.message

    @pytest.mark.asyncio
    async def test_create_card_rejects_unknown_owner(self, monkeypatch):
        def behaviours(query, params):
            return []

        _install_fake_psycopg(monkeypatch, behaviours)
        with pytest.raises(board.KanbanError):
            await board.create_card(
                "postgresql://fake", title="بطاقة", owner_agent="وكيل_مجهول"
            )

    @pytest.mark.asyncio
    async def test_list_cards_returns_cards(self, monkeypatch):
        rows = [_card_row(1), _card_row(2, column="doing")]

        def behaviours(query, params):
            if "SELECT" in query:
                return rows
            return []

        cursors = _install_fake_psycopg(monkeypatch, behaviours)
        cards = await board.list_cards("postgresql://fake")
        assert [card.id for card in cards] == [1, 2]
        assert cards[1].column == "doing"
        assert "FROM bixo_kanban_cards" in cursors[0].executed[0][0]

    @pytest.mark.asyncio
    async def test_get_card_returns_none_when_missing(self, monkeypatch):
        def behaviours(query, params):
            return []

        _install_fake_psycopg(monkeypatch, behaviours)
        assert await board.get_card("postgresql://fake", 999) is None

    @pytest.mark.asyncio
    async def test_transition_card_updates_column(self, monkeypatch):
        states = {
            "column": "backlog",
        }

        def behaviours(query, params):
            if "SELECT" in query:
                return [_card_row(**states)]
            if "UPDATE bixo_kanban_cards" in query:
                states["column"] = "doing"
                return [_card_row(column="doing")]
            return []

        cursors = _install_fake_psycopg(monkeypatch, behaviours)
        card = await board.transition_card(
            "postgresql://fake", 7, "doing", "basillio"
        )
        assert card.column == "doing"
        update_queries = [
            query for cursor in cursors for query, _ in cursor.executed
            if "UPDATE bixo_kanban_cards" in query
        ]
        assert update_queries

    @pytest.mark.asyncio
    async def test_transition_card_rejects_invalid_move(self, monkeypatch):
        def behaviours(query, params):
            if "SELECT" in query:
                return [_card_row(column="backlog")]
            return []

        _install_fake_psycopg(monkeypatch, behaviours)
        with pytest.raises(board.KanbanError) as excinfo:
            await board.transition_card("postgresql://fake", 7, "done", "basillio")
        assert "لا يمكن" in excinfo.value.message

    @pytest.mark.asyncio
    async def test_comment_is_stored_and_listed(self, monkeypatch):
        def behaviours(query, params):
            if "INSERT INTO bixo_kanban_comments" in query:
                return [(42,)]
            if "FROM bixo_kanban_comments" in query:
                return [
                    (42, 7, "basillio", "comment", "ملاحظة", datetime(2026, 11, 21, 10, 0, tzinfo=UTC))
                ]
            return []

        _install_fake_psycopg(monkeypatch, behaviours)
        comment_id = await board.add_comment(
            "postgresql://fake", 7, "basillio", "ملاحظة"
        )
        assert comment_id == 42
        comments = await board.list_comments("postgresql://fake", 7)
        assert comments[0]["text"] == "ملاحظة"

    @pytest.mark.asyncio
    async def test_ensure_schema_is_idempotent(self, monkeypatch):
        def behaviours(query, params):
            return []

        cursors = _install_fake_psycopg(monkeypatch, behaviours)
        await board.ensure_schema("postgresql://fake")
        await board.ensure_schema("postgresql://fake")
        statements = [query for cursor in cursors for query, _ in cursor.executed]
        assert all("IF NOT EXISTS" in statement for statement in statements)
        assert any("bixo_kanban_cards" in statement for statement in statements)
        assert any("bixo_kanban_comments" in statement for statement in statements)


class TestToolsSurface:
    """أدوات BASILLIO فوق نفس القواعد."""

    @pytest.mark.asyncio
    async def test_tool_reports_denied_transition(self, monkeypatch):
        def behaviours(query, params):
            if "SELECT" in query:
                return [_card_row(column="backlog")]
            return []

        _install_fake_psycopg(monkeypatch, behaviours)
        result = await kanban_tools.kanban_transition(7, "done", "سبب")
        assert '"status": "error"' in result
        assert '"kind": "denied"' in result

    @pytest.mark.asyncio
    async def test_tool_reports_approval_required(self, monkeypatch):
        def behaviours(query, params):
            if "SELECT" in query:
                return [
                    _card_row(
                        column="review",
                        owner_agent="tiro",
                        review_verdict="approved",
                        reviewer_agent="basillio",
                    )
                ]
            return []

        _install_fake_psycopg(monkeypatch, behaviours)
        result = await kanban_tools.kanban_transition(7, "done", "إنهاء")
        assert '"kind": "approval_required"' in result
        assert board.APPROVAL_PREFIX in result

    def test_register_kanban_tools_attaches_all_tools(self):
        registered: list[str] = []

        class FakeAgent:
            def tool_plain(self, name, description, timeout=30, retries=0):
                def decorator(func):
                    registered.append(name)
                    return func

                return decorator

        kanban_tools.register_kanban_tools(FakeAgent())
        assert registered == [
            "kanban_create",
            "kanban_list",
            "kanban_show",
            "kanban_transition",
            "kanban_comment",
            "kanban_request_review",
            "kanban_review",
            "kanban_heartbeat",
            "kanban_link",
        ]


class TestRealPostgresCompatibility:
    """انحدار: كلمة `column` محجوزة في PostgreSQL، الكود ي quotesها."""

    def test_reserved_column_name_is_quoted_in_schema(self):
        from app import kanban

        statements = "\n".join(kanban.SCHEMA_SQL)
        # The raw (unquoted) form is a syntax error in PostgreSQL.
        assert "(column)" not in statements
        assert '("column")' in statements
        assert kanban._sql_name("column") == '"column"'
        assert kanban._sql_name("owner_agent") == "owner_agent"

    def test_transition_update_quotes_the_column(self):
        from app import kanban

        source = pathlib.Path(kanban.__file__).read_text(encoding="utf-8")
        assert "SET {assignments}" in source
        assert "_sql_name(name)" in source
