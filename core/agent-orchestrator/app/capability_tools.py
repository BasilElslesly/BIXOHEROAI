"""Adapter: register SIRA's executable capabilities on any agent.

The capabilities themselves live in ``shared/sira/capabilities.py`` (read-only,
deterministic, no model call). This adapter turns them into tools an agent can
call inside its own task, in every domain, with the skill that documents each
one mentioned in the tool description.

Two rules the design keeps:

* **Opening tools is not granting permissions.** Every capability here is
  read-only: it reads a source, a text, or a measurement. None of them can
  write to a database row, publish a claim, or act outside the workspace.
* **Writing into another agent's skills stays with SIRA's publisher.** An agent
  may *propose* a skill (``request_sira_skill``); only the publisher service
  validates, versions, backs up and writes it.
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

#: Capability name -> the skill whose procedure documents it. The mapping is
#: what keeps "learning" and "executable" together: when a skill is revised,
#: the tool it points at is the same one.
CAPABILITY_SKILLS = {
    "verify_official_source": "official-statement-verification",
    "crosscheck_market_quote": "market-claim-crosscheck",
    "compare_source_texts": "source-crosschecking-procedure",
    "check_research_circle_health": "source-crosschecking-procedure",
}


def _request_sira_skill(
    agent_id: str,
    topic: str,
    statement: str,
    target_agent: str = "",
    evidence_urls_json: str = "",
    publishers_json: str = "",
    confidence: str = "provisional",
    capability: str = "",
) -> Any:
    """Submit a skill proposal to SIRA's foundry.

    The write into a skill folder belongs to SIRA's publisher service. Any
    agent may *propose*; only the publisher may *write*. That is what keeps
    "open the tools" separate from "grant every permission".
    """
    import asyncio
    import json

    from shared.sira import skills as skill_foundry

    target = (target_agent or agent_id or "").strip()
    known = {"basillio", "bixo", "diva", "niro", "tiro", "sira", "wavica", "vira", "fino"}
    if target not in known:
        return {"error": f"الوكيل الهدف غير معروف: {target}"}
    try:
        evidence_urls = json.loads(evidence_urls_json) if evidence_urls_json else []
        publishers = json.loads(publishers_json) if publishers_json else []
    except Exception as exc:  # noqa: BLE001
        return {"error": f"JSON غير صالح: {type(exc).__name__}"}
    if not isinstance(evidence_urls, list) or not isinstance(publishers, list):
        return {"error": "evidence_urls_json وpublishers_json لازم يكونوا قوائم."}
    if str(confidence) not in {"verified", "provisional"}:
        return {"error": "الثقة لازم تكون verified أو provisional — غير ذلك يحتاج مراجعة المالك."}
    if not (topic or "").strip() or not (statement or "").strip():
        return {"error": "الموضوع والقاعدة المستخلصة مطلوبان."}

    from app.config import Settings

    database_url = Settings().database_url or "postgresql:///bixoheroai_orchestrator?user=basil"
    capability_name = (capability or "").strip() or skill_foundry.capability_for(topic)
    name = skill_foundry.slugify(capability_name, target)
    proposal_id = asyncio.run(
        skill_foundry.record_proposal(
            database_url,
            agent_id=target,
            name=name,
            title=skill_foundry.capability_title(capability_name),
            topic=topic,
            statement=statement,
            procedure=[],
            when_to_use=[],
            evidence_urls=[str(url) for url in evidence_urls],
            publishers=[str(publisher) for publisher in publishers],
            confidence=str(confidence),
            capability=capability_name,
            origin=f"sira_proposal_by_{agent_id or 'unknown'}",
            source_ref=f"proposal:{agent_id}",
        )
    )
    if not proposal_id:
        return {
            "status": "queued_duplicate",
            "detail": "يوجد مقترح قائم لنفس القدرة والوكيل؛ لم يتكرر.",
            "agent_id": target,
            "capability": capability_name,
        }
    return {
        "status": "queued",
        "proposal_id": proposal_id,
        "agent_id": target,
        "capability": capability_name,
        "detail": "سجّل المقترح؛ نشره يتكفّل به ناشر سيرا بعد التحقق.",
    }


def register_capability_tools(agent, agent_id: str = "") -> None:
    """Attach every executable capability to one agent.

    Idempotent on purpose: the same agent can reach this function through two
    wiring paths (for example the factory and the NIRO runtime), and a tool may
    only be registered once per agent.
    """
    if getattr(agent, "_sira_capabilities_registered", False):
        return
    try:
        from shared.sira.capabilities import CAPABILITIES
    except Exception:  # noqa: BLE001 - a missing capability layer must not break the agent
        logger.exception("Could not load SIRA capabilities")
        return
    setattr(agent, "_sira_capabilities_registered", True)

    for capability in CAPABILITIES:
        description = capability.description
        skill = CAPABILITY_SKILLS.get(capability.name, capability.skill)
        if skill:
            description += f" (المهارة المرجعية: {skill})"

        def _make(capability):
            def _call(*args: Any, **kwargs: Any) -> Any:
                try:
                    return capability.func(*args, **kwargs)
                except Exception as exc:  # noqa: BLE001 - tools report, they do not crash
                    return {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}

            return _call

        try:
            agent.tool_plain(
                name=capability.name,
                description=description,
                timeout=40,
                retries=0,
            )(_make(capability))
        except Exception:  # noqa: BLE001 - a name clash must not break the agent
            logger.exception("Could not register capability %s for %s", capability.name, agent_id)

    try:
        agent.tool_plain(
            name="request_sira_skill",
            description=(
                "اطلب من سيرا تحويل ما تعلّمته إلى مهارة جديدة لوكيل محدد: "
                "المهارة تشرح طريقة قابلة لإعادة الاستخدام، والنتيجة تُدرّج كمثال مطبق. "
                "أنت ترسل المقترح فقط؛ النشر والتحقق والإصدارات تتولّاها سيرا. "
                "استخدمها عندما تتعلّم إجراءً يتكرّر في عملك وينفع وكيلًا آخر."
            ),
            timeout=40,
            retries=0,
        )(
            lambda agent_id=agent_id, **kwargs: _request_sira_skill(agent_id, **kwargs)
        )
    except Exception:  # noqa: BLE001
        logger.exception("Could not register request_sira_skill for %s", agent_id)


def capability_catalog() -> list[dict[str, Any]]:
    """The catalogue every agent can be told about."""
    from shared.sira.capabilities import CAPABILITIES

    return [capability.as_dict() for capability in CAPABILITIES]
