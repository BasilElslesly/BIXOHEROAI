"""أدوات المجدول المتاحة للوكلاء: إنشاء وعرض وإلغاء الوظائف المجدولة.

الأمان:
- إنشاء وظيفة مجدولة **لا ينفّذ شيئًا الآن**؛ الموعد يُحفظ فقط.
- الوظائف تُنشأ معطّلة افتراضيًا، لأن الجدولة تعني تنفيذًا تلقائيًا لاحقًا. التفعيل
  الصريح يكون من المالك.
- الأدوات لا تملك أي صلاحية تنفيذ مستقلة: التنفيذ لاحقًا يمرّ عبر بوابة الموافقة نفسها.
"""

from __future__ import annotations

import logging
from typing import Any

from app.scheduler import (
    DEFAULT_TIMEZONE,
    JOB_STATUS_CANCELLED,
    KNOWN_AGENT_IDS,
    create_job,
    delete_job,
    ensure_schema,
    list_jobs,
)
from app.config import Settings

logger = logging.getLogger("bixo.scheduler_tools")

DEFAULT_DATABASE_URL = "postgresql:///bixoheroai_orchestrator?user=basil"


def _database_url() -> str:
    """يعيد عنوان قاعدة البيانات المعتمد في إعدادات المشروع."""
    return Settings().database_url or DEFAULT_DATABASE_URL


async def schedule_bixo_job(
    name: str,
    prompt: str,
    schedule: str,
    agent_id: str = "bixo",
    timezone: str = DEFAULT_TIMEZONE,
    enabled: bool = False,
) -> str:
    """يسجّل مهمة مجدولة جديدة لتنفَّذ لاحقًا في موعد محدَّد.

    الوصف: الجدولة هنا تخطيط فقط ولا تنفّذ المهمة فورًا. المهمة نفسها تُسلَّم لاحقًا
    إلى الوكيل المسؤول عبر بوابة الموافقة المعتمدة، تمامًا كأي مهمة أخرى.

    المعاملات:
        name: اسم مختصر للمهمة.
        prompt: نص المهمة بالعربية، وهو ما سيُنفَّذ عند حلول الموعد.
        schedule: زمن التنفيذ: تعبير cron خماسي الحقول، أو «once» للتنفيذ مرة واحدة،
            أو «interval:<عدد الدقائق>» للتكرار.
        agent_id: الوكيل المسؤول عن التنفيذ.
        timezone: التوقيت بنسخة IANA (الافتراضي Africa/Cairo).
        enabled: تفعيل المهمة فورًا. الافتراضي False (معطّلة) لأن الجدولة تنفيذ تلقائي.

    تعيد رسالة عربية توضح حالة التسجيل والموعد التالي.
    """
    if agent_id not in KNOWN_AGENT_IDS:
        return (
            "تعذّر إنشاء المهمة: الوكيل «"
            f"{agent_id}» غير معروف. الوكلاء المسموحون: "
            + "، ".join(KNOWN_AGENT_IDS)
        )
    database_url = _database_url()
    try:
        await ensure_schema(database_url)
        job = await create_job(
            database_url,
            name=name,
            prompt=prompt,
            schedule=schedule,
            agent_id=agent_id,
            timezone=timezone,
            enabled=bool(enabled),
        )
    except ValueError as exc:
        return f"تعذّر إنشاء المهمة المجدولة: {exc}"
    except Exception as exc:  # noqa: BLE001 - نُبلغ الوكيل بالخطأ دون إسقاطه
        logger.warning("فشل إنشاء مهمة مجدولة (%s)", type(exc).__name__)
        return f"تعذّر إنشاء المهمة المجدولة بسبب خطأ في قاعدة البيانات ({type(exc).__name__})."
    state = "مفعّلة" if job.enabled else "معطّلة (تحتاج تفعيلًا صريحًا)"
    next_at = job.next_run_at.isoformat() if job.next_run_at else "غير محدَّد"
    return (
        f"تم تسجيل المهمة المجدولة «{job.name}» بالمعرّف {job.id}. "
        f"الحالة: {state}. الوكيل المسؤول: {job.agent_id}. "
        f"التوقيت: {job.timezone}. الموعد التالي: {next_at}."
    )


async def list_bixo_scheduled_jobs() -> str:
    """يعرض قائمة المهام المجدولة مع موعد كل مهمة تالية.

    تعيد نصًا عربيًا مرتبًا، أو جملة واضحة إن لم توجد مهام مجدولة.
    """
    database_url = _database_url()
    try:
        await ensure_schema(database_url)
        jobs = await list_jobs(database_url)
    except Exception as exc:  # noqa: BLE001 - نُبلغ بالخطأ دون إسقاط الوكيل
        logger.warning("فشل عرض المهام المجدولة (%s)", type(exc).__name__)
        return f"تعذّر عرض المهام المجدولة بسبب خطأ في قاعدة البيانات ({type(exc).__name__})."
    if not jobs:
        return "لا توجد مهام مجدولة مسجَّلة حاليًا."
    lines = [f"عدد المهام المجدولة: {len(jobs)}"]
    for job in jobs:
        next_at = job.next_run_at.isoformat() if job.next_run_at else "غير محدَّد"
        state = "مفعّلة" if job.enabled else "معطّلة"
        lines.append(
            f"- {job.name} | المعرّف: {job.id} | الوكيل: {job.agent_id} | "
            f"الجدولة: {job.schedule} | التوقيت: {job.timezone} | "
            f"الحالة: {state} | الموعد التالي: {next_at}"
        )
    return "\n".join(lines)


async def cancel_bixo_job(job_id: str) -> str:
    """يلغي مهمة مجدولة إلغاءً ناعمًا (السجل يبقى للمراجعة ولا يُحذف).

    المعامل:
        job_id: معرّف المهمة كما يظهر في قائمة المهام المجدولة.

    تعيد رسالة عربية توضح نتيجة الإلغاء.
    """
    database_url = _database_url()
    try:
        await ensure_schema(database_url)
        cancelled = await delete_job(database_url, job_id)
    except Exception as exc:  # noqa: BLE001 - نُبلغ بالخطأ دون إسقاط الوكيل
        logger.warning("فشل إلغاء مهمة مجدولة (%s)", type(exc).__name__)
        return f"تعذّر إلغاء المهمة المجدولة بسبب خطأ في قاعدة البيانات ({type(exc).__name__})."
    if cancelled:
        return (
            f"أُلغيت المهمة المجدولة بالمعرّف {job_id} (إلغاء ناعم: السجل باقٍ للتدقيق "
            f"والحالة الآن {JOB_STATUS_CANCELLED})."
        )
    return f"لا توجد مهمة مجدولة نشطة بالمعرّف {job_id}."


def register_scheduler_tools(agent: Any) -> None:
    """يربط أدوات المجدول بالوكيل الممرَّر."""
    agent.tool_plain(
        name="schedule_bixo_job",
        description=(
            "يسجّل مهمة مجدولة لتنفَّذ لاحقًا: يقبل اسمًا ونص المهمة والجدولة "
            "(تعبير cron خماسي الحقول أو once أو interval:<دقائق>) والوكيل المسؤول والتوقيت. "
            "التسجيل تخطيط فقط ولا ينفّذ المهمة فورًا، والمهمة تُنشأ معطّلة افتراضيًا "
            "لأن الجدولة تنفيذ تلقائي يحتاج تفعيلًا صريحًا."
        ),
        timeout=30,
        retries=0,
    )(schedule_bixo_job)
    agent.tool_plain(
        name="list_bixo_scheduled_jobs",
        description="يعرض المهام المجدولة المسجَّلة مع الوكيل المسؤول ولكل مهمة موعدها التالي.",
        timeout=30,
        retries=0,
    )(list_bixo_scheduled_jobs)
    agent.tool_plain(
        name="cancel_bixo_job",
        description="يلغي مهمة مجدولة إلغاءً ناعمًا بمعرّفها؛ السجل يبقى للتدقيق ولا يُحذف.",
        timeout=30,
        retries=0,
    )(cancel_bixo_job)
