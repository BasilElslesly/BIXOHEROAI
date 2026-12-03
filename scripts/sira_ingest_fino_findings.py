"""ingest_fino_findings.py — ingestion of verified FINO reference findings.

Usage: python scripts/sira_ingest_fino_findings.py [dataset_basename]

Stores each finding in sira_findings (with evidence, sources and confidence) and
mirrors it into the shared owner memory (bixo_memories, component=sira) so other
agents can retrieve it through search_sira_knowledge.

Data source: shared/sira/reference_data/fino_findings.json (+ fino_ar.json for Arabic lines).
Idempotent: re-running supersedes the previous rows for the same topic_key.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shared.sira.knowledge import (  # noqa: E402
    ensure_schema,
    store_finding,
    store_in_bixo_memory,
)

DB = "postgresql:///bixoheroai_orchestrator?user=basil"
DATA_DIR = Path(__file__).resolve().parents[1] / "shared" / "sira" / "reference_data"
DATASET = sys.argv[1] if len(sys.argv) > 1 else "fino_findings"
PAYLOAD = Path(os.environ.get("SIRA_FINO_FINDINGS", DATA_DIR / f"{DATASET}.json"))
AR_NAME = DATASET.replace("findings", "ar")
if not AR_NAME.endswith(".json"):
    AR_NAME = f"{AR_NAME}.json"
AR_PAYLOAD = Path(os.environ.get("SIRA_FINO_FINDINGS_AR", DATA_DIR / AR_NAME))


async def main() -> int:
    data = json.loads(PAYLOAD.read_text(encoding="utf-8"))
    ar = json.loads(AR_PAYLOAD.read_text(encoding="utf-8"))
    await ensure_schema(DB)
    stored: list[tuple[int, str, str, str]] = []
    for item in data["findings"]:
        meta = dict(item.get("metadata") or {})
        meta["arabic_summary"] = ar.get(item["topic"], "")
        meta["topic"] = item["topic"]
        meta["assignee"] = data.get("assignee", "")
        meta["reference_bundle"] = data.get("topic", "")
        fid = await store_finding(
            DB,
            statement=item["statement"],
            domain=data.get("domain", "fino"),
            confidence=item["confidence"],
            evidence=item.get("evidence", []),
            source_urls=item.get("source_urls", []),
            publishers=item.get("publishers", []),
            topic=item["topic"],
            metadata=meta,
        )
        body = [item["statement"]]
        if meta.get("arabic_summary"):
            body.append(meta["arabic_summary"])
        if item.get("evidence"):
            body.append("Evidence: " + " | ".join(item["evidence"]))
        if item.get("source_urls"):
            body.append("Sources: " + " | ".join(item["source_urls"]))
        body.append(f"confidence={item['confidence']} topic={item['topic']}")
        mid = await store_in_bixo_memory(
            DB,
            title=f"[FINO] {item['topic']}",
            content="\n".join(body),
            source_label="sira_fino_reference",
            confidence=item["confidence"],
            source_url=(item.get("source_urls") or [""])[0],
            source_id=str(fid),
            extra_metadata={
                "topic": item["topic"],
                "assignee": data.get("assignee", ""),
                "domain": data.get("domain", "fino"),
                "arabic_summary": meta.get("arabic_summary", ""),
            },
        )
        stored.append((fid, item["topic"], item["confidence"], str(mid)))
        print(f"finding_id={fid} memory_id={mid} confidence={item['confidence']} topic={item['topic']}")
    report = Path("/tmp") / f"{AR_NAME.replace('.json', '')}_stored.json"
    report.write_text(json.dumps(stored, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"stored={len(stored)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
