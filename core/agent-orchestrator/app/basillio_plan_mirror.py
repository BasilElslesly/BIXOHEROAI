"""مرآة FlowPlan لخطط BASILLIO (مرآة فقط — PostgreSQL مصدر الحقيقة).

دفعة واحدة بلا فشل قاطع: أي عطل في FlowPlan لا يوقف الخطة؛ يُسجَّل ويُعاد المحاولة لاحقًا.
معرّفات AC: §11-د خطوة 9 في وثيقة التصميم.
"""
from __future__ import annotations

import json
import logging
import re

from app import basillio_planner as planner

logger = logging.getLogger("bixoheroai.basillio.plan_mirror")

_PLAN_ID_RE = re.compile(r"plan_id=([0-9a-fA-F-]+)")
_CARD_ID_RE = re.compile(r"card_id=([^\s\u0600-\u06FF]+)")


async def mirror_plan_to_flowplan(plan_id: str, *, icon: str = "🗺️") -> dict:
    """يدفع الخطة للوحة FlowPlan كمرآة استعراضية. لا يعدل حالة PostgreSQL إطلاقًا."""
    state = await planner.plan_state(plan_id)
    if state.get("flowplan_plan_id"):
        return {"status": "already_mirrored", "flowplan_plan_id": state["flowplan_plan_id"]}

    from app.flowplan_bridge import create_flowplan_plan, add_flowplan_card

    title = str(state["title"])[:200]
    description = str(state.get("description") or state.get("title") or "")[:4000]
    try:
        created = await create_flowplan_plan(title, description, icon=icon)
    except Exception as exc:  # noqa: BLE001 - مرآة فقط: فشلها لا يفشل الخطة (AC16)
        logger.warning("mirror_plan_to_flowplan: إنشاء الخطة على FlowPlan فشل: %s", exc)
        return {"status": "flowplan_rejected", "detail": str(exc)[:300]}
    match = _PLAN_ID_RE.search(created)
    if not match:
        return {"status": "flowplan_rejected", "detail": created[:300]}

    flowplan_id = match.group(1)
    card_ids: dict[int, str] = {}
    # البطاقات تُضاف بالترتيب لأن FlowPlan يشترط اعتمادية على بطاقة موجودة مسبقًا
    deps_of: dict[int, list[str]] = {}
    for task in state["tasks"]:
        deps = []
        for dep in state["dependencies"]:
            if str(dep["task_id"]) == str(task["task_id"]):
                # نجد seq التبعية عبر tasks
                for t in state["tasks"]:
                    if str(t["task_id"]) == str(dep["depends_on"]) and int(t["seq"]) in card_ids:
                        deps.append(card_ids[int(t["seq"])])
        deps_of[int(task["seq"])] = deps
        try:
            added = await add_flowplan_card(
                flowplan_id,
                f"{task['seq']}. {task['title']}"[:200],
                f"[{task['agent_id']}/{task['status']}] {task.get('result_summary') or ''}"[:4000],
                card_type="research",
                dependencies=deps if deps else None,
            )
            card_match = _CARD_ID_RE.search(added)
            if card_match:
                card_ids[int(task["seq"])] = card_match.group(1)
        except Exception as exc:  # noqa: BLE001 - مرآة فقط
            logger.warning("mirror_plan_to_flowplan: بطاقة %s فشلت: %s", task["seq"], exc)
    return {"status": "mirrored", "flowplan_plan_id": flowplan_id,
            "cards": len(card_ids), "total_tasks": len(state["tasks"])}


def detail_from_state(state: dict) -> str:
    """سطر حالة موجز للبطاقة على اللوحة."""
    return json.dumps({"status": state["status"], "open": state["open_tasks"]},
                      ensure_ascii=False)
