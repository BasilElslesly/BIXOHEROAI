"""قاعدة معرفة SIRA على PostgreSQL/pgvector.

المبدأ: كل سجل معرفة يحمل (المصدر، رابط المصدر، وقت التحقق، درجة الثقة، وأدلة
التحقق). التصحيح لا يمحو السجل القديم بل يضع `superseded_by` عليه حتى يبقى
الأثر الرقابي (audit trail)، وللاسترجاع يُختار السجل الأحدث غير الملغى.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg


def _ensure_orchestrator_importable() -> None:
    """يجعل حزمة app (منسّق الوكلاء) قابلة للاستيراد من أي سياق تشغيل.

    بدونها يفشل حفظ المعرفة خارج systemd حيث لا يكون PYTHONPATH مضبوطًا.
    """
    if "app" in sys.modules:
        return
    project_root = Path(__file__).resolve().parents[2]
    orchestrator_root = project_root / "core" / "agent-orchestrator"
    if orchestrator_root.is_dir() and str(orchestrator_root) not in sys.path:
        sys.path.insert(0, str(orchestrator_root))

SIRA_USER_ID = "basil"
SIRA_MEMORY_TYPE = "knowledge"
# Diplomatic: degree of confidence that other agents can read back.
CONFIDENT_VERIFIED = "verified"
CONFIDENT_PROVISIONAL = "provisional"
CONFIDENT_UNREVIEWED = "unreviewed"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def normalize_text(text: str) -> str:
    """تطبيع النص العربي/اللاتيني للمطابقة: توحيد الألف والياء والتاء المربوطة
    وإزالة التعريف (ال) حتى يطابق الاستعلام العربي النص المخزن."""
    import re as _re

    t = str(text).casefold()
    t = _re.sub("[\u064b-\u0652\u0640]", "", t)
    t = _re.sub("[\u0623\u0625\u0622\u0671]", "\u0627", t)
    t = _re.sub("\u0649", "\u064a", t)
    t = _re.sub("\u0624", "\u0648", t)
    t = _re.sub("\u0626", "\u064a", t)
    t = _re.sub("\u0629", "\u0647", t)
    words = []
    for word in t.split():
        if word.startswith("\u0627\u0644") and len(word) > 4:
            word = word[2:]
        words.append(word)
    return " ".join(words)


def knowledge_key(topic: str, extra: str = "") -> str:
    digest = hashlib.sha256(f"{topic.strip().lower()}|{extra.strip().lower()}".encode("utf-8"))
    return digest.hexdigest()[:32]


async def ensure_schema(database_url: str) -> None:
    """ينشئ جداول SIRA إن لم تكن موجودة (idempotent)."""
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """
            CREATE TABLE IF NOT EXISTS sira_sources (
                id BIGSERIAL PRIMARY KEY,
                url TEXT UNIQUE,
                title TEXT,
                publisher TEXT,
                category TEXT,
                published_at TIMESTAMPTZ,
                collected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                content_hash TEXT
            )
            """
        )
        await cur.execute(
            """
            CREATE TABLE IF NOT EXISTS sira_findings (
                id BIGSERIAL PRIMARY KEY,
                topic_key TEXT,
                domain TEXT,
                statement TEXT NOT NULL,
                confidence TEXT NOT NULL,
                evidence JSONB NOT NULL DEFAULT '[]'::jsonb,
                source_urls JSONB NOT NULL DEFAULT '[]'::jsonb,
                publishers JSONB NOT NULL DEFAULT '[]'::jsonb,
                observed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                verified_at TIMESTAMPTZ,
                superseded_by INTEGER,
                status TEXT NOT NULL DEFAULT 'active',
                metadata JSONB NOT NULL DEFAULT '{}'::jsonb
            )
            """
        )
        await cur.execute(
            "CREATE INDEX IF NOT EXISTS sira_findings_topic_idx ON sira_findings (topic_key, status)"
        )
        # Legacy cross-publisher labels were not owner approval. Preserve but deactivate them.
        await cur.execute(
            """UPDATE sira_findings SET status='superseded',
               metadata=metadata || '{"legacy_not_owner_confirmed":true}'::jsonb
               WHERE status='active' AND COALESCE(metadata->>'owner_decision','') <> 'confirmed'
                 AND COALESCE(metadata->>'verification_status','') <> 'system_verified'"""
        )
        await cur.execute(
            "CREATE INDEX IF NOT EXISTS sira_findings_domain_idx ON sira_findings (domain, observed_at DESC)"
        )
        await cur.execute(
            """
            CREATE TABLE IF NOT EXISTS sira_claim_reviews (
                id BIGSERIAL PRIMARY KEY,
                topic_key TEXT NOT NULL,
                statement TEXT NOT NULL,
                domain TEXT NOT NULL DEFAULT 'general',
                status TEXT NOT NULL DEFAULT 'pending_decision'
                    CHECK (status IN ('pending_decision','confirmed','unverified','plausible')),
                evidence JSONB NOT NULL DEFAULT '[]'::jsonb,
                source_urls JSONB NOT NULL DEFAULT '[]'::jsonb,
                publishers JSONB NOT NULL DEFAULT '[]'::jsonb,
                metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                decided_at TIMESTAMPTZ,
                last_notified_at TIMESTAMPTZ,
                notification_attempts INTEGER NOT NULL DEFAULT 0,
                last_checked_at TIMESTAMPTZ,
                next_check_at TIMESTAMPTZ DEFAULT now() + interval '7 days',
                recheck_evidence JSONB NOT NULL DEFAULT '[]'::jsonb,
                recheck_result TEXT
            )
            """
        )
        await cur.execute("ALTER TABLE sira_claim_reviews ADD COLUMN IF NOT EXISTS last_notified_at TIMESTAMPTZ")
        await cur.execute("ALTER TABLE sira_claim_reviews ADD COLUMN IF NOT EXISTS notification_attempts INTEGER NOT NULL DEFAULT 0")
        await cur.execute("ALTER TABLE sira_claim_reviews ALTER COLUMN next_check_at DROP NOT NULL")
        await cur.execute("CREATE INDEX IF NOT EXISTS sira_claim_reviews_due_idx ON sira_claim_reviews(status,next_check_at)")
        await cur.execute("CREATE INDEX IF NOT EXISTS sira_claim_reviews_topic_idx ON sira_claim_reviews(topic_key,created_at DESC)")
        await cur.execute(
            """
            CREATE TABLE IF NOT EXISTS sira_baseline (
                domain TEXT PRIMARY KEY,
                count INTEGER NOT NULL DEFAULT 0,
                observed_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        await conn.commit()


async def store_sources(database_url: str, articles: list[dict[str, Any]]) -> int:
    """يحفظ المقالات المجمّعة كسجلات مصادر فريدة (idempotent بـ url)."""
    stored = 0
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        for article in articles:
            url = str(article.get("url") or "").strip()
            if not url:
                continue
            content_hash = hashlib.sha256(
                f"{article.get('title', '')}-{article.get('summary', '')[:200]}".encode("utf-8")
            ).hexdigest()
            await cur.execute(
                """
                INSERT INTO sira_sources (url, title, publisher, category, published_at, content_hash)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (url) DO UPDATE SET content_hash = EXCLUDED.content_hash
                """,
                (
                    url,
                    str(article.get("title") or "")[:500],
                    str(article.get("source") or "")[:200],
                    str(article.get("category") or "")[:100],
                    article.get("published_at"),
                    content_hash,
                ),
            )
            stored += 1
        await conn.commit()
    return stored


async def store_finding(
    database_url: str,
    *,
    statement: str,
    domain: str,
    confidence: str,
    evidence: list[str],
    source_urls: list[str],
    publishers: list[str],
    topic: str = "",
    metadata: dict[str, Any] | None = None,
) -> int:
    """يحفظ استنتاجًا واحدًا مع أدلته، ويُلغي السجلات القديمة لنفس الموضوع."""
    if not statement.strip():
        raise ValueError("SIRA finding statement cannot be empty.")
    topic_key = knowledge_key(topic or statement[:120])
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        # نفس الموضوع بنفس النص: لا سطر جديد. الدائرة تكرّر نفس الخبر كل
        # نفس الموضوع بنفس النص: لا سطر جديد. الدائرة تكرّر نفس الخبر كل جولة، وتخزين كل تكرار يجعل السجل ينمو بلا فائدة.
        await cur.execute(
            """
            SELECT id FROM sira_findings
             WHERE topic_key = %s AND statement = %s AND status = 'active'
             ORDER BY id DESC LIMIT 1
            """,
            (topic_key, statement.strip()),
        )
        existing = await cur.fetchone()
        if existing is not None:
            await conn.commit()
            return int(existing[0])
        await cur.execute(
            """
            INSERT INTO sira_findings
                (topic_key, domain, statement, confidence, evidence, source_urls, publishers, verified_at, metadata)
            VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s::jsonb)
            RETURNING id
            """,
            (
                topic_key,
                domain,
                statement.strip(),
                confidence,
                json.dumps(evidence, ensure_ascii=False),
                json.dumps(source_urls, ensure_ascii=False),
                json.dumps(publishers, ensure_ascii=False),
                _now() if confidence == CONFIDENT_VERIFIED else None,
                json.dumps(metadata or {}, ensure_ascii=False),
            ),
        )
        row = await cur.fetchone()
        finding_id = int(row[0])
        # التصحيح: الإصدارات القديمة تُبطل ولا تُحذف أبدًا.
        await cur.execute(
            """
            UPDATE sira_findings
               SET status = 'superseded', superseded_by = %s, metadata = metadata || %s::jsonb
             WHERE topic_key = %s AND id <> %s AND status = 'active'
               AND (%s = 'confirmed' OR COALESCE(metadata->>'owner_decision','') <> 'confirmed')
            """,
            (
                finding_id,
                json.dumps({"superseded_at": _now()}, ensure_ascii=False),
                topic_key,
                finding_id,
                str((metadata or {}).get("owner_decision") or ""),
            ),
        )
        await conn.commit()
    return finding_id


async def load_findings(
    database_url: str,
    *,
    domain: str | None = None,
    limit: int = 50,
    include_superseded: bool = False,
) -> list[dict[str, Any]]:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        clauses = []
        params: list[Any] = []
        if not include_superseded:
            clauses.append("status = 'active'")
        clauses.append("confidence = 'verified'")
        clauses.append("(metadata->>'owner_decision' = 'confirmed' OR metadata->>'verification_status' = 'system_verified')")
        if domain:
            clauses.append("domain = %s")
            params.append(domain)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(max(1, min(int(limit), 500)))
        await cur.execute(
            f"""
            SELECT id, topic_key, domain, statement, confidence, evidence, source_urls,
                   publishers, observed_at, verified_at, superseded_by, status, metadata
              FROM sira_findings{where}
             ORDER BY observed_at DESC
             LIMIT %s
            """,
            tuple(params),
        )
        rows = await cur.fetchall()
    return [
        {
            "id": int(row[0]),
            "topic_key": row[1],
            "domain": row[2],
            "statement": row[3],
            "confidence": row[4],
            "evidence": row[5],
            "source_urls": row[6],
            "publishers": row[7],
            "observed_at": row[8].isoformat() if row[8] else None,
            "verified_at": row[9].isoformat() if row[9] else None,
            "superseded_by": row[10],
            "status": row[11],
            "metadata": row[12],
        }
        for row in rows
    ]


async def record_baseline(database_url: str, distribution: dict[str, int]) -> None:
    """يخزّن خط الأساس اليومي لكل مجال لرصد الارتفاعات غير المعتادة."""
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        for domain, count in distribution.items():
            await cur.execute(
                """
                INSERT INTO sira_baseline (domain, count, observed_at)
                VALUES (%s, %s, now())
                ON CONFLICT (domain) DO UPDATE
                    SET count = sira_baseline.count / 2 + EXCLUDED.count / 2,
                        observed_at = EXCLUDED.observed_at
                """,
                (domain, int(count)),
            )
        await conn.commit()


async def load_baseline(database_url: str) -> dict[str, int]:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute("SELECT domain, count FROM sira_baseline")
        rows = await cur.fetchall()
    return {str(row[0]): int(row[1]) for row in rows}


async def store_in_bixo_memory(
    database_url: str,
    *,
    title: str,
    content: str,
    source_label: str,
    confidence: str,
    source_url: str = "",
    source_id: str = "",
    extra_metadata: dict[str, Any] | None = None,
) -> int | None:
    """Store SIRA research in the one owner memory through the canonical writer."""
    if not database_url:
        return None
    _ensure_orchestrator_importable()
    from app.config import Settings
    from app.memory import save_memory

    metadata = {
        "source": "sira",
        "source_agent": "sira",
        "source_label": source_label,
        "confidence": confidence,
        "recorded_at": _now(),
        "component": "sira",
        "domain": "research",
        "memory_scope": "basil_memories_shared_owner",
        "governed_by": "basillio",
    }
    if source_url:
        metadata["source_url"] = source_url
    if source_id:
        metadata["source_id"] = source_id
    metadata.update(extra_metadata or {})
    return await save_memory(
        Settings(database_url=database_url),
        "basil",
        "knowledge",
        title[:255],
        content,
        metadata,
    )



async def store_system_verified_claim(
    database_url: str, *, statement: str, domain: str, evidence: list[str],
    source_urls: list[str], publishers: list[str], metadata: dict[str, Any] | None = None,
) -> int:
    """Promote only strongly corroborated, primary-source-backed claims without owner review."""
    proof = dict(metadata or {})
    proof.update({"verification_status": "system_verified", "verification_method": "independent_publishers_plus_primary_source",
                  "system_verified_at": _now(), "owner_decision": None})
    finding_id = await store_finding(
        database_url, statement=statement, domain=domain, confidence=CONFIDENT_VERIFIED,
        evidence=evidence, source_urls=source_urls, publishers=publishers,
        topic=statement, metadata=proof,
    )
    source_lines = "\n".join(f"- {publisher}: {url}" for publisher, url in zip(publishers, source_urls))
    await store_in_bixo_memory(
        database_url, title=statement,
        content=f"{statement}\n\nمصادر التحقق المتقاطع الآلي:\n{source_lines}",
        source_label="SIRA system-verified multi-source fact", confidence="verified",
        source_url=source_urls[0] if source_urls else "",
        source_id=f"sira:system-verified:{finding_id}",
        extra_metadata={"verification_status":"system_verified", "finding_id":finding_id,
                        "source_urls":source_urls, "publishers":publishers, "domain":domain},
    )
    return finding_id


async def create_review_claim(
    database_url: str, *, statement: str, domain: str, evidence: list[str],
    source_urls: list[str], publishers: list[str], topic: str = "",
    metadata: dict[str, Any] | None = None,
) -> int | None:
    """Queue one source-backed claim for an explicit owner decision; never auto-promote."""
    statement = statement.strip()
    if not statement:
        return None
    key = knowledge_key(topic or statement)
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """SELECT id,status,source_urls,publishers,metadata FROM sira_claim_reviews
               WHERE topic_key=%s ORDER BY created_at DESC LIMIT 1""", (key,)
        )
        existing = await cur.fetchone()
        if existing and existing[1] == "confirmed":
            await conn.commit()
            return None
        if existing:
            claim_id = int(existing[0])
            old_urls = existing[2] if isinstance(existing[2], list) else []
            old_publishers = existing[3] if isinstance(existing[3], list) else []
            old_metadata = existing[4] if isinstance(existing[4], dict) else {}
            merged_urls = list(dict.fromkeys([*old_urls, *source_urls]))
            merged_publishers = list(dict.fromkeys([*old_publishers, *publishers]))
            merged_evidence = list(dict.fromkeys([
                *(old_metadata.get("evidence_items") or []), *evidence
            ]))
            incoming_metadata = dict(metadata or {})
            old_sources = old_metadata.get("sources") or []
            new_sources = incoming_metadata.get("sources") or []
            by_url = {str(item.get("url") or ""): item for item in old_sources if isinstance(item,dict)}
            for item in new_sources:
                if isinstance(item,dict):
                    by_url[str(item.get("url") or "")] = item
            incoming_metadata["sources"] = list(by_url.values())[:20]
            incoming_metadata["evidence_items"] = merged_evidence[:30]
            added_source = any(url not in old_urls for url in source_urls)
            if added_source and existing[1] in {"unverified", "plausible"}:
                incoming_metadata["new_evidence_available"] = True
            await cur.execute(
                """UPDATE sira_claim_reviews SET
                   evidence=%s::jsonb, source_urls=%s::jsonb, publishers=%s::jsonb,
                   metadata=metadata || %s::jsonb,
                   last_notified_at=CASE WHEN %s THEN NULL ELSE last_notified_at END
                   WHERE id=%s""",
                (json.dumps(merged_evidence,ensure_ascii=False),
                 json.dumps(merged_urls,ensure_ascii=False),
                 json.dumps(merged_publishers,ensure_ascii=False),
                 json.dumps(incoming_metadata,ensure_ascii=False), added_source, claim_id)
            )
            await conn.commit()
            return None
        else:
            await cur.execute(
                """INSERT INTO sira_claim_reviews
                   (topic_key,statement,domain,evidence,source_urls,publishers,metadata)
                   VALUES (%s,%s,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s::jsonb)
                   RETURNING id""",
                (key,statement,domain,json.dumps(evidence,ensure_ascii=False),
                 json.dumps(source_urls,ensure_ascii=False),json.dumps(publishers,ensure_ascii=False),
                 json.dumps(metadata or {},ensure_ascii=False))
            )
            claim_id=int((await cur.fetchone())[0])
        await conn.commit()
    return claim_id


async def decide_review_claim(database_url: str, claim_id: int, decision: str) -> dict[str, Any]:
    """Persist the owner's per-claim choice; only confirmed claims enter shared knowledge."""
    if decision not in {"confirmed","unverified","plausible"}:
        raise ValueError("Invalid SIRA claim decision.")
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """SELECT id,statement,domain,evidence,source_urls,publishers,metadata,status
               FROM sira_claim_reviews WHERE id=%s FOR UPDATE""", (claim_id,)
        )
        row=await cur.fetchone()
        if not row:
            raise LookupError("SIRA claim not found.")
        if row[7] == "confirmed":
            if decision != "confirmed":
                raise ValueError("A confirmed claim cannot be downgraded through this button; create a correction review.")
            await conn.commit()
            return {"id":claim_id,"status":"confirmed","already_confirmed":True}
        if decision == "confirmed":
            document_id = (row[6] or {}).get("document_id") if isinstance(row[6],dict) else None
            if document_id:
                await cur.execute("SELECT content_hash FROM sira_documents WHERE id=%s FOR UPDATE", (int(document_id),))
                document_row = await cur.fetchone()
                expected_hash = str((row[6] or {}).get("content_hash") or "")
                if not document_row or (expected_hash and str(document_row[0] or "") != expected_hash):
                    raise ValueError("The learning document changed after this review card was created. Review the latest version instead.")
            owner_metadata = {**(row[6] if isinstance(row[6],dict) else {}),
                "owner_decision":"confirmed","owner_decided_at":_now(),"review_claim_id":claim_id}
            await store_finding(
                database_url, statement=row[1], domain=row[2], confidence=CONFIDENT_VERIFIED,
                evidence=row[3] if isinstance(row[3],list) else [],
                source_urls=row[4] if isinstance(row[4],list) else [],
                publishers=row[5] if isinstance(row[5],list) else [],
                topic=row[1], metadata=owner_metadata
            )
            source_items = (row[6] or {}).get("sources", []) if isinstance(row[6],dict) else []
            if source_items:
                sources_text = "\n".join(
                    f"- {item.get('publisher','')}: {item.get('title','')} — {item.get('url','')}"
                    for item in source_items if isinstance(item,dict)
                )
            else:
                sources_text = "\n".join(
                    f"- {publisher}: {url}"
                    for publisher, url in zip(row[5] if isinstance(row[5],list) else [],
                                               row[4] if isinstance(row[4],list) else [])
                )
            await store_in_bixo_memory(
                database_url, title=row[1], content=f"{row[1]}\n\nالمصادر المعتمدة:\n{sources_text}",
                source_label="SIRA owner-confirmed fact", confidence="verified",
                source_url=(row[4][0] if isinstance(row[4],list) and row[4] else ""),
                source_id=f"sira:owner-confirmed:{claim_id}",
                extra_metadata={"owner_decision":"confirmed","component":"sira",
                                "review_claim_id":claim_id,"domain":row[2],
                                "source_urls":row[4] if isinstance(row[4],list) else [],
                                "publishers":row[5] if isinstance(row[5],list) else []}
            )
            if document_id:
                await cur.execute(
                    """UPDATE sira_documents SET metadata=COALESCE(metadata,'{}'::jsonb)
                       || jsonb_build_object('owner_decision','confirmed',
                          'owner_confirmed_at',%s::text,'review_claim_id',%s::bigint)
                       WHERE id=%s""",
                    (_now(), claim_id, int(document_id)),
                )
        await cur.execute(
            """UPDATE sira_claim_reviews SET status=%s,decided_at=now(),
               next_check_at=CASE WHEN %s='confirmed' THEN NULL ELSE now()+interval '7 days' END
               WHERE id=%s""",(decision,decision,claim_id)
        )
        await conn.commit()
    if decision in {"unverified", "plausible"}:
        folder = Path(__file__).resolve().parents[2] / "docs" / "sira"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        target = folder / ("unverified_claims.jsonl" if decision == "unverified" else "plausible_claims.jsonl")
        event = {
            "id": claim_id, "statement": row[1], "domain": row[2], "status": decision,
            "source_urls": row[4] if isinstance(row[4], list) else [],
            "publishers": row[5] if isinstance(row[5], list) else [],
            "decided_at": _now(), "next_review_days": 7,
        }
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
    return {"id":claim_id,"status":decision,"already_confirmed":False}


async def list_pending_review_claims(database_url: str, *, limit: int = 20) -> list[dict[str, Any]]:
    """Return every owner-pending SIRA claim, whether or not a Telegram card was sent."""
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """SELECT id,statement,domain,evidence,source_urls,publishers,metadata,
                      created_at,last_notified_at,notification_attempts
               FROM sira_claim_reviews
               WHERE status='pending_decision'
               ORDER BY created_at ASC LIMIT %s""",
            (max(1, min(limit, 100)),),
        )
        rows = await cur.fetchall()
    return [
        {"id": r[0], "statement": r[1], "domain": r[2], "evidence": r[3],
         "source_urls": r[4], "publishers": r[5], "metadata": r[6],
         "created_at": r[7].isoformat() if r[7] else None,
         "last_notified_at": r[8].isoformat() if r[8] else None,
         "notification_attempts": r[9]}
        for r in rows
    ]


async def list_pending_claim_notifications(database_url: str, *, limit: int = 30) -> list[dict[str, Any]]:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """SELECT id,statement,domain,source_urls,publishers,metadata,notification_attempts
               FROM sira_claim_reviews
               WHERE status='pending_decision'
                 AND last_notified_at IS NULL
               ORDER BY created_at ASC LIMIT %s""",(max(1,min(limit,100)),)
        )
        rows=await cur.fetchall()
    return [{"id":r[0],"statement":r[1],"domain":r[2],"source_urls":r[3],
             "publishers":r[4],"metadata":r[5],"notification_attempts":r[6]} for r in rows]


async def mark_claim_notified(database_url: str, claim_id: int) -> None:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """UPDATE sira_claim_reviews SET last_notified_at=now(),
               notification_attempts=notification_attempts+1
               WHERE id=%s AND status='pending_decision'""",(claim_id,)
        )
        await conn.commit()


async def list_claims_with_new_evidence(database_url: str, *, limit: int = 60) -> list[dict[str, Any]]:
    """Return previously deferred claims for which a genuinely new source appeared."""
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """SELECT id,statement,domain,source_urls,publishers,metadata,status
                 FROM sira_claim_reviews
                WHERE status IN ('unverified','plausible')
                  AND metadata->>'new_evidence_available'='true'
                ORDER BY created_at ASC LIMIT %s""",
            (max(1, min(limit, 100)),),
        )
        rows = await cur.fetchall()
    return [
        {"id": r[0], "statement": r[1], "domain": r[2], "source_urls": r[3],
         "publishers": r[4], "metadata": r[5], "status": r[6]}
        for r in rows
    ]


async def mark_claim_new_evidence_notified(database_url: str, claim_id: int) -> None:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """UPDATE sira_claim_reviews
                  SET metadata=metadata-'new_evidence_available',
                      last_notified_at=now()
                WHERE id=%s AND status IN ('unverified','plausible')""",
            (claim_id,),
        )
        await conn.commit()


async def list_due_review_claims(database_url: str, *, limit: int = 30) -> list[dict[str, Any]]:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """SELECT id,statement,domain,status,evidence,source_urls,publishers,metadata,
                      last_checked_at,next_check_at
               FROM sira_claim_reviews
               WHERE status IN ('unverified','plausible') AND next_check_at<=now()
               ORDER BY next_check_at ASC LIMIT %s""",(max(1,min(limit,100)),)
        )
        rows=await cur.fetchall()
    return [{"id":r[0],"statement":r[1],"domain":r[2],"status":r[3],"evidence":r[4],
             "source_urls":r[5],"publishers":r[6],"metadata":r[7],
             "last_checked_at":r[8].isoformat() if r[8] else None,
             "next_check_at":r[9].isoformat() if r[9] else None} for r in rows]


async def update_claim_recheck(database_url: str, claim_id: int, result: str, evidence: list[dict[str,Any]]) -> None:
    if result not in {"no_new_evidence","supporting_evidence","contradicting_evidence"}:
        raise ValueError("Invalid recheck result.")
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """SELECT source_urls,publishers,metadata FROM sira_claim_reviews
               WHERE id=%s FOR UPDATE""", (claim_id,)
        )
        row = await cur.fetchone()
        if not row:
            raise LookupError("SIRA claim not found.")
        old_urls = row[0] if isinstance(row[0],list) else []
        old_publishers = row[1] if isinstance(row[1],list) else []
        metadata = row[2] if isinstance(row[2],dict) else {}
        new_urls = [str(item.get("url") or "") for item in evidence if isinstance(item,dict) and item.get("url")]
        new_publishers = [str(item.get("publisher") or "") for item in evidence if isinstance(item,dict) and item.get("publisher")]
        merged_urls = list(dict.fromkeys([*old_urls,*new_urls]))
        merged_publishers = list(dict.fromkeys([*old_publishers,*new_publishers]))
        old_sources = metadata.get("sources") or []
        by_url = {str(item.get("url") or ""):item for item in old_sources if isinstance(item,dict)}
        for item in evidence:
            if isinstance(item,dict) and item.get("url"):
                by_url[str(item["url"])] = item
        metadata["sources"] = list(by_url.values())[:30]
        await cur.execute(
            """UPDATE sira_claim_reviews SET last_checked_at=now(),
               next_check_at=now()+interval '7 days',recheck_result=%s,
               recheck_evidence=%s::jsonb,source_urls=%s::jsonb,
               publishers=%s::jsonb,metadata=%s::jsonb
               WHERE id=%s AND status IN ('unverified','plausible')""",
            (result,json.dumps(evidence,ensure_ascii=False),
             json.dumps(merged_urls,ensure_ascii=False),
             json.dumps(merged_publishers,ensure_ascii=False),
             json.dumps(metadata,ensure_ascii=False),claim_id)
        )
        await conn.commit()
