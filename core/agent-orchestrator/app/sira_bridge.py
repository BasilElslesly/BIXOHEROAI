"""جسر تعليمات المالك إلى تعلّم SIRA.

المالك يتعلّم النظام عبر المحادثة (دروس محفوظة كمهارات مكتسبة). هذا الجسر يضمن
وصول تلك الدروس إلى قاعدة معرفة SIRA كي يستخدمها البحث والتلخيص لاحقًا، بدل أن
تبقى حبيسة ملفات الوكيل.

السياسة محفوظة: `learn_document` تُنشئ مطالبة مراجعة للمالك (`pending_review`)،
ولا تُفتح المعرفة للاسترجاع إلا بعد تأكيده — فلا يتحول كلام إلى «حقيقة» تلقائيًا.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger("bixo.sira_bridge")

LESSONS_ROOT = Path(os.getenv("BIXO_LESSONS_ROOT", "/home/basil/BIXOHEROAI/data/skills/learned"))


def _database_url() -> str:
    return (
        os.getenv("BIXOHEROAI_DATABASE_URL")
        or os.getenv("DATABASE_URL")
        or "postgresql:///bixoheroai_orchestrator?user=basil"
    )


async def _ingest(agent_id: str, name: str, content: str, evidence: str = "") -> dict[str, Any]:
    from shared.sira import rag

    return await rag.learn_document(
        _database_url(),
        title=f"[تعليم مالك] {agent_id}/{name}",
        text=content,
        url=f"bixo://lessons/{agent_id}/{name}",
        category="owner_lessons",
        source_kind="owner_lesson",
        language="ar",
        metadata={
            "origin": "owner_teaching",
            "agent": agent_id,
            "lesson": name,
            "evidence": (evidence or "")[:800],
            "review_required": True,
        },
    )


def schedule_lesson_ingest(agent_id: str, name: str, content: str, evidence: str = "") -> None:
    """يحاول نقل الدرس إلى SIRA بلا إسقاط عملية الوكيل إن فشل الاتصال."""
    async def _run() -> None:
        try:
            stored = await _ingest(agent_id, name, content, evidence)
            logger.info("sira lesson ingested agent=%s lesson=%s chunks=%s", agent_id, name, stored.get("chunks"))
        except Exception as exc:  # noqa: BLE001 - الجسر لا يُسقط الحفظ المحلي
            logger.warning("sira lesson ingest skipped (%s)", type(exc).__name__)

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        try:
            asyncio.run(_run())
        except Exception as exc:  # noqa: BLE001
            logger.warning("sira lesson ingest failed (%s)", type(exc).__name__)
        return
    loop.create_task(_run(), name=f"sira-lesson-{agent_id}-{name}"[:60])


def _lesson_files(agent_id: str | None = None) -> list[Path]:
    root = LESSONS_ROOT / agent_id if agent_id else LESSONS_ROOT
    return sorted(root.glob("*/**/SKILL.md")) if agent_id else sorted(LESSONS_ROOT.glob("*/*/SKILL.md"))


def sync_lessons(agent_id: str | None = None, *, dry_run: bool = False) -> dict[str, Any]:
    """ينقل كل الدروس المحفوظة إلى SIRA (idempotent). تقرير واضح بما نجح وفشل."""
    files = _lesson_files(agent_id)
    report: dict[str, Any] = {"status": "ok", "dry_run": dry_run, "total": len(files),
                              "ingested": 0, "failed": 0, "items": []}
    for path in files:
        owner = path.parent.parent.name
        lesson = path.parent.name
        try:
            content = path.read_text(encoding="utf-8")
        except OSError:
            report["failed"] += 1
            continue
        if dry_run:
            report["items"].append({"agent": owner, "lesson": lesson, "status": "would_ingest"})
            continue
        try:
            stored = asyncio.run(_ingest(owner, lesson, content))
            report["ingested"] += 1
            report["items"].append({
                "agent": owner, "lesson": lesson, "status": "ingested",
                "chunks": stored.get("chunks"), "owner_decision": stored.get("owner_decision"),
            })
        except Exception as exc:  # noqa: BLE001
            report["failed"] += 1
            report["items"].append({"agent": owner, "lesson": lesson, "status": "failed",
                                    "reason": type(exc).__name__})
    report["status"] = "ok" if report["failed"] == 0 else "partial"
    return report


async def lesson_status(agent_id: str | None = None) -> dict[str, Any]:
    """حالة وصول الدروس إلى SIRA: عدد المستندات والمطالبات المعلّقة."""
    import psycopg

    url = _database_url()
    async with await psycopg.AsyncConnection.connect(url) as conn, conn.cursor() as cur:
        await cur.execute(
            "SELECT count(*) FROM sira_documents WHERE source_kind = 'owner_lesson'"
        )
        total = (await cur.fetchone())[0]
        await cur.execute(
            "SELECT count(*) FROM sira_documents WHERE source_kind = 'owner_lesson' "
            "AND coalesce(metadata->>'owner_decision','pending_review') = 'pending_review'"
        )
        pending = (await cur.fetchone())[0]
        await cur.execute(
            "SELECT title, fetched_at FROM sira_documents WHERE source_kind = 'owner_lesson' "
            "ORDER BY fetched_at DESC LIMIT 5"
        )
        recent = [{"title": row[0], "created_at": str(row[1])} for row in await cur.fetchall()]
    return {
        "status": "ok",
        "owner_lessons_in_sira": total,
        "pending_owner_review": pending,
        "recent": recent,
        "local_lesson_files": len(_lesson_files(agent_id)),
        "policy": "المعرفة لا تُسترجع حتى يؤكد المالك المطالبة (pending_review).",
    }


def registration(agent) -> tuple[str, ...]:
    def sync_my_lessons_to_sira(agent_id: str = "", dry_run: bool = False) -> str:
        """انقل دروس المالك المحفوظة إلى قاعدة معرفة SIRA (مطالبة مراجعة لكل درس)."""
        return json.dumps(sync_lessons(agent_id or None, dry_run=bool(dry_run)), ensure_ascii=False)

    def sira_lesson_status(agent_id: str = "") -> str:
        """اعرض عدد دروس المالك التي وصلت SIRA وكم منها ينتظر تأكيدك."""
        return json.dumps(asyncio.run(lesson_status(agent_id or None)), ensure_ascii=False)

    agent.tool_plain(name="sync_my_lessons_to_sira", description=sync_my_lessons_to_sira.__doc__,
                     timeout=181, retries=0)(sync_my_lessons_to_sira)
    agent.tool_plain(name="sira_lesson_status", description=sira_lesson_status.__doc__,
                     timeout=30, retries=0)(sira_lesson_status)
    return ("sync_my_lessons_to_sira", "sira_lesson_status")
