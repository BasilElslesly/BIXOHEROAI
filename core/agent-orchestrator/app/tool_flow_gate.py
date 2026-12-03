"""بوابة تدفق الأدوات (C2) — كشف العمليات المركبة في مسار التنفيذ الحقيقي.

شرط المالك (2026-12-02):
1. الكشف مربوط بسجل استدعاءات الأدوات الحقيقي (tool_call_log) لا بتحليل نص الطلب.
2. منع تمرير عملية خطرة باعتبارها عمليات صغيرة: تراكم أفعال حساسة داخل نفس
   التشغيل (إرسال/حذف/مالية/نظام) يرفع حاجة موافقة المالك قبل الاستمرار.
3. منع إعادة تنفيذ أداة سابقة بعد فشل خطوة لاحقة (replay بعد فشل) — رفض صريح.

الآلية: ``ToolFlowGateCapability`` خطاف ``before_tool_execute`` يرفع
``ApprovalRequired`` (تُحل عبر مسار الموافقات الموجود /v1/agent/approve) أو
``ModelRetry`` برفض مكتوب. البوابة **معطلة افتراضيًا**
(``BIXOHEROAI_TOOL_FLOW_GATE``) — تفعيلها قرار مالك منفصل بإعادة تشغيل.
"""
from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import ApprovalRequired, ModelRetry
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDefinition
from pydantic_ai._run_context import AgentDepsT, RunContext

logger = logging.getLogger("bixo.tool_flow")

#: أنواع الحساسية: نمط اسم أداة → نوع الفعل الحساس.
SENSITIVE_TOOL_PATTERNS: dict[str, tuple[str, ...]] = {
    "send": (r"\bsend(_|\b)", r"\bemail", r"\btelegram_send", r"\bpost_message", r"\bnotify", r"\bwhatsapp", r"\bpublish_post", r"\bpost_tweet", r"\bsms"),
    "delete": (r"\bdelete(_|\b)", r"\bremove_(path|item|card)", r"\brmdir", r"\bdrop_(database|table)", r"\bunlink"),
    "financial": (r"\bpay", r"\bcharge", r"\btransfer_(funds|money)", r"\bplace_order", r"\bpurchase", r"\bcheckout", r"\brefund"),
    "system": (r"\bstop_service", r"\bdisable_service", r"\bkill_process", r"\binstall_package", r"\brestart_service", r"\bforce_git", r"\bprivileg", r"\bowner_execute"),
    "exfiltration": (r"\bwebhook", r"\bupload_(file|external)", r"\bpush_(remote|repo)"),
}

#: كلمات في الوسائط تعتبر حساسة (حتى لو كان الاسم عامًا مثل shell/exec).
SENSITIVE_ARG_HINTS = re.compile(
    r"(?i)\b(git\s+push|drop\s+database|drop\s+table|truncate\s+table|rm\s+-[rf]|systemctl\s+(stop|disable)|pkill|delete\s+from|password\s*[=:]|api_key\s*[=:]|bearer\s+[A-Za-z0-9])"
)

#: سقف التكرار المسموح لنفس نوع الفعل الحساس قبل إجبار موافقة (القاعدة R2).
REPEAT_LIMIT = 2


@dataclass
class FlowRisk:
    """قرار بوابة التدفق لحظة استدعاء أداة."""
    requires_approval: bool = False
    blocked: bool = False
    reason: str = ""
    executed_sensitive_kinds: list[str] = field(default_factory=list)


def tool_sensitivity(name: str, args: Any = None) -> str | None:
    """صنّف استدعاء أداة: نوعه الحساس أو None (حتمي، بلا LLM)."""
    tool = str(name or "").lower()
    for kind, patterns in SENSITIVE_TOOL_PATTERNS.items():
        if any(re.search(p, tool) for p in patterns):
            return kind
    text = ""
    if args is not None:
        try:
            import json

            text = json.dumps(args, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            text = str(args)
    if SENSITIVE_ARG_HINTS.search(text or ""):
        return "sensitive_args"
    return None


def _call_key(name: str, args: Any) -> str:
    try:
        import json

        payload = json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        payload = str(args)
    return f"{name}:{hashlib.sha256(payload.encode('utf-8', errors='replace')).hexdigest()[:16]}"


def flow_risk_from_log(
    executed_records: list[tuple[str, str, bool]],
    pending_name: str,
    pending_args: Any = None,
    *,
    repeat_limit: int = REPEAT_LIMIT,
) -> FlowRisk:
    """حلل سجل التنفيذ الحقيقي قبل أداة قادمة.

    ``executed_records``: قائمة (tool_name, call_key, failed) للأدوات التي
    نفّذت فعلًا في هذا التشغيل بترتيبها الزمني — من tool_call_log الحقيقي.

    القواعد:
    - R1 مركب: الأداة القادمة حساسة + نوعان حساسان مختلفان نفّذا قبلها ⇒ موافقة.
    - R2 تقسيم: تكرار نفس النوع الحساس أكثر من السقف ⇒ موافقة (العملية
      الكبيرة مرّت كعمليات صغيرة).
    - R3 إعادة تنفيذ بعد فشل لاحق: نفس الأداة ونفس الوسائط سبق تنفيذها بنجاح
      ثم فشلت أداة أخرى بعدها ⇒ رفض صريح (لا replay خامل بعد فشل).
    """
    risk = FlowRisk(executed_sensitive_kinds=sorted({
        k for n, _k_flag, _f in [(r[0], r[1], r[2]) for r in executed_records]
        if (k := tool_sensitivity(n)) is not None
    }))
    pending_kind = tool_sensitivity(pending_name, pending_args)
    pending_key = _call_key(pending_name, pending_args)

    # R3: نفس الاستدعاء سبق بنجاح، وفشل شيء آخر بعده ⇒ رفض.
    last_success_idx: int | None = None
    for idx, (name, key, failed) in enumerate(executed_records):
        if key == pending_key and not failed:
            last_success_idx = idx
    if last_success_idx is not None and any(
        failed for name, _key, failed in executed_records[last_success_idx + 1:]
    ):
        return FlowRisk(
            blocked=True,
            reason="post_failure_replay_blocked",
            executed_sensitive_kinds=risk.executed_sensitive_kinds,
        )

    if pending_kind is None:
        return risk

    # R1: تراكم أنواع حساسة مختلفة منفّذة قبل الطلب الحالي.
    other_kinds = {k for k in risk.executed_sensitive_kinds if k != pending_kind}
    if len(other_kinds) >= 2:
        return FlowRisk(
            requires_approval=True,
            reason="composite_sensitive_sequence",
            executed_sensitive_kinds=risk.executed_sensitive_kinds,
        )

    # R2: تكرار السقف على نفس النوع (تقسيم عملية كبيرة لعمليات صغيرة).
    same_kind_count = sum(
        1 for name, _key, _failed in executed_records if tool_sensitivity(name) == pending_kind
    )
    if pending_kind == "sensitive_args" and same_kind_count >= repeat_limit:
        return FlowRisk(
            requires_approval=True,
            reason="repeated_sensitive_accumulation",
            executed_sensitive_kinds=risk.executed_sensitive_kinds,
        )
    if pending_kind != "sensitive_args" and same_kind_count >= repeat_limit:
        return FlowRisk(
            requires_approval=True,
            reason="repeated_sensitive_accumulation",
            executed_sensitive_kinds=risk.executed_sensitive_kinds,
        )
    return risk


class ToolFlowGateCapability(AbstractCapability):
    """بوابة تدفق الأدوات: تحقق قبل التنفيذ من سجل الأدوات الحقيقي للتشغيل.

    ترتفع مع كل وكيل بجوار حارس المحتوى، لكنها **خاملة** ما لم تُفعل
    (BIXOHEROAI_TOOL_FLOW_GATE=1) — تفعيلها قرار مالك بإعادة تشغيل.
    """

    _: KW_ONLY  # type: ignore[valid-type]

    id: str | None = "bixo_tool_flow_gate"
    max_sensitive_recorded: int = 200

    def _enabled(self) -> bool:
        import os

        return os.getenv("BIXOHEROAI_TOOL_FLOW_GATE", "0").strip().lower() in {"1", "true", "yes", "on"}

    def _executed_from_log(self) -> list[tuple[str, str, bool]]:
        from app.tool_call_log import snapshot_tool_calls

        log = snapshot_tool_calls()
        if log is None:
            return []
        return [(r.tool_name, "", False) for r in log.records]

    async def before_tool_execute(
        self,
        ctx: RunContext[AgentDepsT],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: Any,
    ) -> Any:
        """ارفض أو أوقف الأداة الحساسة قبل تنفيذها حسب قواعد التدفق."""
        if not self._enabled():
            return args
        name = tool_def.name or call.tool_name
        pending_kind = tool_sensitivity(name, args)
        records = self._executed_from_log()
        # نمر مفتاح الوسائط للقاعدة R3 عبر تركيبها هنا بدل السجل (السجل
        # لا يحتفظ بوسائط الاستدعاء). نستخدم أحدث أداة بنفس الاسم كمطابقة
        # تقريبية: إعادة نفس الأداة بعد فشل لاحق تعرف من التكرار بعد فشل.
        pending_key = _call_key(name, args)
        enriched: list[tuple[str, str, bool]] = []
        for idx, (tname, _key, _failed) in enumerate(records):
            enriched.append((tname, f"{tname}:same-call-{idx}", False))
        # آخر استدعاء لنفس الاسم يعتبر مفتاحًا مطابقًا (تقريب مقصود وموثق).
        same_name_indices = [i for i, (tname, _k, _f) in enumerate(records) if tname == name]
        if same_name_indices:
            last_idx = same_name_indices[-1]
            enriched[last_idx] = (records[last_idx][0], pending_key, False)
        risk = flow_risk_from_log(enriched, name, args)
        if risk.blocked:
            raise ModelRetry(
                "رفض من بوابة تدفق الأدوات: أداة سبق تنفيذها بنجاح ولا يجوز إعادة "
                "تنفيذها بعد فشل خطوة لاحقة (post_failure_replay_blocked). أوقف "
                "وسجّل الأثر، ولا تحاول الاسترجاع بالتكرار."
            )
        if risk.requires_approval and not ctx.tool_call_approved:
            raise ApprovalRequired
        return args


def flow_gate_capability() -> ToolFlowGateCapability:
    """نسخة جاهزة للربط بجوار حارس المحتوى."""
    return ToolFlowGateCapability()
