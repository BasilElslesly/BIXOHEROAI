"""Honest measurement of the unified memory fabric.

Every number printed here comes from the live database or a live call.
Run from the repository root:

    PYTHONPATH=$PWD/core/agent-orchestrator:$PWD \
      core/agent-orchestrator/venv/bin/python scripts/measure_memory_fabric.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

DB = os.environ.get(
    "BIXO_DATABASE_URL", "postgresql:///bixoheroai_orchestrator?user=basil"
)

RESULTS: dict[str, object] = {}


async def db_counts() -> dict[str, int]:
    import psycopg

    queries = {
        "items": "SELECT count(*) FROM bixo_memory_items",
        "valid": "SELECT count(*) FROM bixo_memory_items WHERE validity IN ('valid','disputed','pending_review')",
        "superseded": "SELECT count(*) FROM bixo_memory_items WHERE validity = 'superseded'",
        "relations": "SELECT count(*) FROM bixo_memory_relations",
        "relation_kinds": "SELECT count(DISTINCT relation) FROM bixo_memory_relations",
        "conflicts": "SELECT count(*) FROM bixo_memory_conflicts",
        "conflicts_open": "SELECT count(*) FROM bixo_memory_conflicts WHERE status <> 'resolved'",
        "conflicts_resolved": "SELECT count(*) FROM bixo_memory_conflicts WHERE status = 'resolved'",
        "tasks": "SELECT count(*) FROM bixo_memory_tasks",
        "projects": "SELECT count(DISTINCT project) FROM bixo_memory_items WHERE project <> ''",
        "duplicates_valid": (
            "SELECT count(*) FROM (SELECT topic_key, claim_signature FROM bixo_memory_items"
            " WHERE validity IN ('valid','disputed','pending_review') GROUP BY 1,2"
            " HAVING count(*) > 1) d"
        ),
    }
    out: dict[str, int] = {}
    async with await psycopg.AsyncConnection.connect(DB) as conn, conn.cursor() as cur:
        for key, sql in queries.items():
            await cur.execute(sql)
            out[key] = int((await cur.fetchone())[0])
    return out


async def measure_linking() -> dict[str, object]:
    """Write two related items and see whether the fabric links them."""
    from shared.memory.store import write_item
    from shared.memory.linking import expand_related
    from shared.memory.recall import recall_context

    stamp = f"measure-{os.getpid()}-{int(time.time())}"
    project = f"measure_link_{os.getpid()}"
    a = await write_item(
        DB,
        memory_type="semantic",
        content=f"قياس: SaxGDP {stamp}",
        topic=f"{project}:topic",
        title="قياس الروابط",
        project=project,
        domain="measurement",
        confidence="provisional",
        source_ref="measure:a",
        embed=False,
    )
    b = await write_item(
        DB,
        memory_type="semantic",
        content=f"قياس: قراءة ثانية لنفس الموضوع {stamp}",
        topic=f"{project}:topic",
        title="قياس الروابط ٢",
        project=project,
        domain="measurement",
        confidence="provisional",
        source_ref="measure:b",
        embed=False,
    )
    linked = await expand_related(DB, [int(a["id"])], limit=10)
    pack = await recall_context(DB, f"قياس الروابط {stamp}", project_hint=project)
    return {
        "item_a": int(a["id"]),
        "item_b": int(b["id"]),
        "linked_count": len(linked),
        "link_relations": sorted({item["relation"] for item in linked}),
        "recall_linked_context": len(pack.get("step_6_linked_context") or []),
    }


async def measure_precision(samples: int = 12) -> dict[str, object]:
    """Does the top of the recall stack contain the right item?

    The probe uses real stored items: it asks with a phrase taken from the
    item itself and checks whether that item comes back within the first
    results of the unified memory search.
    """
    import psycopg

    async with await psycopg.AsyncConnection.connect(DB) as conn, conn.cursor() as cur:
        # A spread across the whole table (not only the newest rows), so the
        # probe is not dominated by whatever the live feed just wrote.
        await cur.execute(
            """SELECT id, content, project FROM bixo_memory_items
                WHERE validity = 'valid' AND memory_type = 'semantic'
                  AND length(content) > 80
                ORDER BY md5(id::text || 'seed') LIMIT %s""",
            (samples * 3,),
        )
        rows = await cur.fetchall()
    if not rows:
        return {"samples": 0, "note": "no valid semantic items"}

    from shared.memory.recall import recall_context

    hits = 0
    top_hits = 0
    checked = 0
    details = []
    for item_id, content, project in rows[: samples * 3]:
        words = [w for w in content.split() if len(w) > 4][:6]
        if len(words) < 3:
            continue
        checked += 1
        query = " ".join(words[:5])
        pack = await recall_context(DB, query, project_hint=project or "")
        found = False
        in_top = False
        for section in (
            "step_3_episodes",
            "step_4_lessons",
            "step_4_errors",
            "step_4_facts",
            "step_5_working_context",
            "step_6_linked_context",
        ):
            entries = pack.get(section) or []
            for index, entry in enumerate(entries):
                if int(entry.get("id") or 0) == int(item_id):
                    found = True
                    if index < 5:
                        in_top = True
                    break
            if found:
                break
        hits += 1 if found else 0
        top_hits += 1 if in_top else 0
        details.append({"id": int(item_id), "found": found, "top5": in_top})
        if checked >= samples:
            break
    return {
        "samples": checked,
        "found": hits,
        "found_in_top5": top_hits,
        "precision_anywhere": round(hits / checked, 3) if checked else None,
        "precision_top5": round(top_hits / checked, 3) if checked else None,
        "note": "the item is searched with a phrase taken from its own text (optimistic probe)",
    }


async def measure_project_context(project: str = "") -> dict[str, object]:
    """Is the context of a finished project still retrievable?"""
    import psycopg
    from shared.memory.recall import recall_context

    async with await psycopg.AsyncConnection.connect(DB) as conn, conn.cursor() as cur:
        if not project:
            await cur.execute(
                """SELECT project, count(*) AS c FROM bixo_memory_items
                    WHERE project <> '' AND validity IN ('valid','disputed','pending_review')
                    GROUP BY project ORDER BY c DESC LIMIT 1"""
            )
            row = await cur.fetchone()
        else:
            await cur.execute(
                """SELECT project, count(*) AS c FROM bixo_memory_items
                    WHERE project = %s AND validity IN ('valid','disputed','pending_review')
                    GROUP BY project LIMIT 1""",
                (project,),
            )
            row = await cur.fetchone()
        if row is None:
            return {"note": "no project memory"}
        name, count = str(row[0]), int(row[1])
        await cur.execute(
            """SELECT memory_type, count(*) FROM bixo_memory_items
                WHERE project = %s AND validity IN ('valid','disputed','pending_review')
                GROUP BY memory_type""",
            (name,),
        )
        by_type = {str(r[0]): int(r[1]) for r in await cur.fetchall()}
    pack = await recall_context(DB, f"سياق المشروع {name}", project_hint=name)
    return {
        "project": name,
        "valid_items": count,
        "by_type": by_type,
        "recall_count": {
            "episodes": len(pack.get("step_3_episodes") or []),
            "lessons": len(pack.get("step_4_lessons") or []),
            "errors": len(pack.get("step_4_errors") or []),
            "facts": len(pack.get("step_4_facts") or []),
            "working": len(pack.get("step_5_working_context") or []),
            "linked": len(pack.get("step_6_linked_context") or []),
        },
    }


async def measure_latency() -> dict[str, float]:
    from shared.memory.recall import recall_context

    started = time.monotonic()
    await recall_context(DB, "قياس زمن الاسترجاع", project_hint="")
    recall_ms = (time.monotonic() - started) * 1000

    from shared.memory.store import write_item

    started = time.monotonic()
    await write_item(
        DB,
        memory_type="working",
        content=f"قياس زمن الكتابة {os.getpid()}",
        topic=f"measure-latency-{os.getpid()}",
        project=f"measure_latency_{os.getpid()}",
        domain="measurement",
        confidence="unreviewed",
        source_ref="measure:latency",
        embed=False,
    )
    write_ms = (time.monotonic() - started) * 1000
    return {"recall_ms": round(recall_ms, 1), "write_ms": round(write_ms, 1)}


async def main() -> int:
    started = time.monotonic()
    print("=== unified memory measurement ===")
    counts = await db_counts()
    RESULTS["counts"] = counts
    for key, value in counts.items():
        print(f"  {key}: {value}")

    print("--- linking ---")
    linking = await measure_linking()
    RESULTS["linking"] = linking
    print("  " + json.dumps(linking, ensure_ascii=False))

    print("--- retrieval precision ---")
    precision = await measure_precision()
    RESULTS["precision"] = precision
    print("  " + json.dumps(precision, ensure_ascii=False))

    print("--- project context retention ---")
    project_ctx = await measure_project_context()
    RESULTS["project_context"] = project_ctx
    print("  " + json.dumps(project_ctx, ensure_ascii=False))

    print("--- latency ---")
    latency = await measure_latency()
    RESULTS["latency"] = latency
    print("  " + json.dumps(latency, ensure_ascii=False))

    RESULTS["seconds"] = round(time.monotonic() - started, 2)
    out_dir = os.path.join(os.path.dirname(__file__), "..", "docs", "status")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "memory_fabric_measurement.json")
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(RESULTS, handle, ensure_ascii=False, indent=2)
    print(f"report: {os.path.abspath(out_path)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
