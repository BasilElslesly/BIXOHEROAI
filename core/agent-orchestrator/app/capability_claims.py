"""سجل مطالب القدرات: بنود Hermes التي لم تُدمج بعد، ومقترح مالكها.

ملاحظة 2026-11-22: وكيل XIRA أُلغي بقرار المالك، والسجل صار بيانات
مملوكة لـBASILLIO تُقرأ في جرد القدرات (/v1/inventory/*) ولا تعمل ككيان وكيل.

كل بند له ترس (GEAR-xx) يربطه بخطة الدمج (docs/architecture/HERMES_GEARS_MERGE_PLAN_AR.md).
لكل بند قرار مالك صريح في الحقل `decision` (approve/reject مع الوكيل المفَوَّض إليه).
القرار يحدد الوجهة وليس الدمج: البند يظل `held` حتى يُدمج فعليًا ثم يُستَوطَن عبر
`settle_capability`. البند بلا وكيل مخصص يظهر بمالك `unassigned` ولا يُنفَّذ.
السجل بيانات لا كود، ويُقرأ من `config/capability_claims.json`.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_CATALOG_PATH = Path("/home/basil/BIXOHEROAI/core/agent-orchestrator/config/capability_claims.json")

#: الحالات المعتمدة لكل بند.
STATUSES = ("planned", "held", "ported", "rejected")

#: قرارات المالك المعتمدة لكل بند.
DECISION_VERDICTS = ("approve", "reject")

#: الوكلاء الذين يمكن أن يستلموا بندًا (بعد إلغاء وكيل XIRA).
SETTLE_TARGETS = ("bixo", "diva", "vira", "niro", "sira", "tiro", "fino", "wavica", "basillio")

_catalog_cache: dict[str, Any] | None = None


def catalog_path() -> Path:
    override = Path("/home/basil/BIXOHEROAI/core/agent-orchestrator/config/capability_claims.json")
    return override if override.is_file() else DEFAULT_CATALOG_PATH


def load_catalog(path: Path | None = None, *, refresh: bool = False) -> dict[str, Any]:
    """يحمّل سجل مطالب القدرات من القرص (مع تخزين مؤقت)."""
    global _catalog_cache
    if _catalog_cache is not None and not refresh and path is None:
        return _catalog_cache
    target = path or catalog_path()
    data = json.loads(target.read_text(encoding="utf-8"))
    if path is None:
        _catalog_cache = data
    return data


def all_items(path: Path | None = None) -> list[dict[str, Any]]:
    return list(load_catalog(path).get("items", []))


def items_for_gear(gear: str, path: Path | None = None) -> list[dict[str, Any]]:
    key = gear.strip().upper()
    return [item for item in all_items(path) if str(item.get("gear", "")).upper() == key]


def held_items(path: Path | None = None) -> list[dict[str, Any]]:
    """البنود التي لا يملكها وكيل حاليًا (بلا مالك)."""
    return [item for item in all_items(path) if item.get("status") == "held"]


def items_for_owner(owner: str, path: Path | None = None) -> list[dict[str, Any]]:
    key = owner.strip().lower()
    return [item for item in all_items(path) if str(item.get("planned_owner", "")).lower() == key]


def decision_of(item: dict[str, Any]) -> dict[str, Any]:
    """قرار المالك المسجَّل للبند، أو قاموس فارغ إن لم يُقرَّر بعد."""
    decision = item.get("decision")
    return dict(decision) if isinstance(decision, dict) else {}


def items_without_decision(path: Path | None = None) -> list[dict[str, Any]]:
    """البنود التي لم يصدر فيها قرار مالك بعد."""
    return [
        item
        for item in all_items(path)
        if str(item.get("planned_owner") or "unassigned") == "unassigned"
        if decision_of(item).get("verdict") not in DECISION_VERDICTS
    ]


def summary(path: Path | None = None) -> dict[str, Any]:
    """ملخص السجل: العدد لكل حالة ولكل مالك ولكل قرار."""
    items = all_items(path)
    by_status: dict[str, int] = {status: 0 for status in STATUSES}
    by_owner: dict[str, int] = {}
    by_verdict: dict[str, int] = {"approve": 0, "reject": 0, "undecided": 0}
    for item in items:
        status = str(item.get("status", "planned"))
        by_status[status] = by_status.get(status, 0) + 1
        owner = str(item.get("planned_owner", "unassigned"))
        by_owner[owner] = by_owner.get(owner, 0) + 1
        verdict = str(decision_of(item).get("verdict", ""))
        if verdict in DECISION_VERDICTS:
            by_verdict[verdict] += 1
        elif owner == "unassigned":
            by_verdict["undecided"] += 1
    return {
        "total": len(items),
        "by_status": by_status,
        "by_owner": dict(sorted(by_owner.items(), key=lambda kv: -kv[1])),
        "by_verdict": by_verdict,
        "held_count": by_status.get("held", 0),
        "undecided_count": len(items_without_decision(path)),
        "source": load_catalog(path).get("source", {}),
    }


def find_item(item_id: str, path: Path | None = None) -> dict[str, Any] | None:
    key = item_id.strip()
    for item in all_items(path):
        if item.get("id") == key or item.get("name") == key:
            return item
    return None


def search(query: str, path: Path | None = None) -> list[dict[str, Any]]:
    """بحث نصي بسيط في اسم البند وعنوانه وفئته."""
    needle = (query or "").strip().casefold()
    if not needle:
        return []
    hits: list[dict[str, Any]] = []
    for item in all_items(path):
        haystack = " ".join(
            str(item.get(field, "")) for field in ("id", "name", "title", "category", "note")
        ).casefold()
        if needle in haystack:
            hits.append(item)
    return hits


def _settle_markers(user_id: str = "basil") -> list[dict[str, Any]]:
    """يقرأ علامات الاستلام المحفوظة في Basil Memories."""
    try:
        from app.config import get_settings

        settings = get_settings()
        if not settings.database_url:
            return []
        import psycopg

        async def _read() -> list[dict[str, Any]]:
            async with (
                await psycopg.AsyncConnection.connect(settings.database_url) as conn,
                conn.cursor() as cur,
            ):
                await cur.execute(
                    """
                    SELECT title, content, metadata FROM bixo_memories
                    WHERE user_id = %s AND memory_type = 'knowledge'
                      AND metadata->>'component' IN ('capability_settlement', 'xira_settlement')
                    ORDER BY id DESC
                    """,
                    (user_id,),
                )
                rows = await cur.fetchall()
            out = []
            for title, content, metadata in rows:
                meta = dict(metadata or {})
                out.append(
                    {
                        "item_id": meta.get("item_id", title),
                        "owner": meta.get("owner_agent", ""),
                        "note": meta.get("note", ""),
                        "settled_at": meta.get("settled_at", ""),
                        "content": content,
                    }
                )
            return out

        import asyncio

        return asyncio.run(_read())
    except Exception as exc:  # noqa: BLE001 - السجل يعمل بلا قاعدة أيضًا
        logger.debug("Capability settlement markers unavailable: %s", type(exc).__name__)
        return []


def settlement_state(path: Path | None = None) -> dict[str, list[dict[str, Any]]]:
    """حالة الاستلام لكل بند من علامات Basil Memories."""
    state: dict[str, list[dict[str, Any]]] = {}
    for marker in _settle_markers():
        state.setdefault(str(marker.get("item_id")), []).append(marker)
    return state


def effective_status(item: dict[str, Any], state: dict[str, list[dict[str, Any]]]) -> str:
    """الحالة الفعلية للبند بعد كل تسويات الاستلام."""
    marks = state.get(str(item.get("id")), [])
    if not marks:
        return str(item.get("status", "planned"))
    latest = max(marks, key=lambda m: str(m.get("settled_at", "")))
    return "ported" if str(latest.get("owner") or "unassigned") != "unassigned" else "held"


# ---------------------------------------------------------------- الأدوات


async def list_capability_claims(
    owner: str = "", gear: str = "", status: str = "", query: str = ""
) -> dict[str, Any]:
    """اعرض سجل مطالب القدرات: ما الذي ينتظر مالكًا، وبأي ترس."""
    state = settlement_state()
    items = all_items()
    if owner:
        items = [i for i in items if str(i.get("planned_owner", "")).lower() == owner.strip().lower()]
    if gear:
        items = items_for_gear_from(items, gear)
    if status:
        items = [i for i in items if effective_status(i, state) == status.strip().lower()]
    if query:
        needle = query.strip().casefold()
        items = [
            i
            for i in items
            if needle
            in " ".join(
                str(i.get(f, "")) for f in ("id", "name", "title", "category", "note")
            ).casefold()
        ]
    return {
        "count": len(items),
        "items": [
            {**item, "status": effective_status(item, state)} for item in items[:200]
        ],
        "summary": summary(),
        "note": (
            "البند بلا مالك يظهر بحالة held حتى يستقر في وكيله. "
            "لكل بند حقل decision (approve/reject + target_owner) يحدد وجهته، "
            "والاستيطان يحدث فقط بعد الدمج الفعلي عبر settle_capability."
        ),
    }


def items_for_gear_from(items: list[dict[str, Any]], gear: str) -> list[dict[str, Any]]:
    key = gear.strip().upper()
    return [item for item in items if str(item.get("gear", "")).upper() == key]


async def settle_capability(item_id: str, owner_agent: str, note: str = "") -> dict[str, Any]:
    """سلّم بندًا إلى وكيله المسؤول، وسجّل ذلك في Basil Memories.

    التسجيل ذاكرة معرفة، فالتسليم قابل للتدقيق ولا يفقد الأثر.
    """
    agent = owner_agent.strip().lower()
    if agent not in SETTLE_TARGETS:
        return {"status": "invalid_owner", "allowed": list(SETTLE_TARGETS)}
    item = find_item(item_id)
    if item is None:
        return {"status": "not_found", "item_id": item_id}
    from datetime import UTC, datetime

    from app.config import get_settings

    settings = get_settings()
    if not settings.database_url:
        return {"status": "no_memory_store", "item_id": item.get("id")}
    from app.memory import save_memory

    metadata = {
        "component": "capability_settlement",
        "item_id": item.get("id"),
        "owner_agent": agent,
        "gear": item.get("gear"),
        "hermes_source": item.get("hermes_source"),
        "settled_at": datetime.now(UTC).isoformat(),
        "note": note[:500],
    }
    try:
        memory_id = await save_memory(
            settings,
            "basil",
            "knowledge",
            f"استلام قدرة: {item.get('name')}",
            f"سُلّم بند {item.get('id')} إلى الوكيل {agent}. الترس {item.get('gear')}. {note[:400]}",
            metadata,
        )
    except Exception as exc:  # noqa: BLE001 - لا يُفقد البند بسبب خطأ في الحفظ
        logger.warning("Capability settlement not persisted: %s", type(exc).__name__)
        return {"status": "not_persisted", "item_id": item.get("id"), "owner": agent}
    return {
        "status": "settled",
        "item_id": item.get("id"),
        "name": item.get("name"),
        "owner": agent,
        "gear": item.get("gear"),
        "memory_id": memory_id,
    }
