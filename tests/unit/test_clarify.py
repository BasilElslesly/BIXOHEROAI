"""اختبارات أداة الاستيضاح (GEAR-14).

تغطي بناء طلب التوضيح، وكشف الغموض (بما فيه الحالات السلبية الصريحة)،
وتنسيق العرض، وثبات علامة الاستيضاح.
"""

from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
for path in (str(ROOT), str(ROOT / "core" / "agent-orchestrator")):
    if path not in sys.path:
        sys.path.insert(0, path)

from app import clarify  # noqa: E402


class TestBuildClarification:
    """بناء طلب الاستيضاح."""

    def test_builds_request(self):
        request = clarify.build_clarification(
            "أي فرع تقصد؟", options=["طنطا", "القاهرة"], why="التقرير يغطي فرعًا واحدًا."
        )
        assert request.question == "أي فرع تقصد؟"
        assert request.options == ["طنطا", "القاهرة"]
        assert request.why == "التقرير يغطي فرعًا واحدًا."
        assert request.blocking is True

    def test_rejects_empty_question(self):
        with pytest.raises(clarify.ClarificationError):
            clarify.build_clarification("   ")

    def test_rejects_too_long_question(self):
        with pytest.raises(clarify.ClarificationError) as error:
            clarify.build_clarification("س" * 501)
        assert "500" in str(error.value)

    def test_accepts_question_at_the_limit(self):
        request = clarify.build_clarification("س" * 500)
        assert len(request.question) == 500

    def test_rejects_more_than_five_options(self):
        with pytest.raises(clarify.ClarificationError):
            clarify.build_clarification("اختر", options=["أ", "ب", "ج", "د", "هـ", "و"])

    def test_accepts_five_options(self):
        request = clarify.build_clarification("اختر", options=["أ", "ب", "ج", "د", "هـ"])
        assert len(request.options) == 5

    def test_cleans_duplicates_and_blanks(self):
        request = clarify.build_clarification(
            "اختر", options=["طنطا", "  طنطا  ", "", "القاهرة", "طنطا"]
        )
        assert request.options == ["طنطا", "القاهرة"]

    def test_non_blocking_flag(self):
        request = clarify.build_clarification("سؤال", blocking=False)
        assert request.blocking is False


class TestShouldClarify:
    """كشف الغموض: حالات سلبية صريحة وحالات موجبة."""

    def test_missing_date_needs_clarification(self):
        assert clarify.should_clarify("اعمل التقرير", ["date"]) is True

    def test_ambiguous_request_without_client_or_date(self):
        assert clarify.should_clarify("اعمل التقرير", ["date", "client_name"]) is True

    def test_clear_request_with_branch_and_month_is_not_questioned(self):
        assert (
            clarify.should_clarify("اعمل تقرير مبيعات فرع طنطا لشهر نوفمبر", ["date", "client_name"])
            is False
        )

    def test_short_but_complete_request_is_not_questioned(self):
        assert clarify.should_clarify("شغّل الاختبارات", []) is False

    def test_short_request_with_the_needed_key_is_not_questioned(self):
        assert clarify.should_clarify("شغّل اختبارات نوفمبر", ["date"]) is False

    def test_file_path_present_is_not_questioned(self):
        assert clarify.should_clarify("اقرأ app/agents.py", ["file_path"]) is False

    def test_amount_present_is_not_questioned(self):
        assert clarify.should_clarify("سجّل 500 جنيه في الحساب", ["amount"]) is False

    def test_amount_missing_is_questioned(self):
        assert clarify.should_clarify("سجّل التكلفة في الحساب", ["amount"]) is True

    def test_account_number_present(self):
        assert clarify.should_clarify("راجع حساب 12345", ["account_number"]) is False

    def test_project_name_present(self):
        assert clarify.should_clarify("شغّل مشروع الفاتورة", ["project_name"]) is False

    def test_unknown_key_is_ignored(self):
        assert clarify.should_clarify("اعمل التقرير", ["لون_الخلفية"]) is False

    def test_empty_missing_list_is_false(self):
        assert clarify.should_clarify("اعمل التقرير", []) is False

    def test_arabic_alias_keys_are_supported(self):
        assert clarify.should_clarify("اعمل التقرير", ["تاريخ"]) is True
        assert clarify.should_clarify("اعمل تقرير فرع طنطا لشهر نوفمبر", ["تاريخ"]) is False

    def test_arabic_indic_digits_are_recognized(self):
        assert clarify.should_clarify("المبلغ ٥٠٠ جنيه", ["amount"]) is False


class TestFormatClarification:
    """تنسيق طلب التوضيح."""

    def test_contains_question_reason_and_options(self):
        request = clarify.build_clarification(
            "أي فرع تقصد؟", options=["طنطا", "القاهرة"], why="لأن التقرير يغطي فرعًا واحدًا."
        )
        text = clarify.format_clarification(request)
        assert "أي فرع تقصد؟" in text
        assert "لأن التقرير يغطي فرعًا واحدًا." in text
        assert "1) طنطا" in text
        assert "2) القاهرة" in text

    def test_without_options(self):
        text = clarify.format_clarification(clarify.build_clarification("أي فرع؟"))
        assert "أي فرع؟" in text
        assert "الخيارات" not in text

    def test_non_blocking_note(self):
        request = clarify.build_clarification("أي فرع؟", blocking=False)
        assert "توضيحًا فقط" in clarify.format_clarification(request)


class TestClarificationMarker:
    """علامة الاستيضاح."""

    def test_marker_is_stable(self):
        assert clarify.CLARIFY_MARKER == "[[BIXO_CLARIFY]]"

    def test_contains_clarification(self):
        assert clarify.contains_clarification(f"نص {clarify.CLARIFY_MARKER}") is True
        assert clarify.contains_clarification("نص عادي") is False
        assert clarify.contains_clarification("") is False

    def test_tool_output_carries_the_marker(self):
        output = clarify.ask_owner_clarification(
            "أي فرع تقصد؟", options="طنطا، القاهرة", why="التقرير يغطي فرعًا واحدًا."
        )
        assert clarify.CLARIFY_MARKER in output
        assert "أي فرع تقصد؟" in output
        assert "طنطا" in output
        assert "القاهرة" in output

    def test_tool_rejects_empty_question_in_arabic(self):
        output = clarify.ask_owner_clarification("")
        assert "تعذّر" in output
        assert clarify.CLARIFY_MARKER not in output

    def test_parse_options_splits_on_comma_and_pipe(self):
        assert clarify.parse_options("أ، ب|ج , د") == ["أ", "ب", "ج", "د"]
        assert clarify.parse_options("") == []


class _FakeAgent:
    """وكيل زائف يجمع مسجّلات الأدوات."""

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


class TestRegisterClarifyTools:
    """تسجيل الأداة على الوكيل."""

    def test_registers_single_tool(self):
        agent = _FakeAgent()
        clarify.register_clarify_tools(agent)
        assert "ask_owner_clarification" in agent.tools
        tool = agent.tools["ask_owner_clarification"]
        assert tool["description"]
        assert tool["timeout"] == 10
        assert tool["retries"] == 0

    def test_registered_tool_returns_marker(self):
        agent = _FakeAgent()
        clarify.register_clarify_tools(agent)
        output = agent.tools["ask_owner_clarification"]["func"]("أي فرع؟", "طنطا|القاهرة", "سبب")
        assert clarify.CLARIFY_MARKER in output
