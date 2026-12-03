"""التحقق المتقاطع من الأخبار: تجميع الروايات، قياس الاستقلال، ودرجة الثقة.

القاعدة: عدد المصادر لا يكفي. الرواية تُصنَّف «متقاطعة» عند وجود ناشرين
مستقلين ومحتوى غير مكرر؛ وهذا لا يثبتها رسميًا ولا يغني عن المصدر الأولي.
الافتراضي ادعاء (unreviewed) وليس حقيقة.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlparse

ARABIC_DIACRITICS = re.compile(r"[ً-ٰٟـ]")
PUNCTUATION = re.compile(r"[^\w\u0600-\u06FF\s]+", re.UNICODE)
WHITESPACE = re.compile(r"\s+")

STOPWORDS = frozenset(
    """من على في عن إلى الى مع هذا هذه ذلك تلك التي الذي كان كانت قد لقد ما لا أن إن
    أو ثم بعد قبل بين حتى كل بعض غير وإن إلى هو هي هم نحن انت أنت
    the a an and or of to in on for with from by at as is are was were be been this that
    it its his her their they we you i new says say will would can could after before over
    """.split()
)

# ناشطون ومصادر موثوقة نسبيًا كمرجع أساسي (مؤسسات/منظمات إخبارية عامة).
# مصادر institution-level: Trotsky Feeding من المؤسسة نفسها (بيان رسمي،
# إحصاء، ورقة بحثية، توثيق تقني). أعلى مستوى من الدليل المتاح.
OFFICIAL_SOURCE_HOSTS = (
    "federalreserve.gov",
    "ecb.europa.eu",
    "eia.gov",
    "iea.org",
    "imf.org",
    "worldbank.org",
    "nber.org",
    "who.int",
    "un.org",
    "oecd.org",
    "wto.org",
    "bis.org",
    "cisa.gov",
    "openai.com",
    "deepmind.google",
    "blog.google",
    "huggingface.co",
    "spectrum.ieee.org",
    "ieee.org",
    "nvidia.com",
    "github.blog",
    "kubernetes.io",
    "docker.com",
    "cloud.google.com",
    "arxiv.org",
    "export.arxiv.org",
)

PRIMARY_SOURCE_HOSTS = (
    "reuters.com",
    "apnews.com",
    "afp.com",
    "bloomberg.com",
    "ft.com",
    "wsj.com",
    "economist.com",
    "aljazeera.com",
    "bbc.com",
    "bbc.co.uk",
    "france24.com",
    "dw.com",
    "ahram.org.eg",
    "egypttoday.com",
    "english.ahram.org.eg",
    "madamasr.com",
    "sfaegypt.com",
    "menafn.com",
    "arabnews.com",
    "trendystate.com",
    "worldbank.org",
    "imf.org",
    "imf.org/en",
    "ecb.europa.eu",
    "cbe.org.eg",
    "stats.gov.eg",
    "un.org",
    "who.int",
    "arxiv.org",
)


def normalize_title(title: str) -> str:
    text = ARABIC_DIACRITICS.sub("", title or "")
    text = PUNCTUATION.sub(" ", text)
    tokens = [token for token in WHITESPACE.split(text.lower()) if token and token not in STOPWORDS]
    return " ".join(tokens)


def content_fingerprint(title: str, summary: str = "") -> str:
    """بصمة المحتوى: تكشف إعادة النشر لنص واحد من ناشرين مختلفين."""
    return normalize_title(f"{title} {summary}"[:400])


SOCIAL_HOSTS = (
    "facebook.com",
    "fb.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "instagram.com",
    "linkedin.com",
    "tiktok.com",
    "threads.net",
)


def publisher_of(article: dict[str, Any]) -> str:
    source = str(article.get("source") or "").strip()
    publisher_url = str(article.get("publisher_url") or "")
    host = urlparse(publisher_url).netloc.lower() or urlparse(str(article.get("url") or "")).netloc.lower()
    if any(host == domain or host.endswith("." + domain) for domain in SOCIAL_HOSTS):
        return f"منصة تواصل ({source or host})"
    if source and source.lower() not in {"google news rss", "google news"}:
        return source
    return host or "غير معروف"


def is_primary_source(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    return any(host == domain or host.endswith("." + domain) for domain in PRIMARY_SOURCE_HOSTS)


def is_official_source(url: str) -> bool:
    """First-party source: the institution speaking for itself."""
    host = urlparse(url).netloc.lower()
    return any(host == domain or host.endswith("." + domain) for domain in OFFICIAL_SOURCE_HOSTS)


def published_datetime(article: dict[str, Any]) -> datetime | None:
    raw = article.get("published_at")
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        try:
            parsed = parsedate_to_datetime(str(raw))
        except Exception:  # noqa: BLE001 - تاريخ غير مفهوم لا يلغي الخبر
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def is_recent(article: dict[str, Any], hours: int = 36) -> bool:
    published = published_datetime(article)
    if published is None:
        return False
    age = datetime.now(UTC) - published
    return timedelta(0) <= age <= timedelta(hours=hours)


def similarity(left: str, right: str) -> float:
    """تشابه Jaccard بين عنوانين مُطبَّعين."""
    left_tokens = set(left.split())
    right_tokens = set(right.split())
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


def _content_tokens(title: str) -> set[str]:
    return {token for token in normalize_title(title).split() if len(token) > 2 and not token.isdigit()}


def _numbers_in(text: str) -> set[str]:
    return {match.strip() for match in re.findall(r"\d[\d,\.]*", text or "")}


def is_same_event(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """يقارن روايتين: تشابه لفظي + أرقام مشتركة = غالبًا نفس الحدث."""
    left_title = str(left.get("title") or "")
    right_title = str(right.get("title") or "")
    left_tokens = _content_tokens(left_title)
    right_tokens = _content_tokens(right_title)
    if not left_tokens or not right_tokens:
        return False
    overlap = len(left_tokens & right_tokens) / len(left_tokens | right_tokens)
    shared_numbers = _numbers_in(left_title) & _numbers_in(right_title)
    meaningful_numbers = {value for value in shared_numbers if len(value) >= 2}
    if meaningful_numbers and overlap >= 0.22:
        return True
    if overlap >= 0.45:
        return True
    # تغطية ثنائية لخمسة إلى سبعة كلمات دالة تكفي مع تداخل كبير
    smaller, larger = sorted((left_tokens, right_tokens), key=len)
    if len(smaller) >= 5 and len(smaller & larger) / len(smaller) >= 0.6:
        return True
    return False


def _document_frequency(articles: list[dict[str, Any]]) -> dict[str, int]:
    frequency: dict[str, int] = {}
    for article in articles:
        for token in _content_tokens(str(article.get("title") or "")):
            frequency[token] = frequency.get(token, 0) + 1
    return frequency


def _weighted_similarity(
    left: set[str],
    right: set[str],
    frequency: dict[str, int],
    total: int,
) -> float:
    """تشابه مرجّح بندرة الكلمات: الكلمات النادرة تحديدًا للحدث."""
    if not left or not right:
        return 0.0
    shared = left & right
    if not shared:
        return 0.0

    def weight(token: str) -> float:
        return 1.0 + (total - frequency.get(token, 0)) / max(1, total)

    numerator = sum(weight(token) for token in shared)
    denominator = min(
        sum(weight(token) for token in left),
        sum(weight(token) for token in right),
    )
    if denominator <= 0:
        return 0.0
    return numerator / denominator


def cluster_articles(articles: list[dict[str, Any]], threshold: float = 0.45) -> list[dict[str, Any]]:
    """يرمج المقالات المتشابهة في روايات واحدة مع قياس الاستقلال والثقة.

    التجميع يعتمد تشابهًا مرجّحًا بندرة الكلمات: خبران عن الحدث نفسه يتشاركان
    كلمات نادرة (أسماء مؤسسات، أرقام)، بينما تشترك الكلمات الشائعة مثل «مصر»
    وحدها لا تكفي للدمج.
    """
    frequency = _document_frequency(articles)
    total = max(1, len(articles))
    token_sets = {
        id(article): _content_tokens(str(article.get("title") or ""))
        for article in articles
    }

    clusters: list[dict[str, Any]] = []
    for article in articles:
        fingerprint = content_fingerprint(article.get("title", ""), article.get("summary", ""))
        tokens = token_sets[id(article)]
        placed = False
        for cluster in clusters:
            for candidate in cluster["articles"]:
                if _weighted_similarity(tokens, token_sets[id(candidate)], frequency, total) >= threshold:
                    cluster["articles"].append(article)
                    cluster["_fingerprints"].add(fingerprint)
                    placed = True
                    break
            if placed:
                break
        if not placed:
            clusters.append({"_fingerprints": {fingerprint}, "articles": [article]})

    results: list[dict[str, Any]] = []
    for cluster in clusters:
        articles_in_cluster = cluster["articles"]
        publishers = {publisher_of(article) for article in articles_in_cluster}
        distinct_content = len(cluster["_fingerprints"])
        primary_hits = [
            article
            for article in articles_in_cluster
            if is_primary_source(str(article.get("publisher_url") or article.get("url") or ""))
        ]
        official_hits = [
            article
            for article in articles_in_cluster
            if is_official_source(str(article.get("publisher_url") or article.get("url") or ""))
            or str(article.get("source_kind") or "") == "official"
        ]
        categories = sorted({str(article.get("category") or "عام") for article in articles_in_cluster})
        languages = sorted({str(article.get("language") or "unknown") for article in articles_in_cluster})

        independent_publishers = {
            publisher
            for publisher in publishers
            if not publisher.startswith("منصة تواصل")
        }
        if distinct_content >= 2 and len(independent_publishers) >= 2:
            confidence = "verified"
            reason = "روايتان مستقلتان على الأقل من ناشرين مختلفين"
        elif official_hits and len(independent_publishers) >= 2:
            confidence = "verified"
            reason = "إعلان رسمي من المؤسسة + مصدر مستقل آخر"
        elif distinct_content >= 2 and len(independent_publishers) <= 1:
            confidence = "unreviewed"
            reason = "أكثر من رابط لنفس الناشر فقط؛ لا يُعدّ مصدرًا مستقلًا"
        elif official_hits:
            confidence = "provisional"
            reason = "إعلان رسمي أولي من المؤسسة نفسها؛ يحتاج مصدرًا ثانيًا"
        elif primary_hits and len(articles_in_cluster) > 1:
            confidence = "provisional"
            reason = "مصدر أساسي واحد فقط؛ يحتاج مصدرًا ثانيًا"
        else:
            confidence = "unreviewed"
            reason = "مصدر واحد فقط؛ ادعاء لا يُعتمد كحقيقة"

        titles = [str(article.get("title") or "") for article in articles_in_cluster]
        publisher_domains = sorted(
            {
                host
                for host in (
                    urlparse(str(article.get("publisher_url") or "")).netloc.lower()
                    for article in articles_in_cluster
                )
                if host
            }
        )
        results.append(
            {
                "title": max(titles, key=len),
                "titles": titles,
                "summaries": [str(article.get("summary") or "") for article in articles_in_cluster if article.get("summary")],
                "urls": [str(article.get("url") or "") for article in articles_in_cluster],
                "sources": [
                    {
                        "title": str(article.get("title") or ""),
                        "publisher": publisher_of(article),
                        "url": str(article.get("url") or ""),
                        "publisher_url": str(article.get("publisher_url") or ""),
                        "published_at": str(article.get("published_at") or ""),
                    }
                    for article in articles_in_cluster
                ],
                "publishers": sorted(publishers),
                "independent_publishers": sorted(independent_publishers),
                "distinct_content_versions": distinct_content,
                "articles_count": len(articles_in_cluster),
                "categories": categories,
                "languages": languages,
                "confidence": confidence,
                "confidence_reason": reason,
                "has_primary_source": bool(primary_hits),
                "has_official_source": bool(official_hits),
                "official_publishers": sorted({publisher_of(article) for article in official_hits}),
                "published_at": max(
                    (str(article.get("published_at") or "") for article in articles_in_cluster),
                    default="",
                ),
                "primary_url": str(primary_hits[0].get("url")) if primary_hits else str(articles_in_cluster[0].get("url") or ""),
                "publisher_domains": publisher_domains,
            }
        )
    results.sort(
        key=lambda item: (
            {"verified": 0, "provisional": 1, "unreviewed": 2}.get(item["confidence"], 3),
            -item["articles_count"],
            item["published_at"],
        )
    )
    results.sort(key=lambda item: item["published_at"], reverse=True)
    results.sort(key=lambda item: {"verified": 0, "provisional": 1, "unreviewed": 2}.get(item["confidence"], 3))
    results.sort(key=lambda item: item["articles_count"], reverse=True)
    for index, item in enumerate(results):
        item["rank"] = index + 1
    return results


def numeric_claims(text: str) -> list[str]:
    """يستخرج الأرقام المذكورة في النص حتى يمكن التحقق من الأرقام.Status"""
    return re.findall(
        r"(?<!\w)(\d[\d,\.]*\s?(?:%|مليون|مليار|جنيه|دولار|درهم|ريال|٪|billion|million|trillion|bn|mn)?)",
        text or "",
    )


def market_consistency(clusters: list[dict[str, Any]], market: dict[str, Any]) -> list[dict[str, Any]]:
    """يقارن الأرقام الواردة في الأخبار مع بيانات السوق المباشرة."""
    findings: list[dict[str, Any]] = []
    fx = (market or {}).get("fx") or {}
    usd_egp = fx.get("usd_egp")
    symbols = (market or {}).get("symbols") or {}
    gold = symbols.get("gold") or {}
    oil = symbols.get("oil") or {}

    for cluster in clusters:
        text = " ".join([cluster.get("title", ""), *cluster.get("summaries", [])])
        numbers = numeric_claims(text)
        if not numbers:
            continue
        mentions_fx = any(token in text.lower() for token in ("جنيه", "dollar", "دولار", "egp", "exchange rate", "سعر الصرف"))
        mentions_gold = "gold" in text.lower() or "ذهب" in text
        mentions_oil = "oil" in text.lower() or "نفط" in text or "brent" in text.lower()
        check: dict[str, Any] = {"numbers": numbers[:6], "title": cluster.get("title", "")}
        if mentions_fx and usd_egp:
            check["market_reference"] = f"الدولار مقابل الجنيه ≈ {usd_egp} (المصدر: open.er-api.com)"
            check["market_value"] = usd_egp
        elif mentions_gold and gold.get("price"):
            check["market_reference"] = f"الذهب ≈ {gold['price']} {gold.get('currency') or ''} (المصدر: Yahoo Finance)"
            check["market_value"] = gold["price"]
        elif mentions_oil and oil.get("price"):
            check["market_reference"] = f"برنت ≈ {oil['price']} {oil.get('currency') or ''} (المصدر: Yahoo Finance)"
            check["market_value"] = oil["price"]
        if "market_reference" in check:
            check["confidence"] = cluster.get("confidence")
            findings.append(check)
    return findings
