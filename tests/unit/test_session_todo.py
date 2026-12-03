"""اختبارات قائمة مهام الجلسة (GEAR-13).

تغطي الدوال الخالصة على القائمة، وحدودها، وعزل الجلسات، والأدوات التي
تعمل بلا قاعدة بيانات وبلا شبكة.
"""

from __future__ import annotations

import pathlib
import sys
from datetime import UTC, datetime

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
for path in (str(ROOT), str(ROOT / "core" / "agent-orchestrator")):
    if path not in sys.path:
        sys.path.insert(0, path)

from app import session_todo  # noqa: E402
from app import session_todo_tools  # noqa: E402


def _item(text: str = "خطوة", status: str = "pending", item_id: str = "t1") -> session_todo.TodoItem:
    """عنصر اختبار بقيم افتراضية سليمة."""
    moment = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
    return session_todo.TodoItem(
        id=item_id,
        text=text,
        status=status,
        created_at=moment,
        updated_at=moment,
        note="",
    )


class TestAddItem:
    """إضافة عناصر جديدة."""

    def test_adds_item_and_returns_new_list(self):
        items, item = session_todo.add_item([], "اقرأ ملف agents.py")
        assert len(items) == 1
        assert items[0].text == "اقرأ ملف agents.py"
        assert items[0].status == "pending"
        assert items[0].id == item.id
        assert item.id  # المعرّف غير فارغ

    def test_does_not_mutate_the_given_list(self):
        original = [_item("أولى")]
        items, _ = session_todo.add_item(original, "ثانية")
        assert len(original) == 1
        assert len(items) == 2

    def test_rejects_empty_text(self):
        with pytest.raises(ValueError) as error:
            session_todo.add_item([], "   ")
        assert "نص العنصر مطلوب" in str(error.value)

    def test_max_items_is_fifty(self):
        assert session_todo.MAX_ITEMS == 50
        items = [_item(f"خطوة {index}", item_id=f"t{index}") for index in range(50)]
        with pytest.raises(ValueError) as error:
            session_todo.add_item(items, "خطوة إضافية")
        assert "الحد الأقصى" in str(error.value)

    def test_accepts_item_below_the_limit(self):
        items = [_item(f"خطوة {index}", item_id=f"t{index}") for index in range(49)]
        new_items, _ = session_todo.add_item(items, "خطوة أخيرة")
        assert len(new_items) == 50

    def test_ids_are_unique_for_same_text(self):
        first_list, first = session_todo.add_item([], "خطوتان متشابهتان")
        _, second = session_todo.add_item(first_list, "خطوتان متشابهتان")
        assert first.id != second.id


class TestUpdateItem:
    """تعديل العناصر."""

    def test_updates_status(self):
        items = [_item("تحليل السجل")]
        updated = session_todo.update_item(items, "t1", status="in_progress")
        assert updated[0].status == "in_progress"
        assert items[0].status == "pending" # القائمة الأصلية لم تتغير

    def test_updates_text_and_note(self):
        items = [_item("تحليل")]
        updated = session_todo.update_item(items, "t1", text="تحليل أعمق", note="ملاحظة")
        assert updated[0].text == "تحليل أعمق"
        assert updated[0].note == "ملاحظة"

    def test_unknown_id_raises_value_error(self):
        with pytest.raises(ValueError) as error:
            session_todo.update_item([_item()], "t404", status="done")
        assert "t404" in str(error.value)

    def test_unknown_status_raises_value_error(self):
        with pytest.raises(ValueError) as error:
            session_todo.update_item([_item()], "t1", status="finished")
        assert "حالة غير معروفة" in str(error.value)

    def test_cancelled_is_an_allowed_status(self):
        updated = session_todo.update_item([_item()], "t1", status="cancelled")
        assert updated[0].status == "cancelled"


class TestRemoveItem:
    """الحذف الناعم."""

    def test_removal_cancels_the_item(self):
        updated = session_todo.remove_item([_item()], "t1")
        assert updated[0].status == "cancelled"
        assert len(updated) == 1  # السجل باقٍ، الحالة فقط تغيّرت

    def test_removal_of_unknown_id_raises(self):
        with pytest.raises(ValueError):
            session_todo.remove_item([_item()], "t9")


class TestNextItem:
    """العنصر التالي المقترح."""

    def test_returns_first_active_item(self):
        items = [
            _item("أولى", status="done", item_id="t1"),
            _item("ثانية", status="pending", item_id="t2"),
            _item("ثالثة", status="in_progress", item_id="t3"),
        ]
        assert session_todo.next_item(items).id == "t2"

    def test_returns_none_when_no_active_item(self):
        items = [_item("أولى", status="done", item_id="t1")]
        assert session_todo.next_item(items) is None

    def test_returns_none_on_empty_list(self):
        assert session_todo.next_item([]) is None


class TestSummaryAndRender:
    """خلاصة القائمة وعرضها."""

    def test_summary_counts_every_status(self):
        items = [
            _item("أولى", status="done", item_id="t1"),
            _item("ثانية", status="pending", item_id="t2"),
            _item("ثالثة", status="pending", item_id="t3"),
            _item("رابعة", status="cancelled", item_id="t4"),
        ]
        result = session_todo.summary(items)
        assert result["total"] == 4
        assert result["counts"]["done"] == 1
        assert result["counts"]["pending"] == 2
        assert result["counts"]["cancelled"] == 1
        assert result["done_percent"] == 25.0
        assert result["active"] == 2
        assert result["complete"] is False

    def test_summary_of_empty_list(self):
        result = session_todo.summary([])
        assert result["total"] == 0
        assert result["done_percent"] == 0.0

    def test_render_shows_status_marks(self):
        items = [
            _item("منجزة", status="done", item_id="t1"),
            _item("متعثرة", status="blocked", item_id="t2"),
        ]
        text = session_todo.render(items)
        assert "منجزة" in text
        assert "⛔" in text
        assert "✅" in text

    def test_render_of_empty_list(self):
        assert "فارغة" in session_todo.render([])


class TestIsComplete:
    """اكتمال القائمة."""

    def test_all_done_is_complete(self):
        assert session_todo.is_complete([_item("أولى", status="done", item_id="t1")]) is True

    def test_done_and_cancelled_is_complete(self):
        items = [
            _item("أولى", status="done", item_id="t1"),
            _item("ثانية", status="cancelled", item_id="t2"),
        ]
        assert session_todo.is_complete(items) is True

    def test_pending_item_is_not_complete(self):
        items = [
            _item("أولى", status="done", item_id="t1"),
            _item("ثانية", status="pending", item_id="t2"),
        ]
        assert session_todo.is_complete(items) is False

    def test_empty_list_is_complete(self):
        assert session_todo.is_complete([]) is True


class TestSessionContext:
    """عزل القوائم بين الجلسات."""

    def teardown_method(self):
        session_todo.clear_session_todos("جلسة-أ")
        session_todo.clear_session_todos("جلسة-ب")

    def test_bind_and_reset(self):
        token = session_todo.bind_session_todos("جلسة-أ")
        try:
            items, _ = session_todo.add_item(session_todo.current_todos(), "عنصر")
            session_todo.set_current_todos(items)
            assert len(session_todo.current_todos()) == 1
        finally:
            session_todo.reset_session_todos(token)
        assert session_todo.current_todos() == []

    def test_two_sessions_do_not_leak(self):
        token_one = session_todo.bind_session_todos("جلسة-أ")
        items_one, _ = session_todo.add_item(session_todo.current_todos(), "عنصر أ")
        session_todo.set_current_todos(items_one)
        session_todo.reset_session_todos(token_one)

        token_two = session_todo.bind_session_todos("جلسة-ب")
        try:
            assert session_todo.current_todos() == []
            items_two, _ = session_todo.add_item(session_todo.current_todos(), "عنصر ب")
            session_todo.set_current_todos(items_two)
        finally:
            session_todo.reset_session_todos(token_two)

        token_again = session_todo.bind_session_todos("جلسة-أ")
        try:
            assert len(session_todo.current_todos()) == 1
            assert session_todo.current_todos()[0].text == "عنصر أ"
        finally:
            session_todo.reset_session_todos(token_again)

    def test_clear_removes_session_list(self):
        token = session_todo.bind_session_todos("جلسة-أ")
        try:
            items, _ = session_todo.add_item(session_todo.current_todos(), "عنصر")
            session_todo.set_current_todos(items)
        finally:
            session_todo.reset_session_todos(token)
        session_todo.clear_session_todos("جلسة-أ")
        token = session_todo.bind_session_todos("جلسة-أ")
        try:
            assert session_todo.current_todos() == []
        finally:
            session_todo.reset_session_todos(token)


class _FakeAgent:
    """وكيل زائف يجمع مسجّلات الأدوات لفحص التسجيل."""

    def __init__(self) -> None:
        self.tools: dict[str, dict] = {}

    def tool_plain(self, name: str, description: str = "", timeout: int = 0, retries: int = 0):
        def decorator(func):
            self.tools[name] = {
                "func": func,
                "description": description,
                "timeout": timeout,
                "retries": retries,
            }
            return func

        return decorator


class TestSessionTodoTools:
    """أدوات الوكيل على قائمة الجلسة."""

    def teardown_method(self):
        session_todo.clear_session_todos("جلسة-الأدوات")

    def test_tools_work_without_database_or_network(self):
        token = session_todo.bind_session_todos("جلسة-الأدوات")
        try:
            added = session_todo_tools.todo_add("اكتب التقرير", note="بالأمس")
            assert "اكتب التقرير" in added

            listed = session_todo_tools.todo_list()
            assert "اكتب التقرير" in listed

            item_id = session_todo.current_todos()[0].id
            updated = session_todo_tools.todo_update(item_id, "done")
            assert "done" in updated or "منجز" in updated

            assert "منجز" in session_todo_tools.todo_next() or "لا يوجد" in session_todo_tools.todo_next()

            cleared = session_todo_tools.todo_clear()
            assert "أُفرغت" in cleared
            assert session_todo.current_todos() == []
        finally:
            session_todo.reset_session_todos(token)

    def test_tools_report_errors_in_arabic(self):
        token = session_todo.bind_session_todos("جلسة-الأدوات")
        try:
            message = session_todo_tools.todo_update("t404", "done")
            assert "تعذّر" in message
            assert "t404" in message
        finally:
            session_todo.reset_session_todos(token)

    def test_tools_module_has_no_database_or_network(self):
        source = (ROOT / "core" / "agent-orchestrator" / "app" / "session_todo_tools.py").read_text(
            encoding="utf-8"
        )
        for forbidden in ("psycopg", "requests", "urllib", "http.client", "socket"):
            assert forbidden not in source

    def test_register_tools(self):
        agent = _FakeAgent()
        session_todo_tools.register_session_todo_tools(agent)
        assert set(agent.tools) == {
            "todo_add",
            "todo_update",
            "todo_list",
            "todo_next",
            "todo_clear",
        }
        for tool in agent.tools.values():
            assert tool["timeout"] == 10
            assert tool["retries"] == 0
            assert tool["description"]
