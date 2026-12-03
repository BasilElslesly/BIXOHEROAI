"""أدوات دورة تعديل النظام، موزّعة بما يوافق دور كل وكيل.

لا وكيل يحصل على أداة ليست في دوره:
- NIRO: يقترح التعديل، يطلب بحثًا من SIRA، ويغلق بالتحقق.
- VIRA: الحكم الأمني فقط.
- BASILLIO: أمر التنفيذ فقط بعد موافقة VIRA.
- BIXO: إعلان التنفيذ بدليل.
- الجميع: قراءة الحالة.
"""
from __future__ import annotations

import json

from app import change_review as cr

REQUEST_SIRA_TOOL = "request_sira_research"


def _json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


async def request_sira_research(topic: str, reason: str = "") -> str:
    """يطلب من SIRA بحثًا دوريًا في تطويرات/ثغرات/أدوات جديدة تخدم النظام."""
    topic_text = str(topic or "").strip()[:240]
    if len(topic_text) < 8:
        return _json({"status": "refused", "reason": "الموضوع مطلوب (8 أحرف على الأقل)."})
    from shared.sira.rag import record_task

    from app.config import Settings

    db = Settings().database_url or "postgresql:///bixoheroai_orchestrator?user=basil"
    detail = (
        f"طلب بحث من NIRO إلى SIRA\nالموضوع: {topic_text}\n"
        f"السبب: {str(reason or '').strip()[:800] or 'تحديث دوري لصالح المنظومة'}\n"
        "المطلوب: ملخص موثّق بمصادر رسمية، مع تقييم أثر أمني مبدئي، واقتراح تعديل واحد قابل للاختبار."
    )
    task_id = await record_task(
        db, title=f"[NIRO→SIRA] {topic_text}", detail=detail, source="niro",
        source_ref=f"niro:sira-research:{topic_text[:80]}", assigned_to="sira",
        metadata={"created_by": "niro", "status": "open", "kind": "research_request"},
    )
    return _json({"status": "queued", "task_id": task_id, "assigned_to": "sira"})


def register_change_review_tools(agent, agent_id: str) -> tuple[str, ...]:
    """يسجّل أدوات الدور المسموح فقط، ويعيد أسماءها."""
    who = str(agent_id or "").strip().lower()
    registered: list[str] = []

    def _add(name: str, description: str, fn, timeout: int = 30) -> None:
        agent.tool_plain(name=name, description=description, timeout=timeout, retries=0)(fn)
        registered.append(name)

    _add(
        "list_change_requests",
        "اعرض تعديلات النظام المقترحة وحالتها (مقترح/موافَق أمنيًا/موقوف/قيد التنفيذ/منفَّذ/متحقَّق).",
        lambda stage="", limit=20: _json(cr.list_changes(stage=stage, limit=limit)),
    )

    if who == cr.ROLE_PROPOSER:
        _add(
            "submit_change_request",
            "سجّل تعديلًا مقترحًا للنظام (بعد مراجعتك الشاملة) ليُمرَّر إلى BASILLIO ثم حكم VIRA الأمني. لا تنفيذ هنا.",
            lambda title, detail, risk="", evidence="": _json(
                cr.submit_change(title, detail, risk=risk, evidence=evidence, actor=cr.ROLE_PROPOSER)),
        )
        _add(
            "verify_change_result",
            "تحقق نهائي بعد تنفيذ BIXO: أكّد الإتمام بالدليل أو سجّل فشلًا لإعادة الدورة.",
            lambda change_id, ok, evidence: _json(
                cr.verify_result(change_id, ok, evidence, actor=cr.ROLE_VERIFIER)),
        )
        _add(
            REQUEST_SIRA_TOOL,
            "اطلب من SIRA بحثًا موثّقًا عن تطويرات أو إصلاح ثغرات أو أدوات جديدة تخدم النظام.",
            request_sira_research,
            120,
        )
        _add(
            "report_gap_finding",
            "أبلغ عن فجوة بدليل إلزامي: اسم الأداة التي أظهرتها، اقتباس من مخرجاتها، "
            "وموضع محدد (ملف/خدمة/مهمة/رابط). لا ينشئ طلب تعديل؛ يتحقق منه BASILLIO أولًا.",
            lambda title, description, evidence_source, evidence_quote, locator, risk="": _json(
                cr.report_gap(title, description, evidence_source, evidence_quote, locator,
                              risk=risk, actor=cr.ROLE_PROPOSER)),
        )

    if who == cr.ROLE_SECURITY:
        _add(
            "review_change_security",
            "حكم أمني على تعديل مقترح: approve أو block مع سبب موثّق. لا يمكن تجاوزه.",
            lambda change_id, verdict, reason: _json(
                cr.security_verdict(change_id, verdict, reason, actor=cr.ROLE_SECURITY)),
        )

    if who == cr.ROLE_SUPERVISOR:
        _add(
            "list_pending_gap_findings",
            "اعرض بلاغات الفجوات التي أرسلها NIRO وتنتظر تحققك قبل أي تسجيل.",
            lambda limit=20: _json(cr.pending_findings(limit)),
        )
        _add(
            "verify_and_register_gap",
            "تحقق من دليل بلاغ فجوة؛ إن كان كافيًا سجّل Change Request باسم NIRO (المكتشف) "
            "مع توضيح أن BASILLIO هو من سجّله، وبعد منع التكرار. لا تسجيل بلا دليل.",
            lambda finding_id: _json(cr.verify_and_register_gap(finding_id, actor=cr.ROLE_SUPERVISOR)),
        )
        _add(
            "order_change_execution",
            "أمر تنفيذ لـBIXO بعد موافقة VIRA حصرًا، مع نص الأمر وحدوده.",
            lambda change_id, order: _json(
                cr.order_execution(change_id, order, actor=cr.ROLE_SUPERVISOR)),
        )

    if who == cr.ROLE_EXECUTOR:
        _add(
            "mark_change_executed",
            "أعلن تنفيذ التعديل بدليل (مخرجات اختبار/git diff) بعد أمر BASILLIO.",
            lambda change_id, evidence: _json(
                cr.mark_executed(change_id, evidence, actor=cr.ROLE_EXECUTOR)),
        )

    return tuple(registered)
