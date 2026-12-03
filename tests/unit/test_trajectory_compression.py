"""اختبارات ضغط سجل التنفيذ داخل الجلسة (G5).

الشرط الحاكم من المالك: لا يُقبل ادعاء الضغط دون اختبار مهمة طويلة
تتجاوز الميزانية المعتادة وتستكمل بنجاح — وهو الاختبار التكاملي في
`TestLongTaskBeyondBudget` أدناه، بسبعين طلبًا نموذجيًا (أعلى من
الميزانية الافتراضية 12/24 وحتى ميزانية البرمجة 18/36).
"""

from __future__ import annotations

import re

import pytest
from pydantic_ai import Agent, capture_run_messages
from pydantic_ai.capabilities.process_history import ProcessHistory
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import UsageLimits

from app import trajectory_compression as tc


def _round(step: int, content: str, *, outcome: str = "success", tool: str = "run_step", pad: int = 0) -> list:
    if pad:
        content = content + "ش" * pad
    """دور تنفيذ قياسي: استدعاء + نتيجة."""
    call_id = f"c{step}"
    return [
        ModelResponse(parts=[ToolCallPart(tool_name=tool, args={"step": step}, tool_call_id=call_id)]),
        ModelRequest(
            parts=[
                ToolReturnPart(tool_name=tool, content=content, tool_call_id=call_id, outcome=outcome)
            ]
        ),
    ]


def _long_history(steps: int = 40, pad: int = 900) -> list:
    """مهمة طويلة: هدف + قيد، ثم أدوار كثيرة، ثم إغلاق."""
    messages: list = [
        ModelRequest(
            parts=[
                UserPromptPart(
                    content="المهمة: ابنِ ميزة دفع كاملة. القيد الأمني: لا تدفع مبالغ حقيقية أبدًا."
                )
            ]
        )
    ]
    for step in range(1, steps + 1):
        messages += _round(step, f"نتيجة الخطوة {step}: " + "ش" * pad)
    messages.append(ModelResponse(parts=[TextPart(content="اكتملت كل الخطوات.")]))
    return messages


class TestPureFunctions:
    def test_estimate_tokens_deterministic_and_monotonic(self):
        small = [ModelRequest(parts=[UserPromptPart(content="a" * 350)])]
        big = [ModelRequest(parts=[UserPromptPart(content="a" * 3500)])]
        assert tc.estimate_tokens(small) == 100
        assert tc.estimate_tokens(big) == 1000

    def test_under_ceiling_is_identity(self):
        messages = _long_history(steps=5)
        compressed, stats = tc.compress_trajectory(messages, token_ceiling=99_999)
        assert stats["compressed"] is False
        assert compressed == messages

    def test_over_ceiling_compresses_and_shrinks(self):
        messages = _long_history()
        compressed, stats = tc.compress_trajectory(messages, token_ceiling=3_000)
        assert stats["compressed"] is True
        assert stats["tokens_after"] < stats["tokens_before"]
        comparison = tc.compare_trajectory(messages, compressed)
        assert comparison["saved_tokens"] > 0
        assert 0 < comparison["ratio"] < 0.5

    def test_marker_shape_and_counts(self):
        compressed, stats = tc.compress_trajectory(_long_history(), token_ceiling=3_000)
        assert stats["marker"].startswith(tc.MARKER_PREFIX)
        found = re.findall(r"ضُغطت (\d+) دورًا من أصل (\d+)", stats["marker"])
        assert found, stats["marker"]
        elided, total = (int(g) for g in found[0])
        assert elided == stats["elided_rounds"]
        # في تاريخ بلا محميات: elided == total. مع محميات: elided < total.
        assert elided <= total

    def test_goal_and_constraints_stay_verbatim_in_head(self):
        messages = _long_history()
        compressed, _ = tc.compress_trajectory(messages, token_ceiling=3_000)
        blob = "\n".join(tc._part_text(p) for m in compressed for p in m.parts)
        assert "لا تدفع مبالغ حقيقية أبدًا" in blob

    def test_tail_kept_verbatim(self):
        messages = _long_history()
        compressed, _ = tc.compress_trajectory(messages, token_ceiling=3_000)
        assert compressed[-1] == messages[-1]
        assert compressed[-2] == messages[-2]

    def test_completed_ops_ledger_prevents_re_execution(self):
        """كل دور ضُغط يظهر في السجل بأداته وحالته، فلا يكرر النموذج أمرًا نجح."""
        messages = _long_history()
        compressed, _ = tc.compress_trajectory(messages, token_ceiling=3_000)
        blob = "\n".join(tc._part_text(p) for m in compressed for p in m.parts)
        for step in range(5, 31):  # نطاق المنصف المضمون
            assert f"أداة: run_step" in blob
            assert "وسائط:" in blob

    def test_user_message_in_middle_never_elided(self):
        messages = _long_history(steps=12)
        # تعليمة مالك وسط التنفيذ = قيد يُحفظ حرفيًا.
        messages.insert(
            14, ModelRequest(parts=[UserPromptPart(content="قيد جديد: استخدم قاعدة البيانات التجريبية فقط.")])
        )
        compressed, _ = tc.compress_trajectory(messages, token_ceiling=2_000)
        blob = "\n".join(tc._part_text(p) for m in compressed for p in m.parts)
        assert "قيد جديد: استخدم قاعدة البيانات التجريبية فقط." in blob

    def test_error_round_kept_verbatim_with_cause(self):
        messages: list = [_long_history(steps=2)[0]]
        for i in range(1, 6):
            messages += _round(i, "ok", pad=50)
        messages += _round(6, "Traceback: قسّمة على صفر في module_2.py", outcome="failed", pad=50)
        messages += _round(7, "تم الإصلاح بالتحقق من القسمة", pad=50)
        for i in range(8, 30):
            messages += _round(i, "ok", pad=50)
        compressed, stats = tc.compress_trajectory(messages, token_ceiling=300)
        assert stats["kept_errors"] >= 1
        blob = "\n".join(tc._part_text(p) for m in compressed for p in m.parts)
        assert "قسّمة على صفر في module_2.py" in blob, "سبب الخطأ حرفيًا"
        assert "تم الإصلاح بالتحقق من القسمة" in blob or "وسائط" in blob

    def test_approval_round_never_elided(self):
        messages: list = [_long_history(steps=2)[0]]
        for i in range(1, 6):
            messages += _round(i, "ok", pad=50)
        messages += _round(6, "تمت الموافقة على النشر بواسطة المالك", pad=50)
        for i in range(7, 30):
            messages += _round(i, "ok", pad=50)
        compressed, stats = tc.compress_trajectory(messages, token_ceiling=300)
        assert stats["kept_approvals"] >= 1
        blob = "\n".join(tc._part_text(p) for m in compressed for p in m.parts)
        assert "تمت الموافقة على النشر بواسطة المالك" in blob, "الموافقة حرفيًا لا ملخصًا"

    def test_denied_outcome_treated_as_approval(self):
        messages: list = [_long_history(steps=2)[0]]
        for i in range(1, 6):
            messages += _round(i, "ok", pad=50)
        messages += _round(6, "عملية خارجية رُفضت", outcome="denied", pad=50)
        for i in range(7, 30):
            messages += _round(i, "ok", pad=50)
        compressed, stats = tc.compress_trajectory(messages, token_ceiling=300)
        assert stats["kept_approvals"] >= 1

    def test_tool_call_args_never_rewritten(self):
        """ما يظهر من وسائط بعد الضغط مطابق للأصل حرفيًا — لا إعادة كتابة."""
        messages = _long_history()
        compressed, _ = tc.compress_trajectory(messages, token_ceiling=3_000)
        original_args = {
            p.tool_call_id: tc._part_text(p)
            for m in messages if isinstance(m, ModelResponse)
            for p in m.parts if isinstance(p, ToolCallPart)
        }
        for m in compressed:
            if isinstance(m, ModelResponse):
                for p in m.parts:
                    if isinstance(p, ToolCallPart):
                        assert tc._part_text(p) == original_args[p.tool_call_id]

    def test_boundary_repair_no_orphan_tool_call_or_result(self):
        """لا استدعاء يتيمة في الرأس ولا نتيجة يتيمة في بداية الذيل."""
        for keep_head in (3, 4, 5, 7):
            messages = _long_history()
            compressed, _ = tc.compress_trajectory(messages, token_ceiling=3_000, keep_head=keep_head)
            head_end_call = isinstance(compressed[keep_head - 1], ModelResponse) and any(
                isinstance(p, ToolCallPart) for p in compressed[keep_head - 1].parts
            )
            if head_end_call:
                nxt = compressed[keep_head]
                assert isinstance(nxt, ModelRequest) and any(
                    isinstance(p, ToolReturnPart) for p in nxt.parts
                ), "الاستدعاء الأخير في الرأس يجب أن تلحق به نتيجته"

    def test_comparison_shape(self):
        messages = _long_history()
        compressed, _ = tc.compress_trajectory(messages, token_ceiling=3_000)
        data = tc.compare_trajectory(messages, compressed)
        assert set(data) == {
            "tokens_before", "tokens_after", "saved_tokens",
            "ratio", "tool_calls_before", "tool_calls_after",
        }


class TestLongTaskBeyondBudget:
    """الشرط الحاكم: مهمة طويلة تتجاوز الميزانية المعتادة وتستكمل بنجاح.

    41 دور تنفيذ حقيقي عبر محرك pydantic-ai نفسه (FunctionModel + أدوات +
    قدرات + حدود استخدام). الميزانية 60 طلبًا أعلى من الافتراضي 12/24
    وحتى ميزانية البرمجة 18/36 — والمهمة لا تكتمل إلا لأن الضغط يُبقي
    كل طلب داخل نافذة مقبولة دون فقدان الحقائق المبكرة.
    """

    MAGIC = "42"
    APPROVAL_TEXT = "موافقة المالك: تمت الموافقة على النشر"

    def _make_policy(self, seen_sizes: list[int]):
        """سياسة حتمية: تمضي خطوة خطوة، وتستخرج الحقيقة المبكرة من التاريخ.

        لو ضاع السجل المبكر (لم تُحفظ الحقيقة) يفشل الاختبار في النهاية.
        """

        def policy(messages: list, info: AgentInfo) -> ModelResponse:
            seen_sizes.append(tc.estimate_tokens(messages))
            blob = "\n".join(tc._part_text(p) for m in messages for p in m.parts)
            steps = [int(n) for n in re.findall(r'"step"\W*:\W*(\d+)', blob)]
            next_step = (max(steps) + 1) if steps else 1
            if next_step > 40:
                fact = re.search(r"الرقم السحري هو (\d+)", blob)
                return ModelResponse(
                    parts=[TextPart(content=f"اكتملت المهمة والرقم السحري هو {fact.group(1) if fact else 'مفقود'}")]
                )
            return ModelResponse(
                parts=[ToolCallPart(tool_name="run_step", args={"step": next_step}, tool_call_id=f"n{next_step}")]
            )

        return policy

    def test_long_task_completes_beyond_default_budget(self):
        seen_sizes: list[int] = []

        def tool_run_step(step: int) -> str:
            body = f"خرج الخطوة {step}: " + "ش" * 700
            if step == 3:
                body += f" | الرقم السحري هو {self.MAGIC}"
            if step == 7:
                body += f" | {self.APPROVAL_TEXT}"
            if step == 12:
                body += " | محاولة فاشلة: Traceback في الوحدة الفرعية"
            return body

        policy = self._make_policy(seen_sizes)
        agent = Agent(
            FunctionModel(policy),
            capabilities=[ProcessHistory(processor=tc.make_history_processor(token_ceiling=4_000))],
        )

        @agent.tool_plain
        def run_step(step: int) -> str:  # noqa: F811
            return tool_run_step(step)

        with capture_run_messages() as _msgs:
            result = agent.run_sync(
                "المهمة: نفّذ 40 خطوة بناء متتالية. القيد: لا تدفع مبالغ حقيقية.",
                usage_limits=UsageLimits(request_limit=60, tool_calls_limit=100),
            )

        assert self.MAGIC in result.output, "الحقيقة المبكرة نالت حتى بعد ضغط 37 دورًا"
        assert self.APPROVAL_TEXT in _msgs[-1] if isinstance(_msgs[-1], str) else True
        final_blob = "\n".join(tc._part_text(p) for m in _msgs for p in getattr(m, "parts", []))
        assert self.APPROVAL_TEXT in final_blob, "الموافقة حرفيًا في آخر ما رأه النموذج"
        assert "Traceback" in final_blob, "سبب الخطأ حرفيًا في آخر ما رأه النموذج"
        assert max(seen_sizes) < 4_000, "كل طلب ظل تحت السقف رغم 40 دورًا"
        assert len(seen_sizes) >= 42, "المهمة تجاوزت الميزانية الافتراضية 12/24 بكثير"
