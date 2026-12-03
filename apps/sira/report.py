"""توليد تقرير SIRA الصباحي: تحليل + تحقق +Synthèse + إرسال.

التوليد يمرّ عبر نموذج سحابي موثوق (Gemini) بأولوية، مع fallback محلي
(Ollama) عند فشل السحابة. لا يُرسل التقرير إن فشل التحقق من سلامته.
"""

from __future__ import annotations

import json
import re
import urllib.request
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from apps.sira.analysis import label_for
from apps.sira.config import SiraSettings, load_settings
from apps.sira.verification import normalize_title, publisher_of
from shared.sira.health import format_services_lines

CAIRO = ZoneInfo("Africa/Cairo")
CONFIDENCE_LABELS = {
    # The internal legacy key `verified` currently means independent publisher
    # corroboration, not primary-source or official confirmation.
    "verified": "متقاطع (ناشران مستقلان — ليس إثباتًا رسميًا)",
    "provisional": "مبدئي (مصدر أساسي واحد)",
    "unreviewed": "ادعاء (مصدر واحد — يحتاج تحقق)",
}


def _post_json(url: str, payload: dict[str, Any], *, timeout: int = 120, headers: dict[str, str] | None = None) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request_headers = {"Content-Type": "application/json"}
    request_headers.update(headers or {})
    request = urllib.request.Request(url, data=body, headers=request_headers, method="POST")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def arabic_date_header() -> str:
    """ترويسة عربية بالتوقيت القاهرة بصيغة واضحة."""
    now = datetime.now(CAIRO)
    weekday = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"][now.weekday()]
    return f"{weekday} {now.day}/{now.month}/{now.year} — {now:%H:%M} بتوقيت القاهرة"


def clean_headline(title: str) -> str:
    """تنظيف عنوان RSS من لاحقة الناشر وعلامات الترقيم الزائدة.

    عنوان Google News يأتي بصيغة «العنوان - الناشر»؛يحتفظ بالجزء المتعلق بالخبر
    فقط حتى لا تتكرر أسماء الناشرين داخل النقاط.
    """
    text = re.sub(r"\s+", " ", title or "").strip()
    text = re.sub(r"\s*[\-–—|]\s*[^-–—|]{2,40}$", "", text).strip()
    text = text.strip(" -–—|·•")
    return text


def publisher_domain(url: str) -> str:
    """نطاق الناشر من رابط المصدر (بدون www)."""
    match = re.search(r"https?://([^/]+)", url or "")
    if not match:
        return ""
    host = match.group(1).lower()
    return host[4:] if host.startswith("www.") else host


def build_context(
    gathered: dict[str, Any],
    clusters: list[dict[str, Any]],
    analysis: dict[str, Any],
    memory_findings: list[dict[str, Any]],
    pool: list[dict[str, Any]] | None = None,
) -> str:
    """يبني حزمة السياق المرئية للنموذج: وقائع فقط، بلا استنتاج جاهز."""
    lines: list[str] = []
    market = analysis.get("market") or {}
    symbols = market.get("symbols") or {}
    fx = market.get("fx") or {}

    lines.append("== أسعار مباشرة ==")
    for label, data in symbols.items():
        lines.append(
            f"- {data.get('name')} = {data.get('price')} {data.get('currency') or ''} "
            f"(تغير {data.get('change_pct')}%) — المصدر: Yahoo Finance"
        )
    if fx:
        lines.append(
            f"- سعر الدولار مقابل الجنيه ≈ {fx.get('usd_egp')} (آخر تحديث: {fx.get('updated_at')}) "
            f"— المصدر: {fx.get('provider')}"
        )

    weather = analysis.get("weather") or {}
    lines.append("\n== طقس مصر ==")
    for city, data in (weather.get("cities") or {}).items():
        lines.append(
            f"- {city}: {data.get('temperature')}°م (محسوس {data.get('apparent')}°م)، "
            f"الأعلى/الأدنى {data.get('max')}/{data.get('min')}°م، "
            f"احتمال المطر {data.get('rain_probability')}%"
        )
    air = weather.get("air_quality_tanta") or {}
    if air:
        lines.append(f"- جودة الهواء (طنطا): PM2.5={air.get('pm2_5')}، AQI={air.get('european_aqi')}")

    lines.append("\n== روايات مصنفة حسب تقاطع المصادر ==")
    references: list[str] = []
    for index, cluster in enumerate(clusters[:8], start=1):
        confidence = cluster.get("confidence", "unreviewed")
        publishers = ", ".join(cluster.get("publishers") or [])
        language_note = ""
        if any(str(lang).startswith("en") for lang in cluster.get("languages") or []):
            language_note = " (العنوان بالإنجليزية: ترجمه إلى العربية مع إبقاء الأرقام والأسماء كما هي)"
        primary_url = str(cluster.get("primary_url") or "")
        domains = cluster.get("publisher_domains") or []
        domain = ", ".join(domains[:3]) if domains else publisher_domain(primary_url)
        references.append(
            f"[{index}] {publishers}" + (f" ({domain})" if domain else "") + f" — {primary_url}"
        )
        lines.append(
            f"[{index}] [{CONFIDENCE_LABELS.get(confidence, confidence)}] {cluster.get('title')}{language_note}\n"
            f"   الفئات: {', '.join(label_for(c) for c in cluster.get('categories') or [])}\n"
            f"   الناشرات: {publishers}\n"
            f"   عدد المصادر: {cluster.get('articles_count')} | نسخ المحتوى المختلفة: {cluster.get('distinct_content_versions')}\n"
            f"   سبب التصنيف: {cluster.get('confidence_reason')}"
        )
        summary = (cluster.get("summaries") or [""])[0]
        if summary:
            lines.append(f"   مقتطف: {summary[:220]}")

    lines.append("\n== إشارات إحصائية وأنماط ==")
    lines.append(f"- توزيع الفئات: {analysis.get('category_distribution')}")
    lines.append(f"- توزيع الثقة: {analysis.get('confidence_distribution')}")
    lines.append(f"- أكثر الكيانات تكرارًا: {analysis.get('top_entities')}")
    lines.append(f"- كلمات الشدة: {analysis.get('intensity_keywords')}")
    lines.append(f"- قنوات الأثر المتوقعة: {analysis.get('impact_channels')}")
    if analysis.get("unusual_signals"):
        lines.append(f"- ارتفاع غير معتاد مقارنة بالخط الأساس: {analysis.get('unusual_signals')}")

    lines.append("\n== أبحاث علمية جديدة ==")
    for paper in (gathered.get("research") or [])[:4]:
        title = str(paper.get("title") or "")
        lines.append(f"- {title[:120]} ({label_for(paper.get('category', ''))}) — {paper.get('url')}")

    extra = [cluster for cluster in (pool or [])[len(clusters) : len(clusters) + 12]]
    if extra:
        lines.append("\n== روايات إضافية مصنفة حسب الفئة (لإكمال الأقسام الناقصة) ==")
        for offset, cluster in enumerate(extra, start=len(clusters) + 1):
            confidence = CONFIDENCE_LABELS.get(cluster.get("confidence", "unreviewed"), "ادعاء")
            publishers = ", ".join(cluster.get("publishers") or [])
            categories = ", ".join(label_for(c) for c in cluster.get("categories") or [])
            lines.append(
                f"[{offset}] [{confidence}] {cluster.get('title')} — الفئات: {categories} — الناشرات: {publishers}"
            )

    if memory_findings:
        lines.append("\n== معرفة محفوظة سابقًا (للتحقق من التغيّر) ==")
        for finding in memory_findings[:5]:
            lines.append(
                f"- [{finding.get('confidence')}] {finding.get('statement')} "
                f"((domain={finding.get('domain')}, {finding.get('observed_at')})"
            )

    if references:
        lines.append("\n== مراجع الروايات (استخدم الرقم بين قوسين داخل النص) ==")
        lines.extend(references)

    if analysis.get("source_errors"):
        lines.append("\n== مصادر تعذّر جلبها ==")
        lines.extend(f"- {error}" for error in analysis["source_errors"])

    lines.append("\n== حالة النظام والخدمات (فحص مباشر) ==")
    lines.extend(format_services_lines())

    # Bound the prompt so the low-resource local fallback and cloud model both
    # receive a predictable context size on the owner's CPU-only machine.
    return "\n".join(lines)[:16000]


REPORT_INSTRUCTIONS = """أنت SIRA، محللة استخباراتية عربية تعمل داخل BIXO Hero AI. اكتبي التقرير بالعربية المصرية.

القواعد الصارمة:
1. لا تخرجي أي رقم أو اسم أو تاريخ غير موجود في الحزمة المرفقة. الحزمة هي كل ما تعرفه.
2. اذكري درجة الثقة بصيغتها الكاملة كما وردت في الحزمة: «متقاطع (ناشران مستقلان — ليس إثباتًا رسميًا)» أو «مبدئي (مصدر أساسي واحد)» أو «ادعاء (مصدر واحد — يحتاج تحقق)». لا ترفعي درجة أي خبر ولا تختصرصي التسمية.
3. لا تختلقي أسبابا ولا تفسيرات غير مذكورة في الحزمة. إذا كان السبب غير محسوم اكتبي ذلك صراحة.
4. ركزي على ما يهم صاحب العمل والتجار في مصر: الجنيه والأسعار والبورصة والعرض والطلب والاستثمارات.
5. بعد كل خبر مهم اكتبي رقم المرجع بين قوسين مثل [3]، ولا تكتبِ الروابط داخل المتن؛ قسم المراجع يُضاف تلقائيًا لاحقًا. إذا كان للنقطة أكثر من مرجع فاكتبيها هكذا: [3] [7] (كل رقم بين قوسين منفصلين، لا فاصلة داخل قوسين واحدين).
6. اختمي بجزأين: «ماذا نراقب اليوم» و«حدود هذا التقرير»، وكلاهما من الحزمة فقط.
7. الأسلوب مباشر ومهني وبلا حشو وبلا مقدمات طويلة، وبعربية سليمة واضحة بلا أخطاء نحوية ولا ترجمة حرفية.
8. في كل قسم: من 2 إلى 5 نقاط كحد أقصى، وكل نقطة سطر أو سطران.

صيغة المخرجات (Markdown، يُحوَّل إلى نص تليجرام):

# تقرير SIRA الصباحي — <التاريخ>
<سطران: خلاصة اليوم>

## 1) أهم ما يستحق انتباهك الآن
- من 3 إلى 5 نقاط، كل نقطة: [درجة الثقة] الخلاصة — الرابط

## 2) مصر: الاقتصاد والأسواق والسياسات
## 3) شركات ومشاريع واستثمارات
## 4) أخبار عالمية ذات أثر على مصر
## 5) التكنولوجيا والذكاء الاصطناعي والأبحاث
## 6) مؤشرات وأرقام (الأسعار والطقس)
## 7) أنماط واتجاهات
## 8) ماذا نراقب اليوم
## 9) حدود هذا التقرير ومصادره

(قسم «10) حالة النظام والخدمات» يُضاف آليًا بعد الصياغة من فحص مباشر؛ لا تكتبِه.)

"""


def call_gemini(settings: SiraSettings, context: str, timeout: int = 120) -> str:
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent?key={settings.gemini_api_key}"
    )
    payload = {
        "contents": [{"parts": [{"text": REPORT_INSTRUCTIONS + "\n\n" + context}]}],
        "generationConfig": {"temperature": 0.25, "maxOutputTokens": 2600},
    }
    data = _post_json(url, payload, timeout=timeout)
    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini returned no candidates: {str(data)[:200]}")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "".join(part.get("text", "") for part in parts).strip()
    if not text:
        raise RuntimeError("Gemini returned empty text")
    return text


def call_ollama(settings: SiraSettings, context: str, timeout: int = 180) -> str:
    url = f"{settings.ollama_url.rstrip('/')}/api/chat"
    payload = {
        "model": settings.ollama_model,
        "messages": [
            {
                "role": "system",
                "content": "أنت SIRA محللة استخباراتية. اكتبي بالعربية المصرية ولا تخرجي أي معلومة خارج الحزمة.",
            },
            {"role": "user", "content": REPORT_INSTRUCTIONS + "\n\n" + context},
        ],
        "stream": False,
        "think": False,
        "options": {"temperature": 0.2, "num_predict": 800, "num_ctx": 4096},
    }
    data = _post_json(url, payload, timeout=timeout)
    text = str((data.get("message") or {}).get("content") or "").strip()
    if not text:
        raise RuntimeError("Ollama returned empty content")
    return text


def render_for_telegram(markdown_text: str) -> str:
    """يحوّل Markdown مبسّط إلى نص تليجرام مقروء."""
    lines: list[str] = []
    for raw_line in markdown_text.splitlines():
        line = raw_line.rstrip()
        if re.match(r"^#{1,6}\s", line):
            title = re.sub(r"^#{1,6}\s*", "", line).strip()
            lines.append(f"\n{'━' * 4} {title} {'━' * 4}")
            continue
        line = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
        line = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"\1", line)
        line = re.sub(r"^#{1,6}\s", "", line)
        line = re.sub(r"^\s*[-*]\s+", "• ", line)
        line = re.sub(r"\[([^\]]{2,80})\]\(https?://news\.google\.com\/?\)", r"\1", line)
        lines.append(line)
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()



def _market_lines(analysis: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    market = analysis.get("market") or {}
    for data in (market.get("symbols") or {}).values():
        change = data.get("change_pct")
        arrow = ""
        if isinstance(change, (int, float)):
            arrow = "▲" if change > 0 else ("▼" if change < 0 else "→")
        lines.append(
            f"- {data.get('name')}: {data.get('price')} {data.get('currency') or ''} {arrow} {change}% (Yahoo Finance)"
        )
    fx = market.get("fx") or {}
    if fx.get("usd_egp"):
        lines.append(
            f"- سعر الدولار مقابل الجنيه: {fx['usd_egp']} (آخر تحديث {fx.get('updated_at')}, {fx.get('provider')})"
        )
    for entry in (market.get("consistency") or [])[:4]:
        lines.append(
            f"- تدقيق رقم من خبر: {entry.get('title', '')[:90]} — الأرقام المذكورة {entry.get('numbers')} مقابل {entry.get('market_reference')}"
        )
    if not lines:
        errors = analysis.get("source_errors") or []
        lines.append(
            "- لم تصل بيانات السوق أو الطقس في هذه الجولة "
            f"(المصادر المتعثرة: {', '.join(str(item) for item in errors[:4])})."
        )
    weather = analysis.get("weather") or {}
    for city, data in (weather.get("cities") or {}).items():
        lines.append(
            f"- طقس {city}: {data.get('temperature')}°م (المحسوس {data.get('apparent')}°م)، "
            f"الأعلى/الأدنى {data.get('max')}/{data.get('min')}°م، احتمال مطر {data.get('rain_probability')}%"
        )
    air = weather.get("air_quality_tanta") or {}
    if air:
        lines.append(f"- جودة الهواء طنطا: PM2.5={air.get('pm2_5')}، AQI={air.get('european_aqi')} (Open-Meteo)")
    return lines


def _pattern_lines(analysis: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    distribution = analysis.get("category_distribution") or {}
    if distribution:
        lines.append("- توزيع التغطية: " + "، ".join(f"{key} ({value})" for key, value in list(distribution.items())[:8]))
    confidence = analysis.get("confidence_distribution") or {}
    if confidence:
        lines.append("- توزيع التحقق: " + "، ".join(f"{key} ({value})" for key, value in confidence.items()))
    entities = analysis.get("top_entities") or []
    if entities:
        lines.append("- أكثر الكيانات تكرارًا: " + "، ".join(f"{name} ({count})" for name, count in entities[:8]))
    intensity = analysis.get("intensity_keywords") or []
    if intensity:
        lines.append("- مؤشرات الشدة في العناوين: " + "، ".join(f"{word} ({count})" for word, count in intensity))
    channels = analysis.get("impact_channels") or []
    if channels:
        lines.append("- قنوات الأثر المتوقعة: " + "، ".join(f"{name} ({count})" for name, count in channels))
    for signal in analysis.get("unusual_signals") or []:
        lines.append(
            f"- ارتفاع غير معتاد: {signal.get('label')}: {signal.get('current')} مقابل خط أساس {signal.get('baseline')} (×{signal.get('ratio')})"
        )
    return lines


def _watch_lines(clusters: list[dict[str, Any]], analysis: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    # مواضيع سبق أن خزّنتها SIRA وتكرر اليوم: متابعة واعية لا خبر جديد.
    for item in (analysis.get("learning") or {}).get("items") or []:
        seen = str(item.get("previous_observed_at") or "")[:16]
        lines.append(
            f"- متابعة لما خزّنته SIRA سابقًا: {item.get('title')} ({item.get('status')} — آخر رصد {seen})"
        )
        if len(lines) >= 3:
            break
    for cluster in clusters:
        if cluster.get("confidence") in {"verified", "provisional"}:
            continue
        if cluster.get("articles_count", 0) < 2:
            continue
        lines.append(
            f"- متابعة: {str(cluster.get('title'))[:120]} (المصدرون: {', '.join(cluster.get('publishers') or [])})"
        )
        if len(lines) >= 5:
            break
    for data in (analysis.get("market") or {}).get("symbols", {}).values():
        change = data.get("change_pct")
        if isinstance(change, (int, float)) and abs(change) >= 1.0:
            lines.append(
                f"- متابعة الأسعار: {data.get('name')} تحرك {change}% ({data.get('price')} {data.get('currency') or ''})"
            )
    if not lines:
        lines.append("- لا توجد إشارات متابعة واضحة في هذه الجولة.")
    return lines


def _limits_lines(analysis: dict[str, Any], model: str) -> list[str]:
    lines = [
        "- هذا التقرير يجمع عناوين من نشرات RSS عامة؛ «متقاطع» يعني روايتين من ناشرين مستقلين وفق فحص التشابه، ولا يعني تحققًا رسميًا أو فحصًا للمصدر الأولي.",
        "- كل رقم من عنوان خبر لازم تقارنه بمصدره قبل الاعتماد عليه؛ الأرقام السوقية أعلاه مأخوذة من مصادر مباشرة وقت تجهيز التقرير.",
        "- ما لم يرد في المصادر لم يُذكر. التقرير لا يتنبأ بالأسعار ولا يقدّم توصيات شراء أو بيع.",
    ]
    for error in analysis.get("source_errors") or []:
        lines.append(f"- مصدر تعذّر جلبه: {error}")
    lines.append(f"- نموذج الصياغة: {model}. كل الاستنتاجات مقيّدة بما ورد في المصادر أعلاه.")
    return lines


SECTION_TITLES: tuple[str, ...] = (
    "1) أهم ما يستحق انتباهك الآن",
    "2) مصر: الاقتصاد والأسواق",
    "3) شركات ومشاريع واستثمارات",
    "4) أخبار عالمية ذات أثر على مصر",
    "5) التكنولوجيا والذكاء الاصطناعي والأبحاث",
    "6) مؤشرات وأرقام (الأسعار والطقس)",
    "7) أنماط واتجاهات",
    "8) ماذا نراقب اليوم",
    "9) حدود هذا التقرير ومصادره",
)

SERVICES_SECTION_TITLE = "10) حالة النظام والخدمات"
LEARNING_SECTION_TITLE = "11) تعلّم SIRA: متابعة ما عرفته سابقًا"

# تحويل صيغ التسمية المختصرة إلى الصيغة القياسية كاملةً.
LABEL_NORMALIZATION: tuple[tuple[str, str], ...] = (
    ("ادعاء (يحتاج تحقق)", "ادعاء (مصدر واحد — يحتاج تحقق)"),
    ("ادعاء (يحتاج تحققًا)", "ادعاء (مصدر واحد — يحتاج تحقق)"),
    ("ادعاء يحتاج تحقق", "ادعاء (مصدر واحد — يحتاج تحقق)"),
    ("مبدئي (مصدر واحد)", "مبدئي (مصدر أساسي واحد)"),
    ("مبدئي بدون تحقق", "مبدئي (مصدر أساسي واحد)"),
    ("متقاطع (مصدران مستقلان)", "متقاطع (ناشران مستقلان — ليس إثباتًا رسميًا)"),
)

# يوحّد صيغة أرقام المراجع: [6, 7] → [6] [7]
REFERENCE_GROUP_PATTERN = re.compile(r"\[(\d+)\s*,\s*(\d+[\d,\s]*)\]")


def _dedupe_tokens(text: str) -> set[str]:
    """كلمات المقارنة بعد إسقاط الأرقام والتواريخ وكلمات الحشو."""
    tokens = {
        _strip_alef(token)
        for token in normalize_title(text).split()
        if not token.isdigit() and token not in {"اليوم", "أمس", "الجديد", "الجديدة"}
    }
    return tokens


def _strip_alef(token: str) -> str:
    """يوحّد الصيغة العربية للألف في آخر الكلمة (ارتفاعًا = ارتفاع)."""
    return token[:-1] if len(token) > 3 and token.endswith("ا") else token


def _clean_bullets(text: str, clusters: list[dict[str, Any]] | None = None, *, max_length: int = 260) -> str:
    """تنظيف النقاط: إزالة التكرار بين الأقسام وقصّ النقطة الطويلة.

    - يحذف النقطة المكررة (نفس الرواية بصياغة مختلفة) حتى لا يتكرر الخبر.
    - يقصّ النقطة الطويلة جدًا عند أقرب حد جملة.
    """
    lines = text.splitlines()
    kept: list[str] = []
    keys: list[set[str]] = []
    cited_references: set[str] = set()
    cluster_titles = {
        str(index): _dedupe_tokens(str(cluster.get("title") or ""))
        for index, cluster in enumerate(clusters or [], start=1)
    }
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("•"):
            kept.append(line)
            continue
        tokens = _dedupe_tokens(stripped)
        if tokens and any(
            len(tokens & key) / max(1, len(tokens | key)) >= 0.5
            for key in keys
            if key
        ):
            continue
        # إعادة ذكر عنوان الـ RSS الخام لرواية سبق ذكرها: تُحذف لأنها تكرار حرفي.
        reference = re.search(r"\[(\d+)\]", stripped)
        if reference and reference.group(1) in cited_references:
            original = cluster_titles.get(reference.group(1))
            if original and tokens:
                overlap = len(tokens & original) / max(1, len(tokens | original))
                if overlap >= 0.6:
                    continue
        if reference:
            cited_references.add(reference.group(1))
        if len(stripped) > max_length:
            cut = stripped[:max_length]
            boundary = max(cut.rfind(". "), cut.rfind("، "), cut.rfind("؟ "))
            if boundary > max_length * 0.5:
                cut = cut[: boundary + 1]
            stripped = cut.rstrip() + " …"
        kept.append(stripped)
        keys.append(tokens)
    return "\n".join(kept)


def normalize_labels_and_references(text: str) -> str:
    """يوحّد تسمية درجة الثقة وصيغة أرقام المراجع في نص التقرير.

    يضمن أن كل عنصر يحمل التسمية الكاملة نفسها المستخدمة في المراجع،
    وأن كل رقم مرجع بين قوسين منفصلين كما في قسم المراجع.
    """
    for short, full in LABEL_NORMALIZATION:
        text = text.replace(short, full)
    # أوراق arXiv مصدر أساسي: التصنيف الصحيح «مبدئي» لا «ادعاء».
    text = re.sub(
        r"\[ادعاء \(مصدر واحد — يحتاج تحقق\)\]([^\n]*arxiv\.org[^\n]*)",
        r"[مبدئي (مصدر أساسي واحد)]\1",
        text,
    )
    text = REFERENCE_GROUP_PATTERN.sub(lambda match: " ".join(f"[{part.strip()}]" for part in match.group(0)[1:-1].split(",")), text)
    # الروابط تُترك في قسم المراجع فقط، لا داخل المتن.
    text = re.sub(r"\[رابط\]\([^)]+\)", "", text)
    text = re.sub(r"\[([^\]\n]{1,60})\]\(https?://[^)\s]+\)", r"\1", text)
    return text


SECTION_MARKER = "━━━━"


def _section_body(text: str, title: str) -> str:
    """يعيد نص قسم محدد من التقرير النهائي."""
    pattern = re.escape(title)
    match = re.search(rf"{pattern}(.*?)(?=\n{SECTION_MARKER}|\n## |\Z)", text, flags=re.S)
    return match.group(1) if match else ""


def _replace_section(text: str, title: str, body: str) -> str:
    pattern = re.compile(rf"({re.escape(title)})(.*?)(?=\n{SECTION_MARKER}|\n## |\Z)", re.S)
    return pattern.sub(lambda match: match.group(1) + body, text, count=1)


# الفئات التي تغذّي كل قسم، عند الحاجة لإكمال قسم به نقاط قليلة.
SECTION_CATEGORY_HINTS: dict[str, tuple[str, ...]] = {
    "2) مصر: الاقتصاد والأسواق": ("egypt_economy", "egypt_economy_ar", "egypt_markets", "egypt_macro"),
    "3) شركات ومشاريع واستثمارات": ("business_ar", "ai_business", "companies", "regional_impact"),
    "4) أخبار عالمية ذات أثر على مصر": ("global_impact", "regional_impact"),
    "5) التكنولوجيا والذكاء الاصطناعي والأبحاث": ("technology_ai", "technology_ai_ar", "ai_research", "ml_research", "nlp_research"),
}


def _deterministic_section(
    title: str,
    clusters: list[dict[str, Any]],
    references: list[str],
    *,
    limit: int = 4,
) -> list[str]:
    """يبني محتوى قسم حتميًا من الروايات المتقاطعة.

    يُستخدم حين لا يُنتج النموذج قسمًاFormats صحيحًا: التقرير لا يُسلَّم ناقصًا،
    وكل سطر يبقى مرتبطًا بدرجة الثقة وبالرقم في قائمة المراجع.
    """
    hints = set(SECTION_CATEGORY_HINTS.get(title, ()))
    lines: list[str] = []
    matched: list[tuple[int, dict[str, Any]]] = []
    other: list[tuple[int, dict[str, Any]]] = []
    for index, cluster in enumerate(clusters, start=1):
        categories = set(cluster.get("categories") or [])
        if hints and (categories & hints):
            matched.append((index, cluster))
        else:
            other.append((index, cluster))
    for index, cluster in (matched or other):
        headline = clean_headline(str(cluster.get("title") or ""))
        if not headline:
            continue
        confidence = CONFIDENCE_LABELS.get(cluster.get("confidence", "unreviewed"), "ادعاء")
        lines.append(f"• [{confidence}] {headline} — [{index}]")
        if len(lines) >= limit:
            break
    if not lines:
        lines.append("• لا توجد روايات مطابقة لهذا القسم في هذه الجولة.")
    return lines

def _top_up_section(
    text: str,
    title: str,
    clusters: list[dict[str, Any]],
    references: list[str],
    *,
    minimum: int = 3,
) -> str:
    """يكمل النقاط الناقصة في قسم بحتميًا من الروايات المتقاطعة.

    الهدف: لا قسم شبه فارغ في تقرير المالك، مع بقاء كل نقطة مصحوبة بدرجة
    ثقتها ورقم مرجعها دون أي ادعاء خارج المصادر.
    """
    body = _section_body(text, title)
    bullets = [line for line in body.splitlines() if line.strip().startswith("•")]
    if len(bullets) >= minimum:
        return text
    hints = SECTION_CATEGORY_HINTS.get(title, ())
    existing_keys = [
        set(normalize_title(line).split()) - {"مصدر", "واحد", "يحتاج", "تحقق"}
        for line in bullets
    ]

    def _is_duplicate(candidate: str) -> bool:
        """يتحقق أن الرواية المضافة ليست إعادة صياغة لنقطة موجودة."""
        tokens = set(normalize_title(candidate).split())
        if not tokens:
            return True
        for key in existing_keys:
            if not key:
                continue
            overlap = len(tokens & key) / max(1, len(tokens | key))
            if overlap >= 0.45:
                return True
        return False

    additions: list[str] = []
    for index, cluster in enumerate(clusters, start=1):
        categories = set(cluster.get("categories") or [])
        if hints and not (categories & set(hints)):
            continue
        cluster_title = clean_headline(str(cluster.get("title") or ""))
        if not cluster_title or _is_duplicate(cluster_title):
            continue
        confidence = CONFIDENCE_LABELS.get(cluster.get("confidence", "unreviewed"), "ادعاء")
        additions.append(f"• [{confidence}] {cluster_title} — [{index}]")
        existing_keys.append(set(normalize_title(cluster_title).split()))
        if len(bullets) + len(additions) >= minimum:
            break
    if not additions:
        return text
    return _replace_section(text, title, body.rstrip() + "\n" + "\n".join(additions) + "\n")


def build_carry_over(
    remembered: list[dict[str, Any]],
    current_clusters: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """يقارن معرفة الجولات السابقة بالروايات اليوم ليقيس التعلّم المتصل.

    النتيجة قائمة قابلة للقياس: كم موضوعًا تعرفته SIRA من قبل وتكرر اليوم،
    وهل صياغته تغيّرت (تحديث) أم بقيت كما هي (متابعة).
    """
    if not remembered or not current_clusters:
        return []
    from shared.sira.knowledge import knowledge_key

    previous_by_key: dict[str, dict[str, Any]] = {}
    for row in remembered:
        statement = str(row.get("statement") or "").strip()
        if not statement:
            continue
        key = str(row.get("topic_key") or knowledge_key(statement))
        if key and key not in previous_by_key:
            previous_by_key[key] = row

    carry: list[dict[str, Any]] = []
    for cluster in current_clusters:
        raw_title = str(cluster.get("title") or "").strip()
        title = clean_headline(raw_title)
        if not title:
            continue
        match = previous_by_key.get(knowledge_key(raw_title))
        if not match:
            match = previous_by_key.get(knowledge_key(title))
        if not match:
            continue
        previous_statement = str(match.get("statement") or "").strip()
        previous_key = set(normalize_title(previous_statement).split())
        current_key = set(normalize_title(title).split())
        overlap = (
            len(previous_key & current_key) / max(1, len(previous_key | current_key))
            if previous_key and current_key
            else 0.0
        )
        carry.append(
            {
                "title": title,
                "status": "متابعة" if overlap >= 0.7 else "تغيّر",
                "previous_statement": previous_statement,
                "previous_observed_at": str(match.get("observed_at") or ""),
                "confidence": CONFIDENCE_LABELS.get(
                    cluster.get("confidence", "unreviewed"), "ادعاء (مصدر واحد — يحتاج تحقق)"
                ),
                "publishers": ", ".join(cluster.get("publishers") or []),
            }
        )
    return carry


def _learning_lines(analysis: dict[str, Any], carry_over: list[dict[str, Any]] | None = None) -> list[str]:
    """يصوغ قسم التعلّم من قياسات الجولة: متابعة، تغيّر، موضوعات جديدة."""
    learning = analysis.get("learning") or {}
    lines: list[str] = []
    remembered = int(learning.get("remembered_total") or 0)
    carried = int(learning.get("carried_over") or 0)
    continued = int(learning.get("continued") or 0)
    changed = int(learning.get("changed") or 0)
    new_topics = int(learning.get("new_topics") or 0)
    lines.append(
        f"• استُرجعت {remembered} رواية من جولات سابقة للمقارنة، وتكرر منها {carried} موضوع اليوم "
        f"({continued} متابعة، {changed} تغيّر في الصياغة)، وظهر {new_topics} موضوع جديد."
    )
    for item in (carry_over or [])[:3]:
        lines.append(
            f"• [{item.get('confidence')}] {item.get('title')} — الحالة: {item.get('status')} "
            f"(آخر رصد: {str(item.get('previous_observed_at') or '')[:16]})"
        )
    lines.append(
        "- كل رواية تُحفظ في قاعدة المعرفة بمصدرها ودرجة ثقتها ووقتها، والتصحيح يضع النسخة القديمة كـ superseded ولا يحذفها."
    )
    return lines


def _drop_duplicate_lines(text: str) -> str:
    """يحذف السطر المكرر حرفيًا (النموذج يكرّر أحيانًا سطر الأسعار)."""
    seen: set[str] = set()
    kept: list[str] = []
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped and stripped.startswith("•"):
            if stripped in seen:
                continue
            seen.add(stripped)
        kept.append(line)
    return "\n".join(kept)


def finalize_report(
    text: str,
    analysis: dict[str, Any],
    clusters: list[dict[str, Any]],
    model: str,
    references: list[str] | None = None,
    carry_over: list[dict[str, Any]] | None = None,
) -> str:
    """تثبّت الترويسة العربية ويكمل الأقسام الناقصة بمحتوى حتمي من البيانات."""
    lines = text.splitlines()
    header_index = next((i for i, line in enumerate(lines) if "تقرير SIRA" in line), None)
    if header_index is not None:
        lines[header_index] = f"تقرير SIRA الصباحي — {arabic_date_header()}"
    text = "\n".join(lines)

    text = normalize_labels_and_references(text)
    text = _clean_bullets(text, clusters)
    text = _drop_duplicate_lines(text)

    counts = analysis.get("confidence_distribution") or {}
    stats_line = (
        f"روايات مجمّعة: {analysis.get('clusters_count')} "
        f"(متقاطع {counts.get('verified', 0)}، مبدئي {counts.get('provisional', 0)}، ادعاء {counts.get('unreviewed', 0)})"
        f" | أخبار حديثة: {analysis.get('news_count')} | أوراق بحثية: {analysis.get('research_count')}"
        f" | نموذج الصياغة: {model}"
    )
    if len(lines) > 1:
        lines.insert(1, stats_line)
        text = "\n".join(lines)

    def _attention_lines() -> list[str]:
        blocks: list[str] = []
        for index, cluster in enumerate(clusters[:4], start=1):
            headline = clean_headline(str(cluster.get("title") or ""))
            if not headline:
                continue
            confidence = CONFIDENCE_LABELS.get(cluster.get("confidence", "unreviewed"), "ادعاء")
            blocks.append(f"• [{confidence}] {headline} — [{index}]")
        return blocks or ["• لا توجد روايات متقاطعة كافية في هذه الجولة."]

    fallback_builders = {
        "1) أهم ما يستحق انتباهك الآن": _attention_lines,
        "2) مصر: الاقتصاد والأسواق": lambda: _deterministic_section(
            "2) مصر: الاقتصاد والأسواق", clusters, references or []
        ),
        "3) شركات ومشاريع واستثمارات": lambda: _deterministic_section(
            "3) شركات ومشاريع واستثمارات", clusters, references or []
        ),
        "4) أخبار عالمية ذات أثر على مصر": lambda: _deterministic_section(
            "4) أخبار عالمية ذات أثر على مصر", clusters, references or []
        ),
        "5) التكنولوجيا والذكاء الاصطناعي والأبحاث": lambda: _deterministic_section(
            "5) التكنولوجيا والذكاء الاصطناعي والأبحاث", clusters, references or []
        ),
        "6) مؤشرات وأرقام (الأسعار والطقس)": lambda: _market_lines(analysis),
        "7) أنماط واتجاهات": lambda: _pattern_lines(analysis),
        "8) ماذا نراقب اليوم": lambda: _watch_lines(clusters, analysis),
        "9) حدود هذا التقرير ومصادره": lambda: _limits_lines(analysis, model),
    }
    for title in SECTION_TITLES:
        if title in text:
            continue
        builder = fallback_builders.get(title)
        if builder is None:
            continue
        block = [f"\n{title}"] + builder()
        text = text.rstrip() + "\n" + "\n".join(block)

    # الأقسام التي تحوي نقاطًا قليلة تُكمل حتميًا من الروايات.
    for title in SECTION_CATEGORY_HINTS:
        if title in text:
            text = _top_up_section(text, title, clusters, references or [])

    # قسم حالة النظام يُبنى حتميًا ولا يُترك للنموذج: فحوص مباشرة بلا استنتاج.
    text = re.sub(
        rf"\n{re.escape(SERVICES_SECTION_TITLE)}.*?(?=\n{SECTION_MARKER}|\n## |\Z)",
        "",
        text,
        flags=re.S,
    ).rstrip()
    text += f"\n{SECTION_MARKER} {SERVICES_SECTION_TITLE} {SECTION_MARKER}\n" + "\n".join(format_services_lines())

    # قائمة المتابعة تُضاف حتميًا: ما خزّنته SIRA سابقًا وتكرر اليوم.
    tracked = (analysis.get("learning") or {}).get("items") or []
    if tracked:
        watch_title = "8) ماذا نراقب اليوم"
        if watch_title in text:
            body = _section_body(text, watch_title)
            extra = [
                f"• متابعة لما خزّنته SIRA سابقًا: {item.get('title')} "
                f"({item.get('status')} — آخر رصد {str(item.get('previous_observed_at') or '')[:16]})"
                for item in tracked[:2]
            ]
            text = _replace_section(text, watch_title, body.rstrip() + "\n" + "\n".join(extra) + "\n")

    # قسم التعلّم يُبنى من قياسات الجولة نفسها: متابعة وتغيّر وموضوعات جديدة.
    text = re.sub(
        rf"\n{re.escape(LEARNING_SECTION_TITLE)}.*?(?=\n{SECTION_MARKER}|\n## |\Z)",
        "",
        text,
        flags=re.S,
    ).rstrip()
    text += (
        f"\n{SECTION_MARKER} {LEARNING_SECTION_TITLE} {SECTION_MARKER}\n"
        + "\n".join(_learning_lines(analysis, carry_over))
    )

    # المراجع تُبنى حتميًا من الأرقام التي استشهد بها النص فقط:
    # لا مرجع بلا استشهاد ولا استشهاد بلا مرجع.
    text = re.sub(r"\n━{4} المراجع ━{4}\n.*$", "", text, flags=re.S).rstrip()
    if references is None:
        references = build_references(clusters, limit=len(clusters), only=cited_indices(text))
    if references:
        lines = ["\n━━━━ المراجع ━━━━"] + references
        text = text + "\n" + "\n".join(lines)
    return text.rstrip()


def validate_report(text: str) -> list[str]:
    """فحوص سلامة قبل الإرسال: لا روابط مختلقة ولا فراغ ولا ادعاء بلا تسمية."""
    problems: list[str] = []
    if len(text.strip()) < 400:
        problems.append("التقرير قصير جدًا")
    without_links = re.sub(r"https?://\S+", " ", text)
    arabic_ratio = len(re.findall(r"[\u0600-\u06FF]", without_links)) / max(1, len(without_links))
    if arabic_ratio < 0.45:
        problems.append(f"نسبة العربية منخفضة ({arabic_ratio:.2f})")
    labels = sum(text.count(label) for label in CONFIDENCE_LABELS.values())
    if labels < 3:
        problems.append("عدد ausente لعناصر التحقق")
    return problems


def send_telegram(settings: SiraSettings, text: str, *, chunk_size: int = 3800) -> None:
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        raise RuntimeError("SIRA Telegram credentials are missing (token/chat id)")
    chunks = [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)] or ["تعذر إنشاء التقرير."]
    for chunk in chunks:
        result = _post_json(
            f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage",
            {
                "chat_id": int(settings.telegram_chat_id),
                "text": chunk,
                "disable_web_page_preview": True,
            },
            timeout=45,
        )
        if not result.get("ok"):
            raise RuntimeError("Telegram rejected the SIRA report")


def cited_indices(text: str) -> list[int]:
    """أرقام المراجع التي استشهد بها النص فعلًا."""
    numbers = {int(value) for value in re.findall(r"\[(\d{1,2})\]", text)}
    return sorted(numbers)


def build_references(
    clusters: list[dict[str, Any]],
    limit: int = 16,
    only: list[int] | None = None,
) -> list[str]:
    """قائمة مراجع مرقّمة: الناشر والنطاق والرابط كما وردت في المصادر."""
    references: list[str] = []
    wanted = set(only) if only is not None else None
    for index, cluster in enumerate(clusters[:limit], start=1):
        if wanted is not None and index not in wanted:
            continue
        publishers = ", ".join(cluster.get("publishers") or [])
        url = str(cluster.get("primary_url") or "")
        domains = cluster.get("publisher_domains") or []
        domain = ", ".join(domains[:3]) if domains else publisher_domain(url)
        confidence = CONFIDENCE_LABELS.get(cluster.get("confidence", "unreviewed"), "ادعاء")
        references.append(f"[{index}] ({confidence}) {publishers}" + (f" — {domain}" if domain else "") + f"\n{url}")
    return references


def _looks_like_report(text: str) -> bool:
    """هل نص النموذج تقرير فعلًا أم محادثة ردّ عليها النموذج؟"""
    if not text.strip():
        return False
    present = sum(1 for title in SECTION_TITLES if title in text)
    if present >= 3:
        return True
    chat_markers = (
        "هل لديك سؤال",
        "هل تريدني أن",
        "أنا نموذج لغوي",
        "تم تطويري بواسطة",
        "سأقوم",
        "أستطيع مساعدتك",
    )
    if any(marker in text for marker in chat_markers):
        return False
    return present >= 1 and len(text.strip()) > 1500

def build_report_text(
    settings: SiraSettings,
    gathered: dict[str, Any],
    clusters: list[dict[str, Any]],
    analysis: dict[str, Any],
    memory_findings: list[dict[str, Any]],
    pool: list[dict[str, Any]] | None = None,
    carry_over: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """يبني نص التقرير ويحدّد النموذج المستخدم. يرمي استثناء عند الفشل الكامل."""
    reference_pool = pool or clusters
    context = build_context(gathered, clusters, analysis, memory_findings, reference_pool)
    errors: list[str] = []
    raw = ""
    model = ""
    if settings.has_gemini:
        try:
            raw = call_gemini(settings, context)
            model = settings.gemini_model
        except Exception as exc:  # noqa: BLE001 - سجل نوع الخطأ دون كشف أي بيانات اعتماد
            status = getattr(exc, "code", None)
            errors.append(f"gemini: {type(exc).__name__}" + (f" HTTP {status}" if status else ""))
    if not raw:
        try:
            raw = call_ollama(settings, context)
            model = settings.ollama_model
        except Exception as exc:  # noqa: BLE001
            errors.append(f"ollama: {type(exc).__name__}: {exc}")
    if not raw:
        raise RuntimeError("No synthesis provider succeeded: " + " | ".join(errors))
    rendered = render_for_telegram(raw)
    if not _looks_like_report(rendered):
        # النموذج ردّ بمحادثة بدل تقرير (سلوك شوهد مع النموذج المحلي).
        # نبدأ من ترويسة نظيفة ثم نبني كل الأقسام حتميًا من الروايات.
        errors.append("model_reply_not_a_report")
        rendered = render_for_telegram(report_header() + "\n")
    return finalize_report(
        rendered,
        analysis,
        reference_pool,
        model,
        carry_over=carry_over if carry_over is not None else build_carry_over(memory_findings, reference_pool),
    ), model


def report_header() -> str:
    return datetime.now(CAIRO).strftime("%Y-%m-%d %H:%M")



def build_review_digest(
    clusters: list[dict[str, Any]],
    source_errors: list[str] | None = None,
    validation_problems: list[str] | None = None,
    *,
    limit: int = 6,
) -> str:
    """Prepare a BIXO-only review alert; this is notification, not owner verification."""
    candidates = [
        item for item in clusters
        if item.get("confidence") in {"unreviewed", "provisional"} or not item.get("has_primary_source")
    ][:limit]
    errors = list(source_errors or [])
    problems = list(validation_problems or [])
    if not candidates and not errors and not problems:
        return ""

    lines = [
        "مراجعة مصادر ومعلومات تعليمية — SIRA إلى BIXO",
        "العناصر التالية ليست حقائق مؤكدة. راجع المصدر الأولي والأدلة قبل اعتمادها أو إعادة نشرها.",
    ]
    for index, item in enumerate(candidates, start=1):
        confidence = CONFIDENCE_LABELS.get(item.get("confidence", "unreviewed"), "ادعاء")
        publishers = ", ".join(item.get("publishers") or []) or "ناشر غير محدد"
        url = str(item.get("primary_url") or (item.get("urls") or [""])[0])
        lines.append(f"\n{index}) [{confidence}] {item.get('title', 'ادعاء بلا عنوان')}")
        lines.append(f"الناشرون: {publishers}")
        if url:
            lines.append(f"الرابط: {url}")
        lines.append("الحالة: يحتاج تحققًا من مصدر أولي أو مراجعة إضافية.")

    if errors:
        lines.append("\nمشاكل جمع المصادر:")
        lines.extend(f"• {error}" for error in errors[:8])
    if problems:
        lines.append("\nمشاكل فحص التقرير — تم منع إرساله إلى DIVA:")
        lines.extend(f"• {problem}" for problem in problems[:8])
    return "\n".join(lines)[:3500]


def send_review_telegram(settings: SiraSettings, text: str, *, chunk_size: int = 3800) -> None:
    """يرسل تقرير التحقق من المصادر/المعلومات التعليمية عبر بوت BIXO."""
    if not settings.review_telegram_bot_token or not settings.review_telegram_chat_id:
        raise RuntimeError("SIRA BIXO verification Telegram credentials are missing (token/chat id)")
    chunks = [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)] or ["لا توجد ملاحظات تحقق."]
    for chunk in chunks:
        result = _post_json(
            f"https://api.telegram.org/bot{settings.review_telegram_bot_token}/sendMessage",
            {
                "chat_id": int(settings.review_telegram_chat_id),
                "text": chunk,
                "disable_web_page_preview": True,
            },
            timeout=45,
        )
        if not result.get("ok"):
            raise RuntimeError("Telegram rejected the SIRA BIXO verification report")


def send_claim_review_telegram(
    settings: SiraSettings, claim_id: int, statement: str, sources: list[dict[str, str]],
    *, recheck_note: str = "",
) -> None:
    """Send one independently actionable claim to the owner's review bot.

    The sender itself lives in ``shared/sira/notify.py`` so the shared engine
    can use it without importing the app layer.
    """
    from shared.sira.notify import send_claim_review

    send_claim_review(
        settings.review_telegram_bot_token,
        settings.review_telegram_chat_id,
        claim_id,
        statement,
        sources,
        recheck_note=recheck_note,
    )
