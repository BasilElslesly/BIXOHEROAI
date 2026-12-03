"""سجل استدعاءات الأدوات الفعلي لكل تشغيل — رابط الأدلة (شرط المالك، المرحلة 4).

يُربَط لكل دورة مراجعة/تنفيذ، ويُسجَّل فيه كل مخرَج أداة حقيقي يمر من
حارس المحتوى (نقطة واحدة جامعة، بلا تغيير سلوك). تستخدمه طبقة التحقق
لإثبات هوية الاستدعاء ومخرجاته قبل قبول دليل المراجع: ادعاء بأداة لم
تُستدعَ في نفس التشغيل ⇒ لا دليل direct.
"""
from __future__ import annotations

import hashlib
from contextvars import ContextVar, Token
from dataclasses import dataclass, field

MAX_RECORDED_CALLS = 200
MAX_OUTPUT_RECORDED_CHARS = 8000


@dataclass
class ToolCallRecord:
    tool_name: str
    output_sha256: str
    output_excerpt: str
    full_output: str = ""

    def public(self) -> dict[str, str]:
        return {"tool_name": self.tool_name, "output_sha256": self.output_sha256,
                "output_excerpt": self.output_excerpt}


@dataclass
class ToolCallLog:
    records: list[ToolCallRecord] = field(default_factory=list)

    def by_tool(self, tool_name: str) -> list[ToolCallRecord]:
        return [r for r in self.records if r.tool_name == tool_name]

    def has_output(self, tool_name: str, text: str) -> ToolCallRecord | None:
        """هل أخرجت هذه الأداة فعليًا هذا النص (مطابقة تجزئة أو احتواء حرفي)؟"""
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        for record in self.by_tool(tool_name):
            if record.output_sha256 == digest:
                return record
            if text and text in record.full_output:
                return record
        return None


_TOOL_CALL_LOG: ContextVar[ToolCallLog | None] = ContextVar("bixo_tool_call_log", default=None)


def bind_tool_call_log() -> Token:
    return _TOOL_CALL_LOG.set(ToolCallLog())


def reset_tool_call_log(token: Token) -> None:
    _TOOL_CALL_LOG.reset(token)


def snapshot_tool_calls() -> ToolCallLog | None:
    """لقطة السجل الحالي (قراءة فقط للطبقات الأعلى)."""
    return _TOOL_CALL_LOG.get()


def record_tool_output(tool_name: str, output: str) -> None:
    """يسجّل مخرَج أداة حقيقي — يُستدعى من حارس المحتوى حصرًا (نقطة جامعة)."""
    log = _TOOL_CALL_LOG.get()
    if log is None or not tool_name:
        return
    if len(log.records) >= MAX_RECORDED_CALLS:
        return
    text = str(output or "")
    log.records.append(ToolCallRecord(
        tool_name=str(tool_name),
        output_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        output_excerpt=text[:MAX_OUTPUT_RECORDED_CHARS],
        full_output=text,
    ))
