"""The publisher side of SIRA's skill foundry (core layer).

``shared/sira/skills.py`` decides *what* should become a skill and records the
proposal. This module is the only place that writes it, because writing a
skill means calling the platform's validated store:

* ``app.skill_learning.create_learned_skill`` / ``patch_learned_skill``
  validate the format, reject secrets and permanent negative claims, keep
  versions and backups, and append to the skill ledger.

It runs as its own small continuous service so the system keeps improving
without anyone asking for it: proposals are picked up, published, and the
result is written back to the proposal queue and to the unified memory.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import signal
from typing import Any

from app.config import Settings
from app.skill_learning import create_learned_skill, patch_learned_skill

from shared.sira import skills as skill_foundry

LOG = logging.getLogger("sira.skill_publisher")

DEFAULT_DATABASE_URL = "postgresql:///bixoheroai_orchestrator?user=basil"

#: Only corroborated findings may become skills on their own.
PUBLISHABLE_CONFIDENCE = {"verified", "provisional"}

#: Keep the registry clean: a few skills per cycle, not dozens.
MAX_PUBLISH_PER_CYCLE = 2


def _writer(agent_id: str, name: str, content: str, *, evidence: str = "", origin: str = "sira_research", artifacts: dict | None = None, action: str = "create") -> dict[str, Any]:
    if action == "patch":
        return patch_learned_skill(agent_id, name, content, evidence=evidence, origin=origin, artifacts=artifacts)
    return create_learned_skill(agent_id, name, content, evidence=evidence, origin=origin, artifacts=artifacts)


def _procedure_for(proposal: dict[str, Any]) -> list[str]:
    """The method the skill teaches, with the finding as its worked example.

    No model call: the same capability always yields the same procedure, so a
    revision becomes a version bump instead of a second competing skill.
    """
    capability = str(proposal.get("capability") or "")
    steps = skill_foundry.capability_procedures(capability) if capability else []
    if steps:
        return steps
    steps = [str(step) for step in (proposal.get("procedure") or []) if str(step).strip()]
    if steps:
        return steps
    topic = str(proposal.get("topic") or "").strip()
    statement = str(proposal.get("statement") or "").strip()
    evidence = [str(url) for url in (proposal.get("evidence_urls") or []) if url]
    publishers = [str(p) for p in (proposal.get("publishers") or []) if p]
    return [
        f"تحقق من وجود {topic} في المصدر الأساسي قبل الاعتماد عليه.",
        f"راجع الدليل: {evidence[0] if evidence else 'ابحث في سجل المصادر'}.",
        (
            f"قارن مع ناشرين مستقلين ({'، '.join(publishers[:3])}) قبل التعميم."
            if publishers
            else "ابحث عن مصدر مستقل ثانٍ قبل تعميم النتيجة."
        ),
    ] + (
        [f"سجّل الفارق بين ما ورد في المصدر وما هو قابل للتطبيق ({statement[:120]})."]
        if statement
        else []
    )


def _when_to_use_for(proposal: dict[str, Any]) -> list[str]:
    capability = str(proposal.get("capability") or "")
    lines = skill_foundry.capability_triggers(capability) if capability else []
    if lines:
        return lines
    lines = [str(line) for line in (proposal.get("when_to_use") or []) if str(line).strip()]
    if lines:
        return lines
    return [
        f"عندما يظهر موضوع «{proposal.get('topic') or 'غير محدد'}» في ملف عمل.",
        "عندما يحتاج قرار إلى مصدر أولي قابل للتحقق قبل التسليم.",
    ]


def _with_current_version(agent_id: str, name: str, content: str) -> str:
    """Carry the stored skill's version forward so each revision bumps it."""
    import re

    from app.skill_learning import read_learned_skill

    existing = read_learned_skill(agent_id, name) or ""
    match = re.search(r"^version:\s*(\d+)\.(\d+)\.(\d+)\s*$", existing, re.M)
    if not match:
        return content
    major, minor, patch = (int(match.group(index)) for index in (1, 2, 3))
    replacement = f"version: {major}.{minor}.{patch}"
    return re.sub(r"^version:\s*\d+\.\d+\.\d+\s*$", replacement, content, count=1, flags=re.M)


async def publish_pending(database_url: str, limit: int = MAX_PUBLISH_PER_CYCLE) -> dict[str, Any]:
    """Publish the pending proposals that pass the guardrails."""
    skill_foundry.set_skill_writer(_writer)
    proposals = await skill_foundry.list_pending_proposals(database_url, limit=limit * 3)
    published: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []

    for proposal in proposals:
        if len(published) >= limit:
            break
        action = "create"
        confidence = str(proposal.get("confidence") or "")
        if confidence not in PUBLISHABLE_CONFIDENCE:
            await skill_foundry.mark_proposal(
                database_url, int(proposal["id"]), "skipped",
                {"reason": f"confidence={confidence} — لا يُنشر تلقائيًا"},
            )
            skipped.append({"id": proposal["id"], "name": proposal["name"], "reason": "confidence"})
            continue
        built = skill_foundry.propose_skill(
            agent_id=str(proposal["agent_id"]),
            topic=str(proposal.get("topic") or proposal.get("name") or ""),
            statement=str(proposal.get("statement") or ""),
            procedure=_procedure_for(proposal),
            when_to_use=_when_to_use_for(proposal),
            evidence_urls=[str(url) for url in (proposal.get("evidence_urls") or [])],
            publishers=[str(p) for p in (proposal.get("publishers") or [])],
            confidence=confidence,
            origin=str(proposal.get("origin") or "sira_research"),
            title=skill_foundry.capability_title(str(proposal.get("capability") or "")),
            capability=str(proposal.get("capability") or ""),
        )
        try:
            result = await asyncio.to_thread(
                _writer,
                built.agent_id,
                built.name,
                _with_current_version(built.agent_id, built.name, built.content),
                evidence=built.evidence,
                origin=built.origin,
                artifacts=None,
                action=action,
            )
        except ValueError as exc:
            message = str(exc)
            if "موجودة بالفعل" in message or "غير موجودة" in message:
                # The method skill already exists: revise it instead of
                # adding a second copy of the same knowledge.
                try:
                    result = await asyncio.to_thread(
                        _writer,
                        built.agent_id,
                        built.name,
                        _with_current_version(built.agent_id, built.name, built.content),
                        evidence=built.evidence,
                        origin=built.origin,
                        artifacts=None,
                        action="patch",
                    )
                    action = "patch"
                except Exception as patch_exc:  # noqa: BLE001
                    await skill_foundry.mark_proposal(
                        database_url, int(proposal["id"]), "rejected", {"reason": str(patch_exc)}
                    )
                    failed.append({"id": proposal["id"], "name": built.name, "reason": str(patch_exc)[:160]})
                    continue
            else:
                await skill_foundry.mark_proposal(
                    database_url, int(proposal["id"]), "rejected", {"reason": message}
                )
                failed.append({"id": proposal["id"], "name": built.name, "reason": message[:160]})
                continue
        except Exception as exc:  # noqa: BLE001 - one failure must not stop the cycle
            LOG.exception("Could not publish skill %s", built.name)
            failed.append({"id": proposal["id"], "name": built.name, "reason": type(exc).__name__})
            continue

        await skill_foundry.mark_proposal(
            database_url, int(proposal["id"]), "published", result
        )
        await _record_publication(database_url, built, result, str(proposal.get("source_ref") or ""))
        await _remember_publication(database_url, built, result)
        published.append(
            {"id": proposal["id"], "agent": built.agent_id, "name": built.name,
             "action": action,
             "path": result.get("path"), "sha256": result.get("sha256")}
        )
    return {"published": published, "skipped": skipped, "failed": failed,
            "considered": len(proposals)}


async def _record_publication(
    database_url: str, built: Any, result: dict[str, Any], source_ref: str = ""
) -> None:
    """The audit trail of what was published and where."""

    import psycopg

    try:
        async with (
            await psycopg.AsyncConnection.connect(database_url) as conn,
            conn.cursor() as cur,
        ):
            await cur.execute(
                """INSERT INTO sira_skill_publications
                       (agent_id, name, path, sha256, action, evidence, source_ref)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (
                    built.agent_id,
                    built.name,
                    str(result.get("path") or ""),
                    str(result.get("sha256") or ""),
                    str(result.get("action") or "create"),
                    built.evidence,
                    source_ref,
                ),
            )
            await conn.commit()
    except Exception:  # noqa: BLE001 - السجل لا يوقف النشر
        LOG.exception("Could not record the publication")


async def _remember_publication(database_url: str, built: Any, result: dict[str, Any]) -> None:
    """The unified memory records that this agent now owns a new skill."""
    try:
        from shared.memory import write_item

        await write_item(
            database_url,
            memory_type="procedural",
            topic=f"skill:{built.agent_id}:{built.name}",
            domain=built.agent_id,
            content=(
                f"مهارة جديدة للوكيل {built.agent_id}: {built.name}. "
                f"الأصل: {built.evidence}"
            ),
            source_ref=f"skill:{result.get('sha256', '')}",
            tags=["skill", built.agent_id],
            confidence="verified",
        )
    except Exception:  # noqa: BLE001 - الذاكرة لا توقف النشر
        LOG.exception("Could not record the skill publication in memory")


async def serve(interval_minutes: int, limit: int) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    database_url = Settings().database_url or DEFAULT_DATABASE_URL
    while not stop.is_set():
        try:
            result = await publish_pending(database_url, limit=limit)
            LOG.info(
                "publish cycle: published=%d skipped=%d failed=%d considered=%d",
                len(result["published"]), len(result["skipped"]),
                len(result["failed"]), result.get("considered", 0),
            )
            for item in result["published"]:
                LOG.info("published %s for %s (%s)", item["name"], item["agent"], item.get("action"))
        except Exception:
            LOG.exception("skill publishing cycle failed; the service will retry")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_minutes * 60)
        except TimeoutError:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish SIRA's skill proposals for other agents")
    parser.add_argument("--interval-minutes", type=int, default=10)
    parser.add_argument("--limit", type=int, default=MAX_PUBLISH_PER_CYCLE)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.interval_minutes < 1:
        parser.error("--interval-minutes must be at least 1")
    logging.basicConfig(
        level="INFO", format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    if args.once:
        database_url = Settings().database_url or DEFAULT_DATABASE_URL
        result = asyncio.run(publish_pending(database_url, limit=args.limit))
        for item in result["published"]:
            LOG.info("published %s -> %s", item["name"], item["path"])
        for item in result["failed"]:
            LOG.warning("failed %s: %s", item["name"], item["reason"])
    else:
        asyncio.run(serve(args.interval_minutes, args.limit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
