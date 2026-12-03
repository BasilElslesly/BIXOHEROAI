"""تحليل إحصائي وأنماط واكتشاف إشارات في بيانات SIRA.

يشمل: توزيع المحتوى حسب الفئة، تكرار الكيانات، شدة الكلمات، مقارنة السوق،
وكشف الزيادة غير المعتادة في موضوع محدد (مقارنة بخط الأساس اليومي
المحفوظ في قاعدة المعرفة).
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .verification import STOPWORDS, normalize_title

CATEGORY_LABELS: dict[str, str] = {
    "egypt_economy": "اقتصاد مصر",
    "egypt_economy_ar": "اقتصاد مصر",
    "egypt_markets": "أسواق مصر وبورصة القاهرة",
    "egypt_macro": "المؤشر الاقتصادي المصري",
    "ai_tools_learning": "أدوات تعلّم ذكي وذكاء اصطناعي تطبيقي",
    "ai_tools_learning_ar": "أدوات تعلّم ذكي وذكاء اصطناعي تطبيقي",
    "ai_business": "أعمال الذكاء الاصطناعي والبنية التحتية",
    "business_ar": "أعمال وتجارة",
    "global_impact": "أخبار عالمية ذات أثر",
    "regional_impact": "استثمارات إقليمية",
    "technology_ai": "تكنولوجيا وذكاء اصطناعي",
    "technology_ai_ar": "تكنولوجيا وذكاء اصطناعي",
    "ai_research": "أبحاث ذكاء اصطناعي",
    "ml_research": "أبحاث تعلّم آلة",
    "nlp_research": "أبحاث معالجة لغة",
}

IMPACT_CHANNELS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("نفط", "oil", "crude", "opec", "brent"), "الطاقة والوقود المستورد"),
    (("دولار", "dollar", "usd", "egp", "exchange rate"), "سعر الصرف ومداخيل التحويلات"),
    (("فائدة", "fed", "interest rate", "central bank"), "السياسة النقدية وأسعار الفائدة"),
    (("بورصة", "egx", "egyptian exchange", "أسهم", "stock"), "أسواق المال المصرية"),
    (("قناة السويس", "suez"), "إيرادات قناة السويس والملاحة"),
    (("استثمار", "investment", "fdi", "استثمارات"), "التدفقات الاستثمارية"),
    (("تضخم", "inflation", "inflation", "prices", "غلاء"), "التضخم والأسعار"),
    (("قناة", "shipping", "سلاسل", "supply chain"), "سلاسل الإمداد والتجارة"),
    (("طاقة", "electricity", "gas", "solar", "renewable"), "الطاقة والكهرباء"),
    (("سياحة", "tourism", "سياحة"), "السياحة"),
)

ENTITY_PATTERN = re.compile(r"\b(?:[A-Z][\w&.\-]{2,}(?:\s+[A-Z][\w&.\-]{2,}){0,3}|[A-Z]{3,})\b")
ARABIC_ENTITY_HINT = re.compile(
    r"(?:البنك المركزي المصري|السوق المالية المصرية|الهيئة العامة للاستثمار|مجموعة|شركة|بنك|بورصة)"
)


def label_for(category: str) -> str:
    return CATEGORY_LABELS.get(category, "أخبار عامة")


def top_entities(texts: list[str], limit: int = 8) -> list[tuple[str, int]]:
    """كيانات مكررة عبر العناوين (تسمية تقريبية قابلة للمراجعة)."""
    counter: Counter[str] = Counter()
    for text in texts:
        normalized = normalize_title(text)
        for token in normalized.split():
            if len(token) > 2 and token not in STOPWORDS and not token.isdigit():
                counter[token] += 1
        for match in ENTITY_PATTERN.findall(text or ""):
            entity = match.strip()
            if len(entity) > 3 and entity.lower() not in STOPWORDS:
                counter[entity] += 1
    return counter.most_common(limit)


def intensity_signals(texts: list[str]) -> Counter[str]:
    """كلمات تدل على شدة أو خطر محتمل."""
    counter: Counter[str] = Counter()
    for text in texts:
        lowered = (text or "").lower()
        for keyword in (
            "ارتفاع", "قفزة", "crash", "surge", "plunge", "collapse", "record", "أزمة",
            "أزمة", "squeeze", "shock", "warning", "تحذير", "warning", "sanction",
            "عقوبات", "tariffs", "tariff", "رسوم", "احتجاز", "spike", "تراجع", "هبوط",
            "أرباح", "ارباح", "growth", "نمو", "profit", "أرباح",
        ):
            if keyword in lowered:
                counter[keyword] += 1
    return counter


def impact_channels(text: str) -> list[str]:
    lowered = (text or "").lower()
    matches: list[str] = []
    for keywords, channel in IMPACT_CHANNELS:
        if any(keyword.lower() in lowered for keyword in keywords):
            matches.append(channel)
    return matches


def category_distribution(clusters: list[dict[str, Any]]) -> dict[str, int]:
    counter: Counter[str] = Counter()
    for cluster in clusters:
        for category in cluster.get("categories") or []:
            counter[label_for(category)] += 1
    return dict(counter.most_common())


def confidence_distribution(clusters: list[dict[str, Any]]) -> dict[str, int]:
    counter: Counter[str] = Counter(cluster.get("confidence", "unreviewed") for cluster in clusters)
    return dict(counter)


def compare_with_baseline(
    current: dict[str, int],
    baseline: dict[str, int],
    threshold: float = 2.0,
) -> list[dict[str, Any]]:
    """يكشف ارتفاعًا غير معتاد في موضوع مقارنة بخط الأساس المحفوظ."""
    signals: list[dict[str, Any]] = []
    for label, count in current.items():
        previous = baseline.get(label, 0)
        if previous <= 0:
            continue
        ratio = count / previous
        if ratio >= threshold:
            signals.append(
                {
                    "label": label,
                    "current": count,
                    "baseline": previous,
                    "ratio": round(ratio, 2),
                }
            )
    signals.sort(key=lambda item: item["ratio"], reverse=True)
    return signals


EGYPT_HINTS = (
    "مصر", "egypt", "القاهرة", "طنطا", "الجنيه", "البورصة", "egx", "صندوق النقد",
    "البنك المركزي", "الاستثمار", "قناة السويس", "تونس", "مصرى", "gov.eg",
)


def relevance_score(cluster: dict[str, Any]) -> int:
    """ترتيب الأولوية للروايات: مصر أولًا، ثم الأثر المتوقع، ثمعدد المصادر."""
    text = " ".join([cluster.get("title", ""), *cluster.get("summaries", [])]).lower()
    score = 0
    if any(hint.lower() in text for hint in EGYPT_HINTS):
        score += 4
    score += min(3, len(impact_channels(text)))
    score += min(2, int(cluster.get("articles_count", 1)) - 1)
    if cluster.get("confidence") == "verified":
        score += 3
    elif cluster.get("confidence") == "provisional":
        score += 1
    return score


def prioritize(clusters: list[dict[str, Any]], limit: int = 14) -> list[dict[str, Any]]:
    """يعيد ترتيب الروايات حسب الأهمية لمصر والأعمال مع إبقاء الأقسام متوازنة.

    الأقسام التقنية تحصل على عدد أكبر، مع منع احتكار قسم واحد لعدد كبير من الروايات.
    """
    scored = sorted(clusters, key=lambda cluster: (-relevance_score(cluster), cluster.get("published_at", "")), reverse=False)
    buckets: dict[str, list[dict[str, Any]]] = {}
    for cluster in scored:
        label = label_for((cluster.get("categories") or ["عام"])[0])
        buckets.setdefault(label, []).append(cluster)
    caps = {"تكنولوجيا وذكاء اصطناعي": 4}
    selected: list[dict[str, Any]] = []
    for label, rows in buckets.items():
        selected.extend(rows[: caps.get(label, 5)])
    selected.sort(key=lambda cluster: (-relevance_score(cluster), cluster.get("published_at", "")), reverse=False)
    return selected[:limit]


def analyze(
    gathered: dict[str, Any],
    clusters: list[dict[str, Any]],
    baseline: dict[str, int] | None = None,
) -> dict[str, Any]:
    """يبني ملخص التحليل الكامل من البيانات المجمّعة."""
    news = gathered.get("news") or []
    research = gathered.get("research") or []
    market = gathered.get("market") or {}
    weather = gathered.get("weather") or {}

    cluster_titles = [cluster.get("title", "") for cluster in clusters]
    cluster_texts = [" ".join([cluster.get("title", ""), *cluster.get("summaries", [])]) for cluster in clusters]

    category_counts = category_distribution(clusters)
    confidence_counts = confidence_distribution(clusters)
    entities = top_entities(cluster_titles + [paper.get("title", "") for paper in research])
    intensity = intensity_signals(cluster_texts)
    channels: Counter[str] = Counter()
    for text in cluster_texts:
        for channel in impact_channels(text):
            channels[channel] += 1

    signals = compare_with_baseline(category_counts, baseline or {})

    return {
        "generated_at": gathered.get("collected_at"),
        "clusters_count": len(clusters),
        "news_count": len(news),
        "research_count": len(research),
        "category_distribution": category_counts,
        "confidence_distribution": confidence_counts,
        "top_entities": entities,
        "intensity_keywords": intensity.most_common(8),
        "impact_channels": channels.most_common(8),
        "unusual_signals": signals,
        "market": market,
        "weather": weather,
        "source_errors": gathered.get("source_errors") or [],
    }
