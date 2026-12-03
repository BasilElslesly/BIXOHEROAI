"""Continuous SIRA source monitor.

Scans the news feeds independently of the once-daily DIVA briefing. New or
changed source evidence is sent as one actionable claim to the private BIXO bot.
No claim is promoted without the owner's Telegram decision.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import time
from typing import Any

#: آخر مدة لكل عائلة مصدر (مللي ثانية) — تُقاس في كل دورة.
_SOURCE_TIMINGS: dict[str, int] = {}

#: دوران التغذية: كل دورة تُغذّي مشروعًا واحدًا بمصادره (ADR-038).
_PROFILE_CURSOR = [0]

from apps.sira import report, verification
from apps.sira.config import load_settings
from apps.sira.cli import SECRET_PROFILES
from shared.sira import knowledge
from shared.sira import sources

LOG = logging.getLogger("sira.monitor")

# المشغّل المستمر يجمع آلاف العناصر،yet the owner must not be buried in
# notifications. Priority decides what deserves a card; the rest is stored
# in the knowledge layer and surfaced in the morning report.
MAX_CARDS_PER_CYCLE = 6


#: مواضيع لا تصلح كمثال مطبق: إعلانات تنظيمية بلا أثر منهجي.
TRIVIAL_TOPIC_MARKERS = (
    "announces winners", "webinar", "conference", "holiday", "schedule",
    "appointment", "honoring", "obituary", "call for papers", "reminder",
    "boarding", "schedule of", "webpage",
    "موتدري", "وبار", "موتمر",
)


def _skill_rank(cluster: dict[str, Any], categories: list[str]) -> int:
    """Rank a cluster by how useful it is as a worked example."""
    title = str(cluster.get("title") or "").lower()
    score = 0
    if str(cluster.get("confidence") or "") == "verified":
        score += 3
    elif str(cluster.get("confidence") or "") == "provisional":
        score += 1
    if any(cat in PRIORITY_CATEGORIES for cat in categories):
        score += 2
    if len(cluster.get("independent_publishers") or []) >= 2:
        score += 1
    if any(signal in title for signal in (
        "\u0643\u064a\u0641", "\u0644\u0645\u0627\u0630\u0627", "\u0645\u0627 \u0647\u064a",
        "how ", "why ", "what ", "guide", "explained", "strategy", "technique",
    )):
        score += 2
    if any(marker in title for marker in TRIVIAL_TOPIC_MARKERS):
        score -= 8
    return score


def _skill_target_agent(categories: list[str], skill_foundry) -> str:
    """Which agent should own the method skill that this category supports."""
    for category in categories:
        mapped = skill_foundry.DOMAIN_TO_AGENT.get(str(category))
        if mapped:
            return mapped
    joined = " ".join(str(c) for c in categories).lower()
    if any(word in joined for word in ("market", "trading", "central_bank", "monetary", "ecb")):
        return "tiro"
    if any(word in joined for word in ("ai_", "technology", "research", "arxiv", "official_ai")):
        return "niro"
    if any(word in joined for word in ("accounting", "fino", "tax")):
        return "fino"
    return "bixo"
PRIORITY_CATEGORIES = (
    "egypt_economy", "egypt_markets", "egypt_macro", "egypt_energy",
    "egypt_logistics", "egypt_banking", "egypt_tourism_realestate",
    "egypt_startups_ar", "egypt_food_health_ar", "global_impact",
    "regional_impact", "business_ar", "ai_business", "ai_agents_production",
    "official_central_banks", "official_monetary_policy", "official_ecb",
    "official_energy", "official_global_health",
)


async def _open_claims(database_url: str, limit: int = 100) -> list[dict[str, Any]]:
    import psycopg

    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """SELECT id,statement,domain,status,source_urls,publishers,metadata
                   FROM sira_claim_reviews
                   WHERE status IN ('pending_decision','unverified','plausible')
                   ORDER BY COALESCE(last_checked_at,'1970-01-01'::timestamptz),id
                   LIMIT %s""", (max(1, min(limit, 300)),)
            )
            rows = await cur.fetchall()
    return [{
        "id": r[0], "statement": r[1], "domain": r[2], "status": r[3],
        "source_urls": r[4] if isinstance(r[4], list) else [],
        "publishers": r[5] if isinstance(r[5], list) else [],
        "metadata": r[6] if isinstance(r[6], dict) else {},
    } for r in rows]


def _source_list(cluster: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {
            "title": str(item.get("title") or ""),
            "publisher": str(item.get("publisher") or ""),
            "url": str(item.get("url") or ""),
        }
        for item in (cluster.get("sources") or [])
        if isinstance(item, dict) and item.get("url")
    ]


async def run_cycle(limit_per_query: int = 10) -> dict[str, int]:
    settings = load_settings(SECRET_PROFILES)
    if not settings.review_telegram_bot_token or not settings.review_telegram_chat_id:
        raise RuntimeError("BIXO review Telegram credentials are not configured")
    await knowledge.ensure_schema(settings.database_url)

    # Capture open cases before merging newly discovered links, so we can detect
    # genuinely new evidence and avoid repeating the same Telegram notification.
    open_before = await _open_claims(settings.database_url)
    async def _timed(name: str, func, *args):
        started = time.monotonic()
        result = await asyncio.to_thread(func, *args)
        _SOURCE_TIMINGS[name] = int((time.monotonic() - started) * 1000)
        return result

    (news, news_errors), (papers, research_errors), (projects, project_errors), (tech_feeds, feed_errors), (official, official_errors) = await asyncio.gather(
        _timed("news", sources.collect_news, limit_per_query),
        _timed("research", sources.collect_research),
        _timed("technology", sources.collect_technology_repositories, 4),
        _timed("technology_feeds", sources.collect_technology_feeds),
        _timed("official", sources.collect_official_feeds),
    )
    articles = [*news, *papers, *projects, *tech_feeds, *official]
    errors = [*news_errors, *research_errors, *project_errors, *feed_errors, *official_errors]
    # نافذة أوسع للمصادر الرسمية: إعلانات المؤسسات أقل تكرارًا وأعلى قيمة.
    recent = [
        item
        for item in articles
        if verification.is_recent(item, hours=48)
        or (
            str(item.get("source_kind") or "") == "official"
            and verification.is_recent(item, hours=24 * 7)
        )
    ]
    clusters = verification.cluster_articles(recent)

    await knowledge.store_sources(settings.database_url, recent[:250])
    created = 0
    merged_existing = 0
    for cluster in clusters[:60]:
        title = str(cluster.get("title") or "").strip()
        links = _source_list(cluster)
        if not title or not links:
            continue
        existing = next((
            claim for claim in open_before
            if verification.is_same_event(
                {"title": claim["statement"]}, {"title": title}
            )
        ), None)
        target_statement = str(existing["statement"]) if existing else title
        system_verified = (
            cluster.get("confidence") == "verified"
            and bool(cluster.get("has_primary_source") or cluster.get("has_official_source"))
            and int(cluster.get("distinct_content_versions") or 0) >= 2
            and len(cluster.get("independent_publishers") or []) >= 2
        )
        if system_verified and not existing:
            await knowledge.store_system_verified_claim(
                settings.database_url, statement=target_statement,
                domain=str((cluster.get("categories") or ["general"])[0]),
                evidence=[f"تحقق آلي قوي: {cluster.get('confidence_reason')}",
                          f"مصدر أولي مع {len(cluster.get('independent_publishers') or [])} ناشرين مستقلين"],
                source_urls=[item["url"] for item in links],
                publishers=list(cluster.get("publishers") or []),
                metadata={"owner_scope":"continuous_monitor", "sources":links,
                          "independent_publishers":cluster.get("independent_publishers"),
                          "distinct_content_versions":cluster.get("distinct_content_versions"),
                          "has_primary_source":True},
            )
            created += 1
            continue
        categories = [str(c) for c in (cluster.get("categories") or [])]
        priority = any(cat in PRIORITY_CATEGORIES for cat in categories)
        worth_a_card = (
            cluster.get("confidence") in {"verified", "provisional"}
            or bool(cluster.get("has_official_source"))
            or priority
        )
        if not worth_a_card:
            # يبقى في طبقة المعرفة (لا يُضيع)، لكنه لا يأخذ بطاقة مراجعة.
            await knowledge.store_finding(
                settings.database_url,
                statement=target_statement,
                domain=str((cluster.get("categories") or ["general"])[0]),
                confidence=str(cluster.get("confidence") or "unreviewed"),
                evidence=[
                    f"تصنيف آلي: {cluster.get('confidence_reason')}",
                    f"عدد المقالات: {cluster.get('articles_count')}",
                ],
                source_urls=[item["url"] for item in links],
                publishers=list(cluster.get("publishers") or []),
                topic=target_statement,
                metadata={
                    "owner_scope": "continuous_monitor",
                    "card_suppressed": True,
                    "confidence": cluster.get("confidence", "unreviewed"),
                    "categories": categories,
                },
            )
            continue
        claim_id = await knowledge.create_review_claim(
            settings.database_url,
            statement=target_statement,
            domain=str((cluster.get("categories") or ["general"])[0]),
            evidence=[
                f"تصنيف آلي أولي: {cluster.get('confidence_reason')}",
                f"عدد المقالات: {cluster.get('articles_count')}",
            ],
            source_urls=[item["url"] for item in links],
            publishers=[item["publisher"] for item in links],
            metadata={
                "owner_scope": "continuous_monitor",
                "confidence": cluster.get("confidence", "unreviewed"),
                "confidence_reason": cluster.get("confidence_reason"),
                "articles_count": cluster.get("articles_count"),
                "distinct_content_versions": cluster.get("distinct_content_versions"),
                "sources": links,
            },
        )
        if existing:
            merged_existing += 1
        else:
            created += int(claim_id is not None)

    rechecks_sent = 0
    for claim in open_before:
        if claim["status"] == "pending_decision":
            continue
        match = next((
            item for item in clusters
            if verification.is_same_event(
                {"title": claim["statement"]}, {"title": str(item.get("title") or "")}
            )
        ), None)
        if not match:
            continue
        old_urls = set(claim["source_urls"])
        new_sources = [item for item in _source_list(match) if item["url"] not in old_urls]
        if not new_sources:
            continue
        all_sources = _source_list(match)
        title_and_summaries = " ".join([
            str(match.get("title") or ""),
            *[str(x) for x in (match.get("titles") or [])],
            *[str(x) for x in (match.get("summaries") or [])],
        ]).casefold()
        denial_terms = (
            "نفى", "نفت", "ينفي", "تكذيب", "غير صحيح",
            "denies", "debunked", "false claim", "refutes",
        )
        if any(term in title_and_summaries for term in denial_terms):
            result = "contradicting_evidence"
            note = "ظهر مصدر جديد يحمل مؤشرات نفي أو تصحيح. راجع الرابط قبل تغيير قرارك."
        else:
            result = "supporting_evidence"
            note = "ظهر مصدر/مصادر جديدة للموضوع. أُضيفت للمراجعة، لكنها لا تحوّل المعلومة إلى حقيقة تلقائيًا."
        await knowledge.update_claim_recheck(
            settings.database_url, int(claim["id"]), result, new_sources
        )
        await asyncio.to_thread(
            report.send_claim_review_telegram, settings, int(claim["id"]),
            str(claim["statement"]), all_sources,
            recheck_note=note,
        )
        rechecks_sent += 1

    pending = await knowledge.list_pending_claim_notifications(settings.database_url, limit=100)
    sent = 0
    failed = 0
    for item in pending[:MAX_CARDS_PER_CYCLE]:
        sources_for_claim = list((item.get("metadata") or {}).get("sources") or [])
        if not sources_for_claim:
            sources_for_claim = [
                {"publisher": str(p), "url": str(u), "title": str(item.get("statement") or "")}
                for p, u in zip(item.get("publishers") or [], item.get("source_urls") or [])
            ]
        try:
            await asyncio.to_thread(
                report.send_claim_review_telegram, settings, int(item["id"]),
                str(item.get("statement") or ""), sources_for_claim,
            )
            await knowledge.mark_claim_notified(settings.database_url, int(item["id"]))
            sent += 1
        except Exception:
            LOG.exception("Could not send review card for claim %s", item["id"])
            failed += 1

    # مقترحات المهارات: الفكرة المُتحقَّق منها تتحول إلى إجراء لوكل محدد.
    proposals = 0
    try:
        from shared.sira import skills as skill_foundry

        ranked_clusters = sorted(
            clusters,
            key=lambda item: _skill_rank(item, [str(c) for c in (item.get("categories") or [])]),
            reverse=True,
        )
        for cluster in ranked_clusters:
            confidence = str(cluster.get("confidence") or "")
            if confidence not in {"verified", "provisional"}:
                continue
            categories = [str(c) for c in (cluster.get("categories") or [])]
            category = categories[0] if categories else "general"
            agent_id = _skill_target_agent(categories, skill_foundry)
            capability = skill_foundry.capability_for(category)
            if _skill_rank(cluster, categories) < 2:
                # لا قيمة منهجية: يبقى في المعرفة ولا يصبح مثالًا في مهارة.
                continue
            topic = str(cluster.get("title") or "")[:180]
            if not topic:
                continue
            links = [item["url"] for item in _source_list(cluster)][:6]
            proposal_id = await skill_foundry.record_proposal(
                settings.database_url,
                agent_id=agent_id,
                name=skill_foundry.slugify(capability, agent_id),
                title=skill_foundry.capability_title(capability),
                topic=topic,
                statement=topic,
                procedure=[],
                when_to_use=[],
                evidence_urls=links,
                publishers=list(cluster.get("publishers") or []),
                confidence=confidence,
                capability=capability,
                origin="sira_continuous_research",
                source_ref=f"cluster:{abs(hash(topic)) % 10**10}",
            )
            proposals += 1 if proposal_id else 0
            if proposals >= 3:
                break
    except Exception:  # noqa: BLE001 - توليد المقترحات لا يوقف المراقب
        LOG.exception("Could not record skill proposals")

    # قياس دائرة البحث + مزامنة الذاكرة الموحدة (كل دورة) حتى تبقى
    # الذاكرة مطابقة لما تعلّمه سيرا فعلًا.
    try:
        from shared.sira.worker import record_source_health

        await record_source_health(
            settings.database_url,
            {
                "news": len(news),
                "official": len(official),
                "research": len(papers),
                "technology": len(projects),
                "technology_feeds": len(tech_feeds),
            },
            {**sources.source_timings(), **_SOURCE_TIMINGS},
            errors,
        )
    except Exception:  # noqa: BLE001 - قياس الدائرة لا يوقف المراقب
        LOG.exception("Could not record source health")

    memory = {"episodes": 0, "semantic_items": 0, "profile_items": 0, "profile": ""}
    try:
        from shared.memory import ingest_findings_as_semantic, ingest_sessions_as_episodes

        memory["semantic_items"] = (
            await ingest_findings_as_semantic(settings.database_url, limit=200)
        )["semantic_items"]
        memory["episodes"] = (
            await ingest_sessions_as_episodes(
                settings.database_url, limit=5, min_messages=3
            )
        )["episodes"]
        # تغذية الذاكرة حسب المشروع: دورة لكل مشروع، ومصدره هو مصدره فقط.
        from shared.memory.profiles import PROJECT_PROFILES
        from shared.memory.profile_ingest import ingest_project_profile

        projects = list(PROJECT_PROFILES)
        project = projects[_PROFILE_CURSOR[0] % len(projects)]
        _PROFILE_CURSOR[0] += 1
        profile_report = await ingest_project_profile(
            settings.database_url, project, limit_per_source=12
        )
        memory["profile_items"] = int(profile_report.get("created") or 0)
        memory["profile"] = project
    except Exception:  # noqa: BLE001 - مزامنة الذاكرة لا توقف المراقب
        LOG.exception("Could not sync the unified memory")

    LOG.info(
        "cycle complete: articles=%d recent=%d clusters=%d new_claims=%d cards_sent=%d "
        "rechecks_sent=%d merged_existing=%d delivery_failures=%d source_errors=%d "
        "official=%d memory_episodes=%d memory_semantic=%d",
        len(articles), len(recent), len(clusters), created, sent,
        rechecks_sent, merged_existing, failed, len(errors),
        len(official), memory["episodes"], memory["semantic_items"],
    )
    if errors:
        LOG.warning("Some feeds failed: %s", "; ".join(errors[:12]))
    return {
        "articles": len(articles), "recent": len(recent), "clusters": len(clusters),
        "new_claims": created, "merged_existing": merged_existing,
        "cards_sent": sent, "rechecks_sent": rechecks_sent,
        "delivery_failures": failed, "source_errors": len(errors),
        "official_articles": len(official),
        "memory": memory,
    }


async def serve(interval_minutes: int, limit_per_query: int) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    while not stop.is_set():
        try:
            await run_cycle(limit_per_query)
        except Exception:
            LOG.exception("SIRA monitoring cycle failed; service will retry")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_minutes * 60)
        except TimeoutError:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Continuous SIRA source monitor")
    parser.add_argument("--interval-minutes", type=int, default=15)
    parser.add_argument("--limit-per-query", type=int, default=10)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.interval_minutes < 5:
        parser.error("--interval-minutes must be at least 5")
    logging.basicConfig(
        level="INFO", format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    if args.once:
        asyncio.run(run_cycle(args.limit_per_query))
    else:
        asyncio.run(serve(args.interval_minutes, args.limit_per_query))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
