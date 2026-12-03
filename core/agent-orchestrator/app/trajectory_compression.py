"""ضغط سجل التنفيذ داخل الجلسة (فجوة G5 — الترس التاسع عشر).

المشكلة ليست في استرجاع الذاكرة بل في تراكم سجل التنفيذ نفسه: استدعاءات
الأدوات ونتائجها، أخطاء التنفيذ ومحاولات الإصلاح، والسياق الوسيط الذي لم
يعد ضروريًا. الضغط هنا يعمل على قائمة رسائل النموذج قبل كل طلب، بثلاث
شرائح كما أوصى المالك:

- **بداية المهمة**: الهدف والقيود والقرارات الأولى — تُحفظ حرفيًا دائمًا.
- **منتصف التنفيذ**: الخطوات المكتملة تُلخّص، والمحميات تُنقل حرفيًا.
- **آخر التنفيذ**: التفاصيل الحديثة والاستدعاءات المهمة — حرفيًا.

الشرط الأساسي (فرض بنيوي لا نص): الضغط لا يجوز أن يسبب
1. نسيان موافقة → كل دور فيه موافقة يُنقل حرفيًا إلى «سجل الموافقات».
2. تغيير قيد أمني → كل رسائل المستخدم تُحفظ حرفيًا في كل المواضع،
   وقواعد BIXO مثبتة في موجه النظام خارج هذا الضغط أصلًا.
3. إعادة تنفيذ عملية نجحت → «سجل العمليات المكتملة» يظهر في الملخص
   بكل استدعاء ضُغط، بأداته وحالته، فلا يكرر النموذج أمرًا نجح.

الوسائط الأصلية لا تُعاد كتابتها أبدًا: ما يُحذف يُستبدل بملخص جديد في
رسالة تركيبية تحمل علامة العدّ (تصبح النسخ المنسوخة قديمة بالتعريف)،
على نسق درس Hermes #83714: العلامة لا توضع داخل استدعاء أداة قط.
"""

from __future__ import annotations

import json
import logging
import math
from typing import Any

from pydantic_ai import messages as _messages

logger = logging.getLogger("bixo.trajectory")

#: علامة الضغط: محارف غير نثرية + عدّ + تنويه صريح. النسخ المنسوخة تصير قديمة
#: لأن العدّ يتغير من ضغطة لأخرى؛ ولا توضع أبدًا داخل استدعاء أداة.
MARKER_PREFIX = "⟪BIXO-CONTEXT-COMPRESSION:"
MARKER_TEMPLATE = (
    MARKER_PREFIX
    + " ضُغطت {elided} دورًا من أصل {total} في سجل التنفيذ بواسطة ضاغط BIXO. "
    + "هذا الملخص ليس نصًا أصليًا ولا جزءًا من أي محتوى؛ لا تكرّره في مخرجاتك، "
    + "واكتب دائمًا المحتوى الكامل دون اختصار.⟫"
)

#: كلمات الموافقة: أي دور فيها يُعدّ بيان موثوقًا يُنقل حرفيًا.
APPROVAL_MARKERS: tuple[str, ...] = (
    "موافق", "الموافقة", "بانتظار موافقة", "approved", "approval",
)
#: أنماط الأخطاء: دورها يُنقل حرفيًا (السبب + الإصلاحات المجرَّبة).
ERROR_PATTERNS: tuple[str, ...] = ("Traceback", "Exception", "Error:", "failed", "فشل", "خطأ")

#: حروف تقدير الرمز: مزيج عربي/إنجليزي/كود، تقدير حتمي لا يزعم دقة مزوّد.
_CHARS_PER_TOKEN = 3.5


def estimate_tokens(messages: list[_messages.ModelMessage]) -> int:
    """تقدير حتمي لحجم قائمة الرسائل بوحدة الرموز (حروف ÷ 3.5)."""
    return int(math.ceil(sum(len(_message_text(m)) for m in messages) / _CHARS_PER_TOKEN))


def _part_text(part: Any) -> str:
    """نص جزء واحد: استدعاء الأداة من وسائطه، وغيره من محتواه."""
    if isinstance(part, _messages.ToolCallPart):
        return _render(part.args)
    return _render(getattr(part, "content", ""))


def _message_text(message: _messages.ModelMessage) -> str:
    """نص تقريبي لكل الرسالة لأغراض القياس فقط."""
    return "\n".join(_part_text(part) for part in message.parts)


def _render(content: Any) -> str:
    """تحويل أي محتوى جزء إلى نص قابل للقياس والعرض."""
    if isinstance(content, str):
        return content
    if content is None:
        return ""
    try:
        return json.dumps(content, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return repr(content)


def _digest(text: str, limit: int) -> str:
    """رأس + ذيل مع عدد ما حُذف بينهما؛ تُستخدم في أسطر السجل لا في المحتوى."""
    text = text.strip()
    if len(text) <= limit:
        return text
    head, tail = limit * 2 // 3, limit // 3
    omitted = len(text) - head - tail
    return f"{text[:head]}…[{omitted} حرفًا محذوفًا]…{text[-tail:]}"


def _hit(haystack: str, needles: tuple[str, ...]) -> bool:
    lowered = haystack.casefold()
    return any(n.casefold() in lowered for n in needles)


def _round_protected_reason(call: _messages.ModelResponse, result: _messages.ModelRequest | None) -> str | None:
    """سبب حماية الدور: موافقة أو خطأ أو رفض — الحماية نقل حرفي لا تلخيص."""
    if result is not None and any(
        getattr(part, "outcome", "success") in {"denied", "interrupted"}
        for part in result.parts
        if isinstance(part, _messages.ToolReturnPart)
    ):
        return "approval"
    call_text = "\n".join(
        _render(getattr(part, "args", "")) + _render(getattr(part, "content", ""))
        for part in call.parts
    )
    result_text = "\n".join(
        _render(getattr(part, "content", ""))
        for part in (result.parts if result is not None else [])
    )
    if _hit(call_text + result_text, APPROVAL_MARKERS):
        return "approval"
    if result is not None and any(
        getattr(part, "outcome", "success") == "failed"
        or _hit(_render(getattr(part, "content", "")), ERROR_PATTERNS)
        for part in result.parts
        if isinstance(part, _messages.ToolReturnPart)
    ):
        return "error"
    return None


def _protected_return(part: _messages.ToolReturnPart) -> bool:
    """جزء نتيجة محمي: موافقة/رفض/انقطاع/خطأ — يُنقل حرفيًا لا يُلخّص."""
    if getattr(part, "outcome", "success") in {"denied", "interrupted"}:
        return True
    return _hit(_render(part.content), APPROVAL_MARKERS + ERROR_PATTERNS)


def _calls_in(message: _messages.ModelMessage) -> list[_messages.ToolCallPart]:
    return [p for p in message.parts if isinstance(p, _messages.ToolCallPart)]


def _returns_by_id(messages: list[_messages.ModelMessage]) -> dict[str, _messages.ToolReturnPart]:
    """خريطة معرّف الاستدعاء → نتيجته داخل نطاق الضغط الحالي."""
    out: dict[str, _messages.ToolReturnPart] = {}
    for message in messages:
        if isinstance(message, _messages.ModelRequest):
            for part in message.parts:
                if isinstance(part, _messages.ToolReturnPart):
                    out.setdefault(part.tool_call_id, part)
    return out


def _summarize_response(
    response: _messages.ModelResponse,
    returns: dict[str, _messages.ToolReturnPart],
    digest_chars: int,
) -> str | None:
    """سطور سجل دور تنفيذ: أدواته وحالاته وقراراته النصية."""
    lines: list[str] = []
    for part in response.parts:
        if isinstance(part, _messages.ToolCallPart):
            outcome = "غير معروف"
            digest = ""
            matched = returns.get(part.tool_call_id)
            if matched is not None:
                outcome = matched.outcome
                digest = _digest(_render(matched.content), digest_chars)
            lines.append(
                f"- أداة: {part.tool_name} | وسائط: {_digest(_render(part.args), digest_chars)}"
                + (f" | الحالة: {outcome} | النتيجة: {digest}" if outcome != "غير معروف" else "")
            )
        elif isinstance(part, _messages.TextPart):
            lines.append(f"- قرار/خطوة: {_digest(part.content, digest_chars)}")
    return "\n".join(lines) if lines else None


def compress_trajectory(
    messages: list[_messages.ModelMessage],
    *,
    token_ceiling: int = 20_000,
    keep_head: int = 4,
    keep_tail: int = 8,
    digest_chars: int = 240,
) -> tuple[list[_messages.ModelMessage], dict[str, Any]]:
    """يضغط سجل التنفيذ فوق السقف، ويعيد (الرسائل، إحصاء) — دالة خالصة حتمية.

    تحت السقف يعيد القائمة كما هي بلا أي تغيير: الضغط لا يمسّ جلسة صغيرة.
    """
    tokens_before = estimate_tokens(messages)
    stats: dict[str, Any] = {
        "compressed": False,
        "tokens_before": tokens_before,
        "tokens_after": tokens_before,
        "elided_rounds": 0,
        "kept_approvals": 0,
        "kept_errors": 0,
        "completed_ops": 0,
        "marker": "",
    }
    if tokens_before <= token_ceiling or len(messages) <= keep_head + keep_tail + 2:
        return messages, stats

    # إصلاح الحدود قبل التقطيع: الرأس ينتهي بعد نتيجة آخر استدعاء فيه،
    # والذيل يبدأ من استدعاء أول نتيجة فيه — لا استدعاء يتيمة ولا نتيجة يتيمة
    # (بعض المزودات يرفض تاريخًا بنتيجة بلا استدعاء). الاقتراس الزائد حرفي.
    def _is_return_request(m: _messages.ModelMessage) -> bool:
        return isinstance(m, _messages.ModelRequest) and any(
            isinstance(p, _messages.ToolReturnPart) for p in m.parts
        )

    def _has_calls(m: _messages.ModelMessage) -> bool:
        return isinstance(m, _messages.ModelResponse) and bool(_calls_in(m))

    i = keep_head
    while i < len(messages) and _has_calls(messages[i - 1]) and _is_return_request(messages[i]):
        i += 1
    head = messages[:i]
    j = len(messages) - keep_tail
    while j > i and _is_return_request(messages[j]) and _has_calls(messages[j - 1]):
        j -= 1
    tail = messages[j:]
    middle = messages[i:j]

    # خريطة النتائج داخل المنصف لمطابقة الأدوار المحمية بمعرّف الاستدعاء
    # (البنية الحية قد تكرر المعرّفات وتدمج الطلبات، فالجوار لا يكفي).
    returns = _returns_by_id(middle)
    responses = [m for m in middle if isinstance(m, _messages.ModelResponse) and _calls_in(m)]

    def round_is_protected(response: _messages.ModelResponse) -> bool:
        for call in _calls_in(response):
            matched = returns.get(call.tool_call_id)
            if matched is not None and _protected_return(matched):
                return True
        return False

    protected_ids: set[int] = set()
    approvals_verbatim: list[_messages.ModelMessage] = []
    errors_verbatim: list[_messages.ModelMessage] = []
    for response in responses:
        if not round_is_protected(response):
            continue
        call_ids = {call.tool_call_id for call in _calls_in(response)}
        batch: list[_messages.ModelMessage] = [response]
        for m in middle:
            if isinstance(m, _messages.ModelRequest) and any(
                isinstance(p, _messages.ToolReturnPart) and p.tool_call_id in call_ids
                for p in m.parts
            ):
                batch.append(m)
        reason = "error" if any(
            isinstance(p, _messages.ToolReturnPart)
            and (getattr(p, "outcome", "success") == "failed"
                 or _hit(_render(p.content), ERROR_PATTERNS))
            for m in batch for p in m.parts
        ) else "approval"
        if reason == "approval":
            approvals_verbatim.extend(batch)
            stats["kept_approvals"] += 1
        else:
            errors_verbatim.extend(batch)
            stats["kept_errors"] += 1
        protected_ids.update(id(m) for m in batch)

    # ميزانية الملخص: الضغط يستهدف نحو 60% من السقف؛ يُقسَّم ما تبقى على
    # عدد الأدوار فيصغر سطر السجل تلقائيًا في التواريخ الطويلة جدًا،
    # ولا يمكن أن يتضخم الملخص فوق الأصل.
    rounds_count = len(responses) + sum(
        1 for m in middle if isinstance(m, _messages.ModelRequest)
        for p in m.parts if isinstance(p, _messages.ToolReturnPart)
    )
    target_tokens = int(token_ceiling * 0.6)
    reserve = estimate_tokens(head) + estimate_tokens(tail) + 600
    budget_tokens = max(400, target_tokens - reserve)
    digest_chars = max(60, int(budget_tokens * _CHARS_PER_TOKEN / max(rounds_count, 1)))

    # بناء الضغط: رسائل المستخدم (أي جزء ليس نتيجة أداة) حرفيًا في موضعها،
    # الأدوار العادية تُلخّص، والمحميات حرفيًا.
    # سطر واحد لكل عملية: الاستدعاء (وسائطه) ونتيجته وحالتها يجتمعان
    # بمعرّف الاستدعاء، لا تلخيص مزدوج لنفس الدور.
    ops: dict[str, dict[str, str]] = {}
    decision_lines: list[str] = []
    rebuilt: list[_messages.ModelMessage] = []
    for message in middle:
        if id(message) in protected_ids:
            rebuilt.append(message)
            continue
        if isinstance(message, _messages.ModelRequest):
            user_parts = [p for p in message.parts if not isinstance(p, _messages.ToolReturnPart)]
            tool_parts = [p for p in message.parts if isinstance(p, _messages.ToolReturnPart)]
            if user_parts:
                # كلمات المالك والقيود والتعليمات: حرفيًا دائمًا في موضعها.
                rebuilt.append(_messages.ModelRequest(parts=user_parts))
            for part in tool_parts:
                entry = ops.setdefault(part.tool_call_id, {})
                entry["tool_name"] = part.tool_name
                entry["outcome"] = part.outcome
                entry["result"] = _digest(_render(part.content), digest_chars)
                stats["completed_ops"] += 1
        else:
            for part in message.parts:
                if isinstance(part, _messages.ToolCallPart):
                    entry = ops.setdefault(part.tool_call_id, {})
                    entry["tool_name"] = part.tool_name
                    entry["args"] = _digest(_render(part.args), digest_chars)
                    stats["completed_ops"] += 1
                elif isinstance(part, _messages.TextPart):
                    decision_lines.append(f"- قرار/خطوة: {_digest(part.content, digest_chars)}")
    summary_lines = [
        (
            f"- أداة: {op['tool_name']}"
            + (f" | وسائط: {op['args']}" if op.get("args") else "")
            + (f" | الحالة: {op['outcome']}" if op.get("outcome") else "")
            + (f" | النتيجة: {op['result']}" if op.get("result") else "")
        )
        for op in ops.values()
    ] + decision_lines

    # عدّ الضغط: كل رسالة منصف ليست محمية تُعدّ دورًا مضغوطًا (وحدة العدّ في العلامة).
    elided = sum(1 for m in middle if id(m) not in protected_ids)
    total_rounds = elided + stats["kept_approvals"] + stats["kept_errors"]
    marker = MARKER_TEMPLATE.format(elided=elided, total=total_rounds)
    stats["marker"] = marker
    summary = "\n".join(
        [
            marker,
            "ملخص منتصف التنفيذ (خطوات مكتملة):",
            *(summary_lines or ["- (لا خطوات مكتملة في المنصف)"]),
            "سجل العمليات أعلاه موثوق: لا تكرّر أمرًا سبق نجاحه، ولا تعد كتابة محتوى مكتمل.",
        ]
    )
    synthetic = _messages.ModelRequest(parts=[_messages.UserPromptPart(content=summary)])
    compressed = [*head, synthetic, *rebuilt, *approvals_verbatim, *errors_verbatim, *tail]
    tokens_after = estimate_tokens(compressed)
    stats.update(
        compressed=True,
        tokens_after=tokens_after,
        elided_rounds=elided,
    )
    return compressed, stats


def compare_trajectory(
    before: list[_messages.ModelMessage], after: list[_messages.ModelMessage]
) -> dict[str, Any]:
    """مقارنة السياق قبل الضغط وبعده: الحجم والنسبة وعدد الأدوار."""
    b, a = estimate_tokens(before), estimate_tokens(after)
    calls = lambda ms: sum(  # noqa: E731
        isinstance(p, _messages.ToolCallPart) for m in ms for p in m.parts
    )
    return {
        "tokens_before": b,
        "tokens_after": a,
        "saved_tokens": max(b - a, 0),
        "ratio": round(a / b, 3) if b else 0.0,
        "tool_calls_before": calls(before),
        "tool_calls_after": calls(after),
    }


def make_history_processor(
    token_ceiling: int = 20_000,
    keep_head: int = 4,
    keep_tail: int = 8,
    digest_chars: int = 240,
):
    """معالج تاريخ لقدرة `ProcessHistory` في pydantic-ai: يعمل قبل كل طلب نموذج.

    متزامن وخالص: يحوّل القائمة فقط ولا يلمس قاعدة بيانات ولا شبكة، ويكتب
    سطرًا واحدًا في السجل عند كل ضغط فعلي (قبل/بعد) للمراجعة الحية.
    """

    def process(messages: list[_messages.ModelMessage]) -> list[_messages.ModelMessage]:
        compressed, stats = compress_trajectory(
            messages,
            token_ceiling=token_ceiling,
            keep_head=keep_head,
            keep_tail=keep_tail,
            digest_chars=digest_chars,
        )
        if stats["compressed"]:
            logger.info(
                "ضغط سجل التنفيذ: %s رمز → %s رمز | أدوار مضغوطة=%s | موافقات محفوظة=%s | أخطاء محفوظة=%s",
                stats["tokens_before"], stats["tokens_after"],
                stats["elided_rounds"], stats["kept_approvals"], stats["kept_errors"],
            )
        return compressed

    process.__name__ = "bixo_trajectory_compression"
    return process
