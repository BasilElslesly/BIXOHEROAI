"""نقطة تشغيل SIRA: تقرير صباحي كامل بجمع وتحقق وتحليل ومعرفة وإرسال.

الاستخدام:
    python -m apps.sira.cli --dry-run      # يبني التقرير ويطبعه بدون إرسال
    python -m apps.sira.cli --send         # يبني التقرير ويرسله لتليجرام
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

from apps.sira import analysis as analysis_module
from apps.sira import knowledge as knowledge_module
from apps.sira import report as report_module
from apps.sira import sources as sources_module
from apps.sira import verification as verification_module
from apps.sira.config import load_settings
from shared.sira import rag as rag_module

# ملفات أسرار المالك تُقرأ وقت التشغيل فقط؛ لا تُنسخ إلى المستودع.
# التقرير اليومي إلى DIVA، وتقرير التحقق/التعلم إلى BIXO.
SECRET_PROFILES = (
    "~/.config/bixoheroai/gemini.env",
    "~/.config/bixoheroai/diva-telegram.env",
    "~/.config/bixoheroai/telegram.env",
)


def compact_daily_report(report_text: str) -> str:
    """Build a concise, source-traceable owner briefing from the validated SIRA report."""
    lines = report_text.splitlines()
    if not lines:
        return "تقرير SIRA اليومي غير متاح."

    header = lines[0].strip()
    stats_raw = next((x.strip() for x in lines[1:7] if "روايات مجمّعة" in x), "")
    confidence = ""
    counts = re.search(r"متقاطع\s+(\d+).*?مبدئي\s+(\d+).*?ادعاء\s+(\d+)", stats_raw)
    if counts:
        confidence = f"التحقق: {counts.group(1)} متقاطع | {counts.group(2)} مبدئي | {counts.group(3)} ادعاء يحتاج تحقق."

    # Map cited reference numbers to their original publisher/domain and URL.
    references: dict[int, tuple[str, str]] = {}
    ref_pattern = re.compile(
        r"(?m)^\[(\d+)\]\s+\(([^)]*)\)\s*([^\n]*)\n(https?://\S+)"
    )
    for match in ref_pattern.finditer(report_text):
        number = int(match.group(1))
        publisher_domain = match.group(3).strip().lstrip(") ").strip()
        url = match.group(4).strip().rstrip(")>")
        references[number] = (publisher_domain, url)

    wanted = (
        ("أهم ما يستحق انتباهك الآن", 2),
        ("مصر: الاقتصاد والأسواق", 1),
        ("أخبار عالمية ذات أثر على مصر", 1),
        ("التكنولوجيا والذكاء الاصطناعي", 1),
        ("ماذا نراقب اليوم", 2),
    )
    section_bullets: dict[str, list[tuple[str, int | None]]] = {title: [] for title, _ in wanted}
    current = ""
    for raw in lines[1:]:
        stripped = raw.strip()
        if "المراجع" in stripped:
            break
        matched = next((title for title, _ in wanted if title in stripped), None)
        if matched:
            current = matched
            continue
        if stripped.startswith(("## ", "### ")):
            current = ""
            continue
        if current and stripped.startswith(("•", "-", "*", "▪")):
            clean = re.sub(r"\s+", " ", stripped)
            refs = [int(n) for n in re.findall(r"\[(\d+)\]", clean)]
            clean = re.sub(r"\s*\[\d+\]", "", clean).strip()
            clean = re.sub(r"^[-*▪•]\s*", "• ", clean)
            clean = clean[:237].rstrip() + ("…" if len(clean) > 240 else "")
            if clean not in section_bullets[current]:
                section_bullets[current].append(clean)
                # Keep the reference id attached internally for source rendering.
                section_bullets[current][-1] = (clean, refs[0] if refs else None)

    out = [header]
    if confidence:
        out.append(confidence)

    def add_news_section(title: str, limit: int) -> None:
        items = section_bullets.get(title, [])[:limit]
        if not items:
            return
        out.append("\n" + title)
        for text, _ref_id in items:
            out.append(text)

    add_news_section("أهم ما يستحق انتباهك الآن", 2)
    add_news_section("مصر: الاقتصاد والأسواق", 1)
    add_news_section("أخبار عالمية ذات أثر على مصر", 1)
    add_news_section("التكنولوجيا والذكاء الاصطناعي", 1)

    # Retain only the indicators that are most decision-useful to the owner.
    market_lines: list[str] = []
    in_market = False
    for raw in lines:
        stripped = raw.strip()
        if "مؤشرات وأرقام" in stripped:
            in_market = True
            continue
        if in_market and (
            stripped.startswith(("## ", "### "))
            or any(title in stripped for title in (
                "أهم ما يستحق انتباهك الآن", "مصر: الاقتصاد والأسواق",
                "أخبار عالمية ذات أثر على مصر", "التكنولوجيا والذكاء الاصطناعي",
                "ماذا نراقب اليوم", "حدود هذا التقرير", "حالة النظام والخدمات",
            ))
        ):
            in_market = False
        if in_market and stripped.startswith(("•", "-", "*", "▪")):
            market_lines.append(stripped)
    fx = next((x for x in market_lines if "الدولار" in x and ("جنيه" in x or "usd_egp" in x)), "")
    commodities = []
    for item in market_lines:
        if ("برنت" in item or "الذهب" in item) and item not in commodities:
            commodities.append(item)
    weather = next((x for x in market_lines if "طنطا" in x and ("طقس" in x or "الطقس" in x)), "")
    if any((fx, commodities, weather)):
        out.append("\nأرقام تهمك")
        if fx:
            out.append(re.sub(r"^[-•]\s*", "• ", fx)[:220])
        for item in commodities[:2]:
            out.append(re.sub(r"^[-•]\s*", "• ", item)[:220])
        if weather:
            # If the source line lists several cities, keep Tanta only.
            match = re.search(r"طنطا[:：]?\s*([^،؛]+)", weather)
            value = match.group(1).strip() if match else weather
            rain = re.search(r"احتمال المطر\s*([^،؛]+)", weather)
            rain_text = f"، {rain.group(0)}" if rain else ""
            out.append("• الطقس في طنطا: " + value[:90] + rain_text)
        else:
            out.append("• الطقس في طنطا: غير متاح في بيانات الجولة.")

    add_news_section("ماذا نراقب اليوم", 2)
    if not any(section_bullets.values()):
        out.append("\nمفيش أخبار حديثة كفاية للتلخيص في الجولة دي.")
    if confidence and counts and int(counts.group(1)) == 0 and int(counts.group(2)) == 0:
        out.append("\nتنبيه: الأخبار المعروضة لم تحصل على تأكيد مستقل كافٍ؛ تعامل معها كإشارات للمتابعة، مش كحقائق نهائية.")
    out.append("\nمراجعة الادعاءات والمصادر بالتفصيل بتوصلك في تقرير BIXO المنفصل.")
    return "\n".join(out)[:3800]


async def run(*, limit_per_query: int, send: bool, dry_run: bool) -> int:
    settings = load_settings(SECRET_PROFILES)

    gathered = sources_module.gather(limit_per_query=limit_per_query)
    news = list(gathered.get("news") or [])
    # institutional sources speak for themselves: they join the same pool but
    # keep their own label, so the confidence rule can tell them apart.
    official = list(gathered.get("official") or [])
    news.extend(official)
    recent = [
        article
        for article in news
        if verification_module.is_recent(article, hours=36)
        or (
            str(article.get("source_kind") or "") == "official"
            and verification_module.is_recent(article, hours=24 * 7)
        )
    ]
    clusters = verification_module.cluster_articles(recent)
    ranked = analysis_module.prioritize(clusters, limit=14)

    remembered: list[dict[str, Any]] = []
    baseline: dict[str, int] = {}
    if settings.database_url:
        try:
            await knowledge_module.ensure_schema(settings.database_url)
            baseline = await knowledge_module.load_baseline(settings.database_url)
            remembered = await knowledge_module.load_findings(settings.database_url, limit=25)
        except Exception as exc:  # noqa: BLE001 - تعذّر الوصول لطبقة المعرفة ولا يوقف التقرير
            print(f"[sira] warning: knowledge layer unavailable: {type(exc).__name__}", file=sys.stderr)

    stats = analysis_module.analyze(gathered, clusters, baseline)
    consistency = verification_module.market_consistency(clusters, gathered.get("market") or {})

    # بناء الحزمة الإحصائية التي يقرأ منها النموذج فقط.
    enriched = dict(gathered)
    enriched["market"] = {**(gathered.get("market") or {}), "consistency": consistency}
    stats = analysis_module.analyze(enriched, clusters, baseline)

    # حزمة المراجع: الروايات ذات الأولوية أولًا ثم الباقي، حتى يبقى كل رقم
    # مرجع صالحًا عند إكمال الأقسام الناقصة.
    pool = list(ranked) + [
        cluster for cluster in clusters if cluster not in ranked
    ]

    # تعلّم متصل: أي موضوع سبق أن خزّنته SIRA وتكرر اليوم، وهل تغيّر نصه.
    carry_over = report_module.build_carry_over(remembered, pool)
    stats["learning"] = {
        "remembered_total": len(remembered),
        "carried_over": len(carry_over),
        "continued": sum(1 for item in carry_over if item["status"] == "متابعة"),
        "changed": sum(1 for item in carry_over if item["status"] == "تغيّر"),
        "new_topics": max(0, len(clusters) - len(carry_over)),
        "items": carry_over[:3],
    }

    report_text, model = report_module.build_report_text(
        settings, enriched, ranked, stats, remembered, pool, carry_over=carry_over
    )
    problems = report_module.validate_report(report_text)
    compact_text = compact_daily_report(report_text)
    if problems:
        print(f"[sira] report validation problems: {problems}", file=sys.stderr)
        if send:
            try:
                report_module.send_review_telegram(
                    settings,
                    "تنبيه نظام SIRA: تم إيقاف إرسال التقرير اليومي بسبب فشل فحص الجودة.\\n"
                    + "\\n".join(f"- {problem}" for problem in problems[:8]),
                )
            except Exception as exc:
                print(f"[sira] validation alert delivery failed: {type(exc).__name__}", file=sys.stderr)
            print("[sira] refusing Telegram delivery because report validation failed", file=sys.stderr)
            return 2

    # المصادر الخام تُفهرس، لكن الادعاءات لا تدخل المعرفة المشتركة قبل قرار المالك.
    claim_reviews: list[dict[str, Any]] = []
    due_claims: list[dict[str, Any]] = []
    if settings.database_url and not dry_run:
        try:
            legacy_documents_queued = await rag_module.queue_unreviewed_documents(settings.database_url)
            await knowledge_module.store_sources(settings.database_url, recent[:120])
            for cluster in clusters[:14]:
                claim_id = await knowledge_module.create_review_claim(
                    settings.database_url,
                    statement=str(cluster.get("title") or ""),
                    domain=str((cluster.get("categories") or ["general"])[0]),
                    evidence=[str(p) for p in (cluster.get("publishers") or [])],
                    source_urls=list(cluster.get("urls") or [])[:6],
                    publishers=list(cluster.get("publishers") or [])[:8],
                    metadata={
                        "confidence_reason": cluster.get("confidence_reason"),
                        "articles_count": cluster.get("articles_count"),
                        "published_at": cluster.get("published_at"),
                        "has_primary_source": bool(cluster.get("has_primary_source")),
                        "owner_scope": "daily_brief",
                        "sources": list(cluster.get("sources") or []),
                    },
                )
            claim_reviews = await knowledge_module.list_pending_claim_notifications(settings.database_url, limit=30)
            due_claims = await knowledge_module.list_due_review_claims(settings.database_url, limit=30)
            for claim in due_claims:
                matching = next((item for item in clusters if verification_module.is_same_event(
                    {"title": claim["statement"]}, {"title": str(item.get("title") or "")}
                )), None)
                evidence = []
                result = "no_new_evidence"
                note = "لم يظهر دليل جديد كافٍ خلال دورة البحث الحالية."
                if matching:
                    evidence = list(matching.get("sources") or [])
                    if matching.get("has_primary_source") or (
                        int(matching.get("articles_count") or 0) >= 2
                        and int(matching.get("distinct_content_versions") or 0) >= 2
                    ):
                        result = "supporting_evidence"
                        note = "ظهرت تغطية إضافية/مصدر أولي يدعم الادعاء؛ ما زال اعتمادك مطلوبًا."
                    recheck_text = " ".join([
                        str(matching.get("title") or ""),
                        *[str(x) for x in (matching.get("titles") or [])],
                        *[str(x) for x in (matching.get("summaries") or [])],
                    ]).casefold()
                    if any(term in recheck_text for term in ("نفى", "نفت", "ينفي", "تكذيب", "غير صحيح", "denies", "debunked", "false claim", "refutes")):
                        result = "contradicting_evidence"
                        note = "ظهر مصدر ينفي الادعاء أو يشكك فيه؛ راجع الروابط قبل اتخاذ قرار جديد."
                await knowledge_module.update_claim_recheck(settings.database_url, int(claim["id"]), result, evidence)
                claim["recheck_note"] = note
                claim["recheck_sources"] = evidence
        except Exception as exc:  # noqa: BLE001 - keep report delivery independent of review DB
            print(f"[sira] claim review persistence failed: {type(exc).__name__}", file=sys.stderr)

    if send:
        for item in claim_reviews:
            sources_for_claim = list((item.get("metadata") or {}).get("sources") or [])
            if not sources_for_claim:
                sources_for_claim = [
                    {"publisher": str(p), "url": str(u), "title": str(item.get("statement") or "")}
                    for p, u in zip(item.get("publishers") or [], item.get("source_urls") or [])
                ]
            try:
                report_module.send_claim_review_telegram(
                    settings, int(item["id"]), str(item.get("statement") or ""),
                    sources_for_claim,
                )
                await knowledge_module.mark_claim_notified(settings.database_url, int(item["id"]))
            except Exception as exc:
                print(f"[sira] claim notification failed for {item['id']}: {type(exc).__name__}", file=sys.stderr)
        for claim in due_claims:
            try:
                report_module.send_claim_review_telegram(
                    settings, int(claim["id"]), str(claim["statement"]),
                    claim.get("recheck_sources") or [
                        {"publisher": str(p), "url": str(u), "title": str(claim["statement"])}
                        for p, u in zip(claim.get("publishers") or [], claim.get("source_urls") or [])
                    ],
                    recheck_note=str(claim.get("recheck_note") or ""),
                )
            except Exception as exc:
                print(f"[sira] claim recheck notification failed for {claim['id']}: {type(exc).__name__}", file=sys.stderr)

    if dry_run:
        print(compact_text)
        print("\n--- metadata ---")
        print(
            json.dumps(
                {
                    "model": model,
                    "clusters": len(clusters),
                "ranked_clusters": len(ranked),
                    "recent_articles": len(recent),
                    "claim_reviews_created_or_updated": len(claim_reviews),
                    "legacy_learning_documents_queued": locals().get("legacy_documents_queued", 0),
                    "due_claims_rechecked": len(due_claims),
                    "source_errors": gathered.get("source_errors"),
                    "validation_problems": problems,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if send:
        report_module.send_telegram(settings, compact_text)
        print("SIRA_COMPACT_REPORT_SENT_VIA_DIVA")
        return 0

    print(report_text)
    return 0


async def watch_run(limit_per_query: int) -> int:
    """Continuously discover source-backed claims and send owner review cards only."""
    settings = load_settings(SECRET_PROFILES)
    if not settings.database_url:
        raise RuntimeError("SIRA database is not configured.")
    if not settings.review_telegram_bot_token or not settings.review_telegram_chat_id:
        raise RuntimeError("BIXO review Telegram bot credentials are missing.")

    news, news_errors = sources_module.collect_news(limit_per_query=max(3, min(limit_per_query, 15)))
    papers, paper_errors = sources_module.collect_research()
    projects, project_errors = sources_module.collect_technology_repositories(limit_per_query=4)
    tech_feeds, feed_errors = sources_module.collect_technology_feeds()
    recent = [
        item for item in [*news, *papers, *projects, *tech_feeds]
        if verification_module.is_recent(item, hours=48)
    ]
    clusters = verification_module.cluster_articles(recent)
    await knowledge_module.ensure_schema(settings.database_url)
    stored_sources = await knowledge_module.store_sources(settings.database_url, recent[:250])

    created_or_refreshed = 0
    for cluster in clusters[:150]:
        title = str(cluster.get("title") or "").strip()
        urls = [str(x) for x in (cluster.get("urls") or []) if x]
        if not title or not urls:
            continue
        claim_id = await knowledge_module.create_review_claim(
            settings.database_url,
            statement=title,
            domain=str((cluster.get("categories") or ["general"])[0]),
            evidence=list(cluster.get("publishers") or []),
            source_urls=urls[:8],
            publishers=list(cluster.get("publishers") or [])[:10],
            topic=title,
            metadata={
                "owner_scope": "continuous_watch",
                "confidence": cluster.get("confidence"),
                "confidence_reason": cluster.get("confidence_reason"),
                "articles_count": cluster.get("articles_count"),
                "distinct_content_versions": cluster.get("distinct_content_versions"),
                "has_primary_source": bool(cluster.get("has_primary_source")),
                "sources": list(cluster.get("sources") or [])[:8],
                "last_seen_by_watch": __import__("datetime").datetime.now(
                    __import__("datetime").UTC
                ).isoformat(),
            },
        )
        created_or_refreshed += int(claim_id is not None)

    changed_claims = await knowledge_module.list_claims_with_new_evidence(
        settings.database_url, limit=60
    )
    changed_sent = 0
    changed_failures = []
    for claim in changed_claims:
        sources = list((claim.get("metadata") or {}).get("sources") or [])
        if not sources:
            sources = [
                {"publisher": str(pub), "url": str(url), "title": str(claim.get("statement") or "")}
                for pub, url in zip(claim.get("publishers") or [], claim.get("source_urls") or [])
            ]
        try:
            report_module.send_claim_review_telegram(
                settings, int(claim["id"]), str(claim.get("statement") or ""), sources,
                recheck_note="ظهرت مصادر جديدة للمعلومة التي صنفتها سابقًا. راجع الأدلة الإضافية واختر حالتها من جديد.",
            )
            await knowledge_module.mark_claim_new_evidence_notified(
                settings.database_url, int(claim["id"])
            )
            changed_sent += 1
        except Exception as exc:
            changed_failures.append({"claim_id": int(claim["id"]), "error": type(exc).__name__})

    due_claims = await knowledge_module.list_due_review_claims(settings.database_url, limit=60)
    rechecked = 0
    for claim in due_claims:
        matching = next(
            (item for item in clusters if verification_module.is_same_event(
                {"title": claim["statement"]},
                {"title": str(item.get("title") or "")},
            )),
            None,
        )
        evidence = list(matching.get("sources") or []) if matching else []
        result = "no_new_evidence"
        note = "أُعيد البحث في المصادر خلال دورة المتابعة، ولم يظهر دليل جديد مطابق حتى الآن."
        if matching:
            result = "supporting_evidence"
            note = "ظهرت تغطية جديدة مرتبطة بالموضوع. راجع المصادر المرفقة؛ الاعتماد النهائي يظل بقرارك."
            recheck_text = " ".join([
                str(matching.get("title") or ""),
                *[str(x) for x in (matching.get("titles") or [])],
                *[str(x) for x in (matching.get("summaries") or [])],
            ]).casefold()
            if any(term in recheck_text for term in (
                "نفى", "نفت", "ينفي", "تكذيب", "غير صحيح",
                "denies", "debunked", "false claim", "refutes",
            )):
                result = "contradicting_evidence"
                note = "ظهرت تغطية تتضمن نفيًا أو تشكيكًا في الادعاء. راجع الروابط قبل تغيير قرارك."
        await knowledge_module.update_claim_recheck(
            settings.database_url, int(claim["id"]), result, evidence
        )
        claim["recheck_note"] = note
        claim["recheck_sources"] = evidence
        rechecked += 1

    pending = await knowledge_module.list_pending_claim_notifications(
        settings.database_url, limit=80
    )
    sent_new = 0
    sent_rechecks = 0
    failures = list(changed_failures)
    changed_ids = {int(item["id"]) for item in changed_claims}
    for item in pending:
        sources = list((item.get("metadata") or {}).get("sources") or [])
        if not sources:
            sources = [
                {"publisher": str(pub), "url": str(url), "title": str(item.get("statement") or "")}
                for pub, url in zip(item.get("publishers") or [], item.get("source_urls") or [])
            ]
        try:
            report_module.send_claim_review_telegram(
                settings, int(item["id"]), str(item.get("statement") or ""), sources
            )
            await knowledge_module.mark_claim_notified(settings.database_url, int(item["id"]))
            sent_new += 1
        except Exception as exc:
            failures.append({"claim_id": int(item["id"]), "error": type(exc).__name__})

    for claim in due_claims:
        if int(claim["id"]) in changed_ids:
            continue
        try:
            sources = claim.get("recheck_sources") or [
                {"publisher": str(pub), "url": str(url), "title": str(claim["statement"])}
                for pub, url in zip(claim.get("publishers") or [], claim.get("source_urls") or [])
            ]
            report_module.send_claim_review_telegram(
                settings, int(claim["id"]), str(claim["statement"]), sources,
                recheck_note=str(claim.get("recheck_note") or ""),
            )
            sent_rechecks += 1
        except Exception as exc:
            failures.append({"claim_id": int(claim["id"]), "error": type(exc).__name__})

    result = {
        "mode": "continuous_source_watch",
        "recent_articles_and_papers": len(recent),
        "clusters_reviewed": len(clusters),
        "sources_stored": stored_sources,
        "new_claims_created": created_or_refreshed,
        "pending_cards_sent": sent_new,
        "claims_rechecked": rechecked,
        "new_evidence_cards_sent": changed_sent,
        "recheck_cards_sent": sent_rechecks,
        "source_errors": [*news_errors, *paper_errors, *project_errors, *feed_errors],
        "delivery_failures": failures,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if failures else 0


async def learning_proof_run(query: str) -> int:
    """يطبع دليل التعلّم المقيس من قاعدة البيانات."""
    import sys as _sys

    _sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from shared.sira import learning as learning_module

    settings = load_settings(SECRET_PROFILES)
    proof = await learning_module.learning_proof(settings.database_url, query=query)
    print(learning_module.format_learning_proof(proof))
    return 0 if proof.get("available") else 1


async def learn_hermes_reference_run() -> int:
    from apps.sira import learn as learn_module
    settings = load_settings(SECRET_PROFILES)
    result = await learn_module.learn_hermes_reference(settings.database_url)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


async def learn_run(url: str, category: str) -> int:
    """يتعلم SIRA من مكتبة التعلّم أو من رابط واحد."""
    from apps.sira import learn as learn_module

    settings = load_settings(SECRET_PROFILES)
    if url:
        result = await learn_module.learn_url(settings.database_url, url, category=category)
    else:
        result = await learn_module.learn_library(settings.database_url)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


async def ask_run(question: str, domain: str) -> int:
    """يجيب SIRA من معرفته المكتسبة مع ذكر المصدر."""
    from apps.sira import learn as learn_module

    settings = load_settings(SECRET_PROFILES)
    payload = await learn_module.ask(settings.database_url, question, domain=domain)
    print(learn_module.format_answer(payload))
    return 0


async def corpus_run(out_path: str) -> int:
    """يبني مجموعة التعليم من قاعدة المعرفة ويقيس جودتها."""
    from apps.sira import learn as learn_module

    settings = load_settings(SECRET_PROFILES)
    target = out_path or "shared/sira/reference_data/sira_instruction_corpus.jsonl"
    result = await learn_module.build_corpus(settings.database_url, out_path=target)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


async def eval_run() -> int:
    """يقيس نسبة نجاح الاسترجاع على المعرفة النشطة."""
    from apps.sira import learn as learn_module

    settings = load_settings(SECRET_PROFILES)
    result = await learn_module.evaluate(settings.database_url)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


async def sync_niro_run() -> int:
    """يبتلع فجوات نيرو ويحوّلها إلى معرفة ومهام تنسيق."""
    from apps.sira import learn as learn_module

    settings = load_settings(SECRET_PROFILES)
    result = await learn_module.sync_niro(settings.database_url)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


async def tasks_run() -> int:
    """يعرض مهام التنسيق المفتوحة للوكلاء الآخرين."""
    from apps.sira import learn as learn_module

    settings = load_settings(SECRET_PROFILES)
    tasks = await learn_module.list_sira_tasks(settings.database_url)
    print(json.dumps(tasks, ensure_ascii=False, indent=2))
    return 0


async def research_circle_run() -> int:
    """Print the measured research circle: yield, latency and failures."""
    from shared.sira.worker import research_circle_report

    settings = load_settings(SECRET_PROFILES)
    report = await research_circle_report(settings.database_url)
    health = report.get("source_health") or {}
    print("دائرة البحث — الحالة المقيسة")
    print("المصدر                      | آخر دورة | الإجمالي | دورات | إخفاقات | مللي ثانية | آخر خطأ")
    for family, row in sorted(health.items()):
        print(
            f"{family:26s} | {row['rows_last']:8d} | {row['rows_total']:8d} | {row['runs']:5d}"
            f" | {row['failures']:8d} | {row['duration_ms']:11d} | {row['last_error'][:40]}"
        )
    knowledge = report.get("knowledge") or {}
    memory = report.get("memory") or {}
    print(f"\nالمعرفة: {knowledge.get('findings_total', 0)} سطرًا "
          f"({knowledge.get('findings_active', 0)} نشط) | تعارضات مفتوحة: {knowledge.get('open_conflicts', 0)}")
    for memory_type, row in sorted(memory.items()):
        print(f"الذاكرة {memory_type:10s}: {row['valid']} صالح من {row['total']}")
    if report.get("error"):
        print(f"تعذّر القياس: {report['error']}")
    return 0


async def continuous_run(args) -> int:
    """Run the research circle continuously."""
    from shared.sira.worker import WorkerConfig, run_worker

    settings = load_settings(SECRET_PROFILES)
    config = WorkerConfig(
        database_url=settings.database_url,
        interval_minutes=max(5, int(args.interval_minutes)),
        limit_per_query=max(4, min(int(args.limit_per_query), 25)),
        max_cycles=int(args.max_cycles or 0),
        run_once=bool(args.once),
    )
    print(
        f"[sira] continuous worker started: every {config.interval_minutes} minutes"
        f" (interval {config.interval_minutes * 60}s + jitter), database configured: {bool(config.database_url)}"
    )
    result = await run_worker(config)
    for cycle in result["cycles"]:
        print(
            f"[sira] cycle {cycle['cycle']}: collected={cycle['collected']}"
            f" findings={cycle['stored_findings']} memory={cycle['new_items']}"
            f" duration={cycle['duration_seconds']}s errors={len(cycle['errors'])}"
        )
    print(f"[sira] worker finished after {result['cycles_run']} cycle(s)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SIRA morning intelligence report")
    parser.add_argument("--dry-run", action="store_true", help="Print the report without sending it")
    parser.add_argument("--send", action="store_true", help="Send the report to the owner on Telegram")
    parser.add_argument("--watch", action="store_true", help="Run source discovery/rechecks and send BIXO review cards only")
    parser.add_argument("--limit-per-query", type=int, default=25)
    parser.add_argument(
        "--learning-proof",
        action="store_true",
        help="Print measurable evidence that SIRA learns (knowledge growth, corrections, retrieval)",
    )
    parser.add_argument("--learning-query", type=str, default="الدولار", help="Query used by --learning-proof")
    parser.add_argument("--learn-docs", action="store_true", help="Learn the curated self-learning library")
    parser.add_argument("--learn-hermes-reference", action="store_true", help="Ingest the audited Hermes self-learning architecture as a pending SIRA reference")
    parser.add_argument("--learn-url", type=str, default="", help="Learn one document from a URL")
    parser.add_argument("--learn-category", type=str, default="general", help="Category for --learn-url")
    parser.add_argument("--ask", type=str, default="", help="Answer a question from what SIRA learned")
    parser.add_argument("--ask-domain", type=str, default="", help="Restrict the answer to one knowledge domain")
    parser.add_argument("--build-corpus", action="store_true", help="Build the instruction corpus from knowledge")
    parser.add_argument("--corpus-out", type=str, default="", help="Where to write the instruction corpus")
    parser.add_argument("--eval-retrieval", action="store_true", help="Measure retrieval hit rate")
    parser.add_argument("--sync-niro", action="store_true", help="Absorb NIRO gap reports into knowledge and tasks")
    parser.add_argument("--tasks", action="store_true", help="List coordination tasks SIRA opened for other agents")
    parser.add_argument(
        "--continuous",
        action="store_true",
        help="Run the research circle continuously (24/7 worker) instead of one report",
    )
    parser.add_argument("--interval-minutes", type=int, default=20, help="Minutes between worker cycles")
    parser.add_argument("--max-cycles", type=int, default=0, help="Stop after N cycles (0 = never)")
    parser.add_argument("--once", action="store_true", help="Run exactly one worker cycle and exit")
    parser.add_argument(
        "--research-circle",
        action="store_true",
        help="Print the measured state of the research circle (yield, latency, failures)",
    )
    args = parser.parse_args(argv)
    if args.watch:
        return asyncio.run(watch_run(args.limit_per_query))
    if args.learning_proof:
        return asyncio.run(learning_proof_run(args.learning_query))
    if args.learn_hermes_reference:
        return asyncio.run(learn_hermes_reference_run())
    if args.learn_docs or args.learn_url:
        return asyncio.run(learn_run(args.learn_url, args.learn_category))
    if args.ask:
        return asyncio.run(ask_run(args.ask, args.ask_domain))
    if args.build_corpus:
        return asyncio.run(corpus_run(args.corpus_out))
    if args.eval_retrieval:
        return asyncio.run(eval_run())
    if args.sync_niro:
        return asyncio.run(sync_niro_run())
    if args.tasks:
        return asyncio.run(tasks_run())
    if args.research_circle:
        return asyncio.run(research_circle_run())
    if args.continuous:
        return asyncio.run(continuous_run(args))
    if not args.dry_run and not args.send:
        args.dry_run = True
    return asyncio.run(
        run(limit_per_query=args.limit_per_query, send=args.send, dry_run=args.dry_run)
    )


if __name__ == "__main__":
    raise SystemExit(main())
