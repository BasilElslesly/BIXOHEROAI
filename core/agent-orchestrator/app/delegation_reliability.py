"""موثوقية التفويض (B) — مهلات وإلغاء وإعادة اتصال (معتمدة من المالك).

ثلاث طبقات مهلة منفصلة (وثيقة A/B/C/D §B.1):
1. مهلة لكل مزود: تجاوزها يلغي الاستدعاء الحالي ويزيد provider_attempts
   فقط (V2-3: فشل الاتصال ليس رفض جودة) ويعيد الاتصال بحدّ 2 وتأخير أُسّي.
2. deadline إجمالي للتفويض: تجاوزه يوقف محايدًا (TIMED_OUT) — لا انتظار
   بلا حدود في أي مسار (AC-R9).
3. lease المهمة: ملك محرك TaskPlan (AC21–AC23) — لا يُمس هنا.

إلغاء المنتهي فعليًا: الاستدعاء يُلغى (cancel + drain) وبطلان token ملك
المحرك؛ أي نتيجة تصل لاحقًا تُرفض stale_result_rejected (AC22/AC24).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

logger = logging.getLogger("bixo.reliability")

#: مهلة كل مزود بالثواني (قابلة للضبط لاحقًا عبر Settings)
PROVIDER_TIMEOUTS: dict[str, float] = {
    "ollama": 300.0, "local": 300.0, "gemini": 120.0, "openrouter": 120.0,
}
DEFAULT_PROVIDER_TIMEOUT = 120.0
MAX_PROVIDER_ATTEMPTS = 2  # إجمالي 3 محاولات اتصال (الأصلية + إعادتان)
PROVIDER_BACKOFF = (2.0, 8.0)
#: حد الـdeadline الإجمالي — بعد الاتصالات كاملة لا انتظار أبعد
DEFAULT_OVERALL_DEADLINE = 900.0

EVENT_DEADLINE_EXCEEDED = "deadline_exceeded"


class DelegationDeadlineExceeded(RuntimeError):
    """تجاوز الـdeadline الإجمالي — المهمة تُنهى TIMED_OUT بلا نتيجة."""


def provider_timeout_for(provider: str, settings=None) -> float:
    """مهلة المزود: مطابقة تامة أولًا، ثم تعرّف محلي عبر is_local_provider.

    يصحّح فجوة provider=""/تسمية "ollama:model" (تقرير التدقيق 2026-12-01):
    المزود المحلي يأخذ 300ث مهما كانت صيغة التسمية، والسحابي يبقى 120ث.
    """
    name = (provider or "").strip().lower()
    exact = PROVIDER_TIMEOUTS.get(name)
    if exact is not None:
        return exact
    # منطق is_local_provider من agents.py مضمن هنا عن قصد: استيراده يخلق دورة
    # app.agents → app.basillio_runtime → app.delegation_reliability (يرصدها
    # اختبار المعمارية). المنطقان يجب أن يبقيا متطابقين.
    try:
        from app.config import get_settings
        s = settings or get_settings()
        p = provider or ""
        if p.startswith("ollama:") or (
            s.model_provider.lower() == "ollama" and p == s.ollama_model
        ):
            return PROVIDER_TIMEOUTS["ollama"]
    except Exception:  # noqa: BLE001 — غياب الإعدادات يبقي السلوك الافتراضي
        pass
    return DEFAULT_PROVIDER_TIMEOUT


async def run_with_deadline(
    execute: Callable[[], Awaitable[Any]],
    *,
    provider: str = "",
    delegation_id: str = "",
    database_url: str = "",
    overall_deadline: float = DEFAULT_OVERALL_DEADLINE,
    record_provider_failure: Callable[[str, str, str], Any] | None = None,
) -> Any:
    """ينفّذ مع مهلة مزود + إعادة اتصال محدودة + deadline إجمالي.

    - كل انتهاء مهلة يلغي coroutine التنفيذ فعليًا (لا تنفيذ شبح).
    - فشل الاتصال يزيد provider_attempts فقط — لا يلمس عدّادات الجودة (V2-3).
    - تجاوز الـdeadline ⇒ DelegationDeadlineExceeded (المستدعي ينهي TIMED_OUT).
    """
    import time

    started = time.monotonic()
    attempts = 0
    last_error: Exception | None = None
    while True:
        elapsed = time.monotonic() - started
        remaining_overall = overall_deadline - elapsed
        if remaining_overall <= 0:
            raise DelegationDeadlineExceeded(
                f"overall delegation deadline ({overall_deadline:g}s) exceeded "
                f"after {attempts} provider attempt(s)"
            )
        timeout = min(provider_timeout_for(provider), remaining_overall)
        try:
            return await asyncio.wait_for(execute(), timeout=timeout)
        except asyncio.TimeoutError as exc:
            last_error = exc
            attempts += 1
            if record_provider_failure is not None and delegation_id:
                outcome = record_provider_failure(delegation_id, provider,
                                                  f"provider timeout #{attempts} ({timeout:g}s)")
                if asyncio.iscoroutine(outcome):
                    await outcome
            if attempts > MAX_PROVIDER_ATTEMPTS:
                raise DelegationDeadlineExceeded(
                    f"provider {provider or 'default'} timed out {attempts} time(s); "
                    f"no retry budget left"
                ) from exc
            backoff = PROVIDER_BACKOFF[min(attempts - 1, len(PROVIDER_BACKOFF) - 1)]
            if backoff >= remaining_overall:
                raise DelegationDeadlineExceeded(
                    f"overall delegation deadline would be exceeded by backoff"
                ) from exc
            logger.info("provider %s timeout #%s; retrying in %.0fs", provider, attempts, backoff)
            await asyncio.sleep(backoff)
        except Exception:
            # فشل فعلي من التنفيذ (ليس اتصالًا) — لا إعادة اتصال ولا عدّاد مزود
            raise


def retry_guard_note(revision_round: int) -> str:
    """ملاحظة إلزامية مع كل إعادة محاولة (منع تكرار الآثار الجانبية).

    تستخدمها جولات التصحيح في verification_tools وكل إعادة تنفيذ: المنفّذ
    يفحص ما أُنجز فعلًا من عمله السابق ولا يكرره.
    """
    return (
        f"إعادة محاولة #{revision_round}. افحص أولًا إن كان جزء من عملك السابق "
        f"أُنجز فعلًا (ملفات، قيود، رسائل مُرسلة) ولا تكرره؛ أكمل الفارق فقط."
    )


#: مهلة تشغيل المراجع داخل دورة التحقق (صمت التحقق ليس موافقة)
VERIFIER_TIMEOUT_SECONDS = 180.0
#: مهلة استدعاء مزود النموذج نفسه داخل verify/تنفيذ — أقصى انتظار لأي مسار
assert DEFAULT_OVERALL_DEADLINE > 0
