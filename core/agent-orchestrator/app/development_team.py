"""Coordinated development workflow using BIXO's existing specialist agents.

The central orchestrator remains the owner of the request. Project management
plans, research verifies external/local technical context, and coding performs
the only source mutations through BIXO's guarded patch tools.
"""

from __future__ import annotations

import inspect
import logging

from app.schemas import AgentOutput

logger = logging.getLogger(__name__)
MAX_SECTION_CHARS = 6000
MAX_IMPLEMENTATION_ATTEMPTS = 3
RETRY_MARKER = "[[BIXO_STATUS: RETRY]]"
DONE_MARKER = "[[BIXO_STATUS: DONE]]"
BLOCKED_MARKER = "[[BIXO_STATUS: BLOCKED]]"
REVIEW_APPROVED_MARKER = "[[BIXO_REVIEW: APPROVED]]"
REVIEW_CHANGES_MARKER = "[[BIXO_REVIEW: CHANGES]]"


def _supports_kwarg(func, name: str) -> bool:
    try:
        params = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind is p.VAR_KEYWORD for p in params.values())


_RISK_TERMS = (
    "security", "secure", "auth", "password", "token", "permission", "ssrf", "vulnerability",
    "secret", "credential", "أمن", "تأمين", "صلاحيات", "ثغرة", "سر", "مفتاح",
    "delete", "drop", "truncate", "migration", "deploy", "production", "احذف", "امسح",
    "قاعدة البيانات", "نشر", "إنتاج", "هجرة", "ترحيل", "rollback", "استرجاع",
    ".env", "git ", "id_rsa", "/etc/", "bixoheroai_", "systemd",
    # Arabic synonyms matter: the owner writes in Arabic, and "المصادقة" is the
    # word that must never be treated as a routine edit.
    "مصادقة", "كلمة المرور", "كلمات المرور", "تشفير", "أسرار", "توكين", "رمز الدخول",
    "حذف", "إزالة نهائية", "بيانات العملاء", "ترحيل", "نسخ احتياطي", "استعادة",
    "sudo", "chmod", "rm -rf", "priv", "root",
)


def is_low_risk_routine_task(message: str) -> bool:
    """True for small, self-contained implementation work with no risk signal.

    The project rule is that routine source edits do not need repeated approval.
    The pre-execution architectural gate therefore only runs for risky or
    ambiguous work; the independent post-execution review with real tool evidence
    still runs for every task, so nothing is shipped unreviewed.
    """
    normalized = message.casefold()
    if any(term in normalized for term in _RISK_TERMS):
        return False
    if len(message) > 600:
        return False
    return any(
        marker in normalized
        for marker in ("دالة", "function", "اكتب ملف", "اختبار", "test", "سكريبت", "script", "وحدة")
    )


async def _support_run(
    factory,
    domain: str,
    prompt: str,
    memory_context: str,
    assistant: str,
    allow_cloud_memory: bool,
) -> AgentOutput:
    kwargs = {
        "assistant": assistant,
        "allow_cloud_memory": allow_cloud_memory,
    }
    # Only the real factory accepts the budget override; test doubles and older
    # callables keep working unchanged.
    if _supports_kwarg(factory.run, "max_tokens_override"):
        kwargs["max_tokens_override"] = getattr(factory.settings, "review_max_output_tokens", None)
    try:
        return await factory.run(domain, prompt, memory_context, **kwargs)
    except Exception as exc:
        logger.warning(
            "Development support agent failed for domain=%s (%s)",
            domain,
            type(exc).__name__,
        )
        return AgentOutput(
            answer=f"تعذر تشغيل دور {domain} في هذه المحاولة؛ استمر التنفيذ مع توضيح هذا النقص.",
            provider="development-workflow-fallback",
        )


async def run_development_team(
    factory,
    message: str,
    memory_context: str = "",
    assistant: str = "bixo",
    allow_cloud_memory: bool = False,
    user_id: str = "basil",
) -> AgentOutput:
    """Run PM -> research -> coding -> PM closeout; coding is the sole writer.

    ``user_id`` is accepted because callers (BASILLIO delegation, the graph) thread
    the owner identity through; rejecting it raised TypeError and broke every
    coding delegation from Telegram until it was noticed.
    """
    if assistant != "bixo":
        return await factory.run(
            "coding",
            message,
            memory_context,
            assistant=assistant,
            allow_cloud_memory=allow_cloud_memory,
        )

    pm_plan = await _support_run(
        factory,
        "project_management",
        (
            "أنت مدير مشروع BIXO. جهّز خطة تنفيذ للمهمة التالية دون تعديل أي ملف أو تشغيل أوامر. "
            "استخدم أدوات القراءة فقط عند الحاجة. أخرج: الهدف، النطاق، خطوات التنفيذ، معايير القبول، "
            "الاعتماديات، المخاطر، والاختبارات المطلوبة. لا تفترض حالة غير مثبتة.\n\n"
            f"طلب المالك:\n{message}"
        ),
        memory_context,
        assistant,
        allow_cloud_memory,
    )

    research = await _support_run(
        factory,
        "sira",
        (
            "أنت Research Agent لفريق تطوير BIXO. افحص تعليمات المشروع والملفات ذات الصلة بأدوات القراءة فقط. "
            "ابحث في المصادر الرسمية الحالية فقط عندما تتطلب المهمة إصدارًا أو API أو اعتمادًا خارجيًا. "
            "لا تعدّل ملفات ولا تشغّل أوامر. افصل الحقائق عن الافتراضات، واذكر الروابط والتواريخ والقيود. "
            "ممنوع إعادة صياغة خطة مدير المشروع؛ مخرجك حقائق فنية مستندة إلى ملفات أو مصادر فحصتها أنت فعليًا. "
            "إذا لم يحتج الطلب بحثًا خارجيًا، صرّح بذلك بدل اختراع بحث.\n\n"
            f"طلب المالك:\n{message}\n\n"
            f"خطة مدير المشروع:\n{pm_plan.answer[:MAX_SECTION_CHARS]}"
        ),
        memory_context,
        assistant,
        allow_cloud_memory,
    )

    routine = is_low_risk_routine_task(message)
    if routine:
        # Skip the paid pre-execution review for small safe work; the independent
        # post-execution review below still verifies the real diff and test output.
        logger.info("Routine low-risk task: pre-execution design gate skipped.")
        design_review = AgentOutput(
            answer=REVIEW_APPROVED_MARKER + "\nمهمة روتينية منخفضة الخطر: رُفع التصريح المسبق.",
            provider="routine-policy",
        )
    else:
        design_review = await _support_run(
            factory,
            "niro",
            (
            "أنت NIRO، المراجع المعماري المستقل قبل التنفيذ. افحص خطة BASILLIO وأدلة SIRA، "
            "راجع بنية النظام والاعتماديات وحدد تصميمًا قابلًا للتنفيذ ومخاطر التغيير ومعايير القبول. "
            "قراءة فقط: لا تعدّل ملفات ولا تنفذ أوامر. "
            "قاعدة الحكم: الموافقة هي الأصل. المهمة الروتينية الصغيرة (ملف واحد، دالة واحدة، "
            "اختبارات بسيطة) تُعتمد ما لم يوجد خطر حقيقي محدد. استخدم " + REVIEW_CHANGES_MARKER
            + " فقط عند أحد هذه الأسباب الملموسة: خطر أمني، تعامل مع أسرار، مسار محمي، بيانات أو "
            "هجرة مخطط، كسر توافق، فقدان بيانات، أو منطق خاطئ مثبت. التحسينات الاختيارية "
            "(توثيق إضافي، تحقق أنواع شامل، تجميل بنية) تُذكر كملاحظات ولا تُوقف التنفيذ.\n"
            "قاعدة إلزامية: السطر الأول من ردك هو الحكم وحده بلا أي كلمة قبله — "
            + REVIEW_APPROVED_MARKER + " إذا كان التصميم جاهزًا، أو " + REVIEW_CHANGES_MARKER
            + " إذا كان غير آمن أو ناقصًا؛ ثم اشرح الأسباب بعد سطر فارغ.\n\n"
            f"المهمة:\n{message}\n\nخطة التنفيذ:\n{pm_plan.answer[:3000]}\n\nأدلة SIRA:\n{research.answer[:3000]}"
            ), memory_context, assistant, allow_cloud_memory,
        )
    security_review = None
    security_terms = ("security", "secure", "auth", "password", "token", "permission", "ssrf", "vulnerability", "أمن", "تأمين", "تسجيل الدخول", "صلاحيات", "ثغرة")
    if any(term in message.casefold() for term in security_terms):
        security_review = await _support_run(
            factory, "vira",
            "أنت VIRA. نفّذ مراجعة أمنية قراءة فقط قبل التنفيذ، وحدد المخاطر واختبارات التحقق المطلوبة. "
            "لا تعدّل ملفات ولا تنفذ استغلالًا. إذا لم توجد أدلة كافية فصرّح بذلك.\n\n" + message,
            memory_context, assistant, allow_cloud_memory,
        )

    if not routine and REVIEW_APPROVED_MARKER not in design_review.answer:
        return AgentOutput(answer=(
            "[[BIXO_STATUS: BLOCKED]]\n"
            "توقفت قبل التنفيذ لأن مراجعة NIRO المعمارية لم تصدر موافقة صريحة.\n\n"
            f"خطة BASILLIO:\n{pm_plan.answer[:3000]}\n\nأدلة SIRA:\n{research.answer[:3000]}\n\n"
            f"مراجعة NIRO:\n{design_review.answer[:3000]}"
        ), provider="bixo-development-pipeline")
    if security_review and "[[VIRA_REVIEW: CLEAR]]" not in security_review.answer:
        return AgentOutput(answer=(
            "[[BIXO_STATUS: BLOCKED]]\n"
            "توقفت قبل التنفيذ لأن VIRA لم تصدر تصريحًا أمنيًا واضحًا.\n\n"
            f"مراجعة VIRA:\n{security_review.answer[:3000]}"
        ), provider="bixo-development-pipeline")

    coding_prompt = (
        "أنت Development Agent المنفّذ داخل فريق BIXO. BIXO هو العقل المركزي وصاحب القرار، وأنت الكاتب الوحيد "
        "لملفات المصدر في هذه المهمة. اقرأ AGENTS.md والبروتوكول الحالي وافحص الحالة الفعلية قبل التعديل. "
        "تحقق بنفسك من نتائج مدير المشروع والبحث ولا تتعامل معها كحقائق غير مثبتة. "
        "استخدم أدوات BIXO المقيدة فقط لتعديل المصدر وتشغيل الفحوص المسموح بها. "
        "إذا كان الطلب إنشاء برنامج أو مشروع جديد مستقل، فابنِه داخل مساحة المشاريع بأدوات "
        "create_project ثم write_project_file ثم install_project_dependencies ثم run_project_tests، "
        "ولا تعدّل شجرة مصدر BIXO في هذه الحالة. لا تعلن النجاح إلا بعد tests=PASSED أو exit=0 من الأداة. "
        "نفّذ أصغر تغيير صحيح. اتبع دورة تكيف إلزامية بحد أقصى 3 محاولات: بعد أي فشل افحص مخرجات الأداة والاختبار، حدد سبب الفشل أو الافتراض الخاطئ، غيّر الخطة تغييرًا جوهريًا بدل تكرار نفس الحل، ثم طبّق تصحيحًا محدودًا وأعد الاختبار. لا تنتقل لمحاولة جديدة دون دليل يفسر فشل السابقة، ولا تتجاوز حدود الصلاحيات. إذا فشلت 3 محاولات توقف وصنّف BLOCKED مع الأدلة والبدائل. راجع التغييرات، ولا تلمس الأسرار أو قواعد البيانات أو Git metadata "
        "أو خدمات النظام أو الملفات خارج مساحة المشروع. لا تدّعِ نجاحًا دون نتيجة أداة مؤكدة.\n\n"
        f"طلب المالك الأصلي:\n{message}\n\n"
        f"خطة مدير المشروع ومعايير القبول:\n{pm_plan.answer[:MAX_SECTION_CHARS]}\n\n"
        f"نتائج البحث والتحقق الفني من SIRA:\n{research.answer[:MAX_SECTION_CHARS]}\n\n"
        f"مراجعة NIRO المعمارية قبل التنفيذ:\n{design_review.answer[:MAX_SECTION_CHARS]}\n\n"
        f"مراجعة VIRA الأمنية (إن وجدت):\n{security_review.answer[:MAX_SECTION_CHARS] if security_review else 'غير مطلوبة حسب نطاق المهمة'}"
    )
    implementation = None
    attempt_reports: list[str] = []
    attempt_prompt = (
        coding_prompt
        + "\n\nبروتوكول المحاولات: بعد كل محاولة أخرج في آخر الرد علامة واحدة حرفيًا: "
        + DONE_MARKER + " عند نجاح جميع معايير القبول بأدلة، أو "
        + RETRY_MARKER + " إذا فشل التنفيذ/الاختبار ويمكن تغيير النهج، أو "
        + BLOCKED_MARKER + " إذا تعذر الاستمرار بأمان. اذكر الفشل والدليل والافتراض الخاطئ. "
        + "لا تستخدم RETRY لمجرد طلب تحسينات شكلية، ولا تستخدم DONE دون اختبار مؤكد."
    )
    for attempt in range(1, MAX_IMPLEMENTATION_ATTEMPTS + 1):
        current = await factory.run(
            "coding",
            attempt_prompt,
            memory_context,
            assistant=assistant,
            allow_cloud_memory=allow_cloud_memory,
        )
        implementation = current
        attempt_reports.append(f"Attempt {attempt}:\n{current.answer[:MAX_SECTION_CHARS]}")
        if RETRY_MARKER not in current.answer:
            break
        if attempt == MAX_IMPLEMENTATION_ATTEMPTS:
            break
        attempt_prompt = (
            coding_prompt
            + "\n\nالمحاولة السابقة فشلت. ممنوع تكرار النهج نفسه. حلّل التقرير التالي وحدد السبب الجذري، "
            + "ثم غيّر الخطة إلى بديل مختلف وقابل للتحقق، مع الحفاظ على التعديلات السابقة وعدم حذفها. "
            + "نفّذ أصغر تصحيح ثم أعد الاختبار. أخرج علامة حالة واحدة في النهاية: "
            + DONE_MARKER + " أو " + RETRY_MARKER + " أو " + BLOCKED_MARKER + ".\n\n"
            + "تقارير المحاولات السابقة:\n" + "\n\n".join(attempt_reports)
        )

    assert implementation is not None
    implementation = implementation.model_copy(update={
        "answer": "\n\n".join(attempt_reports)
    })

    review = await _support_run(
        factory,
        "niro",
        (
            "أنت Code Review Agent مستقل داخل فريق تطوير BIXO. دورك مراجعة فقط: لا تعدّل أي ملف ولا تشغّل أوامر. "
            "راجع تغييرات المنفّذ التالية بواسطة أدوات القراءة (git diff أو قراءة الملفات) وتحقق بنفسك. "
            "معايير المراجعة: صحة المنطق، أصغر تغيير مناسب، لا أسرار ولا مسارات محمية، اختبارات تغطي السلوك الجديد، "
            "والادعاءات مدعومة بنتائج أدوات فعلية لا ادعاءات غير مثبتة. "
            "الموافقة هي الأصل: إن نجحت الفحوص ولم يوجد خطر حقيقي أو خطأ منطقي مثبت فاعتمد، "
            "واذكر التحسينات المقترحة كملاحظات لا كأسباب رفض. "
            "قاعدة إلزامية: السطر الأول من ردك هو الحكم وحده — "
            + REVIEW_APPROVED_MARKER + " إذا كانت التغييرات سليمة، أو " + REVIEW_CHANGES_MARKER
            + " إذا وجدت مشكلة جوهرية؛ ثم قائمة أسباب محددة بعد سطر فارغ."
            " حكمك يجب أن يستند إلى ما قرأته فعليًا فقط.\n\n"
            f"طلب المالك:\n{message}\n\n"
            f"تقرير التنفيذ والفحوص:\n{implementation.answer[:MAX_SECTION_CHARS]}"
        ),
        memory_context,
        assistant,
        allow_cloud_memory,
    )
    review_approved = REVIEW_APPROVED_MARKER in review.answer

    if not review_approved and REVIEW_CHANGES_MARKER in review.answer:
        revision = await factory.run(
            "coding",
            (
                "أنت Development Agent المنفّذ. مراجع مستقل رفض التغيير بأسباب محددة. عالج ملاحظات المراجعة فقط "
                "بتصحيح محدود، ثم أعد الفحوص المسموح بها، ولا تغيّر نطاق المهمة. لا تدّعِ نجاحًا دون نتيجة أداة.\n\n"
                f"طلب المالك:\n{message}\n\n"
                f"تقرير التنفيذ السابق:\n{implementation.answer[:MAX_SECTION_CHARS]}\n\n"
                f"ملاحظات المراجعة:\n{review.answer[:MAX_SECTION_CHARS]}"
            ),
            memory_context,
            assistant=assistant,
            allow_cloud_memory=allow_cloud_memory,
        )
        implementation = revision.model_copy(update={"answer": implementation.answer + "\n\nRevision after review:\n" + revision.answer[:MAX_SECTION_CHARS]})
        recheck = await _support_run(
            factory,
            "niro",
            (
                "أنت Code Review Agent المستقل. هذه إعادة مراجعة بعد دورة تصحيح واحدة. لا تعدّل ملفات. "
                "تحقق بنفسك من معالجة الملاحظات السابقة؛ إن بقيت مشكلة جوهرية أخرج "
                + REVIEW_CHANGES_MARKER + " وإلا أخرج " + REVIEW_APPROVED_MARKER + ".\n\n"
                f"ملاحظات المراجعة الأولى:\n{review.answer[:3000]}\n\n"
                f"تقرير التصحيح:\n{revision.answer[:MAX_SECTION_CHARS]}"
            ),
            memory_context,
            assistant,
            allow_cloud_memory,
        )
        review = recheck.model_copy(update={"answer": review.answer + "\n\nإعادة مراجعة بعد التصحيح:\n" + recheck.answer[:3000]})

    pm_closeout = await _support_run(
        factory,
        "project_management",
        (
            "أنت مدير مشروع BIXO وتغلق المهمة بناءً على الأدلة التالية فقط. لا تعدّل ملفات، ولا ترد بمحادثة عامة أو تحية؛ "
            "مخرجك الوحيد تقرير إغلاق. "
            "صنّف الحالة DONE أو PARTIAL أو BLOCKED. لا تعتبر المهمة DONE إلا إذا تضمن تقرير المنفذ "
            "أسماء الملفات والفحوص الفعلية ونتائجها. اذكر معايير القبول المحققة وغير المحققة والخطوة التالية. "
            "لا تستنتج نجاح اختبار لم يذكره التقرير.\n\n"
            f"الطلب:\n{message}\n\n"
            f"خطة القبول:\n{pm_plan.answer[:3000]}\n\n"
            f"تقارير المحاولات:\n{implementation.answer[:MAX_SECTION_CHARS]}\n\n"
            f"حكم مراجع الكود المستقل:\n{review.answer[:3000]}"
        ),
        memory_context,
        assistant,
        allow_cloud_memory,
    )

    combined = (
        "## تخطيط مدير المشروع\n"
        f"{pm_plan.answer[:MAX_SECTION_CHARS]}\n\n"
        "## البحث الفني - SIRA\n"
        f"{research.answer[:MAX_SECTION_CHARS]}\n\n"
        "## مراجعة NIRO المعمارية قبل التنفيذ\n"
        f"{design_review.answer[:MAX_SECTION_CHARS]}\n\n"
        "## مراجعة VIRA الأمنية\n"
        f"{security_review.answer[:MAX_SECTION_CHARS] if security_review else 'غير مطلوبة'}\n\n"
        "## تنفيذ Development Agent\n"
        f"{implementation.answer[:MAX_SECTION_CHARS]}\n\n"
        "## مراجعة Code Review Agent المستقلة\n"
        f"{(review.answer[:MAX_SECTION_CHARS])}\n\n"
        "## إغلاق مدير المشروع\n"
        f"{pm_closeout.answer[:3000]}"
    )
    return implementation.model_copy(update={"answer": combined})
