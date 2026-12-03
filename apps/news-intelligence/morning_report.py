#!/usr/bin/env python3
"""BIXO morning report: public news/weather retrieval, local Ollama synthesis, private Telegram delivery."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import urllib.request
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any
from zoneinfo import ZoneInfo

from news_intelligence import get_news, get_weather

OLLAMA_URL = os.getenv("BIXOHEROAI_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
PRIMARY_MODEL = os.getenv("BIXOHEROAI_MORNING_MODEL", "gemma4:e2b-bixo")
FALLBACK_MODEL = os.getenv("BIXOHEROAI_MORNING_FALLBACK_MODEL", "qwen3:1.7b")
NEWS_LIMIT = max(3, min(int(os.getenv("BIXOHEROAI_MORNING_NEWS_LIMIT", "5")), 6))
# Daily intelligence is delivered through DIVA's Telegram identity.
TELEGRAM_TOKEN = os.getenv("DIVA_TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("DIVA_OWNER_TELEGRAM_ID", "")
CAIRO = ZoneInfo("Africa/Cairo")

CATEGORY_LABELS = {
    "egypt_economy": "اقتصاد مصر",
    "egypt_arabic": "اقتصاد مصر",
    "egypt_markets": "البورصة والأسواق والتداول",
    "egypt_markets_en": "البورصة والأسواق والتداول",
    "egypt_politics": "سياسات وقرارات مصر",
    "egypt_politics_arabic": "سياسات وقرارات مصر",
    "global_impact_egypt": "أخبار عالمية وتأثيرها على مصر",
    "technology_ai_en": "التكنولوجيا والذكاء الاصطناعي",
    "technology_ai_ar": "التكنولوجيا والذكاء الاصطناعي",
}
CATEGORY_ORDER = (
    "اقتصاد مصر",
    "سياسات وقرارات مصر",
    "البورصة والأسواق والتداول",
    "أخبار عالمية وتأثيرها على مصر",
    "التكنولوجيا والذكاء الاصطناعي",
)

# قنوات تأثير قابلة للتفسير لكل خبر عالمي، بناءً على كلمات مفتاحية صريحة في العنوان/المقتطف.
IMPACT_CHANNELS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("نفط", "oil", "crude", "opec", "غاز", "gas"), "الطاقة والوقود المستورد"),
    (("دولار", "dollar", "usd"), "الجنيه والدولار ومداخيل التحويلات"),
    (("فائدة", "fed", "interest rate", "rate hike", "rate cut"), "الفائدة العالمية وتدفقات رأس المال"),
    (("سياحة", "touris"), "السياحة وعائداتها"),
    (("قناة السويس", "suez"), "عائدات قناة السويس والملاحة"),
    (("سلاسل", "supply chain", "شحن", "shipping"), "سلاسل الإمداد والتجارة"),
    (("استثمار", "investment", "fdi"), "الاستثمار الأجنبي المباشر"),
    (("أسواق", "stocks", "markets", "سوق"), "أسواق المال والمعنويات الاستثمارية"),
    (("قمح", "wheat", "غذاء", "food"), "الغذاء والسلع المستوردة"),
)

SERVICE_HTTP_CHECKS: tuple[tuple[str, str], ...] = (
    ("منسق BIXO (8034)", "http://127.0.0.1:8034/health"),
)
# (label, live unit, legacy alias) — the report accepts whichever unit is running.
SERVICE_UNITS: tuple[tuple[str, str, str], ...] = (
    ("بوت BIXO", "bixoheroai-telegram.service", "bixoheroai-telegram.service"),
    ("بوت DIVA", "bixoheroai-diva-telegram.service", "basilai-diva-telegram.service"),
)


def impact_channel(article: dict[str, Any]) -> str | None:
    """استنتاج تقريبي لقناة التأثير المحتمل على مصر من كلمات العنوان والمقتطف."""
    text = f"{article.get('title') or ''} {article.get('summary') or ''}".lower()
    for keywords, channel in IMPACT_CHANNELS:
        if any(keyword.lower() in text for keyword in keywords):
            return channel
    return None


def post_json(url: str, payload: dict[str, Any], timeout: int = 120) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "BIXO-Morning-Report/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def is_recent(article: dict[str, Any], hours: int = 36) -> bool:
    raw = article.get("published_at")
    if not raw:
        return False
    try:
        published = datetime.fromisoformat(str(raw))
        if published.tzinfo is None:
            published = published.replace(tzinfo=UTC)
    except (TypeError, ValueError, OverflowError):
        try:
            published = parsedate_to_datetime(str(raw))
            if published.tzinfo is None:
                published = published.replace(tzinfo=UTC)
        except Exception:
            return False
    age = datetime.now(UTC) - published.astimezone(UTC)
    return timedelta(0) <= age <= timedelta(hours=hours)


def weather_section(weather: dict[str, Any] | None) -> list[str]:
    if not weather:
        return ["بيانات الطقس في طنطا غير متاحة حاليًا؛ مش هخمن حالة الجو أو الملابس."]

    current = weather.get("current", {})
    daily = weather.get("daily", {})
    units = weather.get("current_units", {})
    temperature = current.get("temperature_2m")
    feels = current.get("apparent_temperature")
    wind = current.get("wind_speed_10m")
    humidity = current.get("relative_humidity_2m")
    rain = current.get("precipitation")
    high = (daily.get("temperature_2m_max") or [None])[0]
    low = (daily.get("temperature_2m_min") or [None])[0]
    rain_chance = (daily.get("precipitation_probability_max") or [None])[0]

    values = (
        f"الحرارة الحالية: {temperature}°م، المحسوسة: {feels}°م، "
        f"العظمى/الصغرى: {high}/{low}°م، الرياح: {wind} {units.get('wind_speed_10m', 'كم/س')}، "
        f"الرطوبة: {humidity}%، الأمطار الحالية: {rain} مم، واحتمال المطر اليوم: {rain_chance}%."
    )

    try:
        feels_value = float(feels)
        wind_value = float(wind or 0)
        rain_value = float(rain_chance or 0)
        if feels_value <= 13:
            clothes = "جاكيت تقيل أو طبقة دافئة"
        elif feels_value <= 18:
            clothes = "جاكيت متوسط أو طبقة إضافية"
        elif feels_value <= 23:
            clothes = "ملابس خفيفة ومعاها طبقة خفيفة احتياطي"
        else:
            clothes = "ملابس خفيفة"
        if wind_value >= 25 and "خفيف" in clothes:
            clothes += " مع جاكيت خفيف بسبب الرياح"
        if rain_value >= 40:
            clothes += " وخد شمسية احتياطي"
        clothing = f"الملابس المقترحة: {clothes}. دي توصية عامة من غير معرفة ساعة خروجك."
    except (TypeError, ValueError):
        clothing = "توصية الملابس غير متاحة لأن بعض قياسات الطقس ناقصة."

    fetched = weather.get("fetched_at")
    return [
        f"المصدر: Open-Meteo — {weather.get('location', 'طنطا، الغربية')}.",
        values,
        clothing,
        f"وقت جلب التوقع: {fetched} UTC.",
    ]


def collect_articles(news: dict[str, Any]) -> list[dict[str, Any]]:
    rows = [item for item in news.get("articles", []) if is_recent(item)]
    ordered: list[dict[str, Any]] = []
    seen: set[str] = set()
    for category in (
        "egypt_arabic",
        "egypt_economy",
        "egypt_markets",
        "egypt_markets_en",
        "egypt_politics_arabic",
        "egypt_politics",
        "global_impact_egypt",
        "technology_ai_ar",
        "technology_ai_en",
    ):
        for article in rows:
            url = str(article.get("url") or "")
            if article.get("category") == category and url and url not in seen:
                ordered.append(article)
                seen.add(url)
    return ordered[:NEWS_LIMIT]


def build_local_summary_prompt(articles: list[dict[str, Any]]) -> str:
    compact = [
        {
            "category": CATEGORY_LABELS.get(item.get("category", ""), "أخبار عامة"),
            "title": item.get("title"),
            "snippet": (item.get("summary") or "")[:160],
        }
        for item in articles[:6]
    ]
    return (
        "لخص أهم ما يمكن استنتاجه بحذر من العناوين والمقتطفات التالية. "
        "اكتب 3 نقاط قصيرة بالعربية المصرية فقط، من غير مقدمة أو خاتمة. "
        "لكل نقطة ضع في بدايتها وسم صريح: «ورد في عنوان منشور – لم يتم التحقق» أو «استنتاج أولي – يحتاج تحقق». "
        "ممنوع استخدام كلمة مؤكد أو Verified اعتمادًا على عنوان أو مقتطف أو تكرار نتائج RSS. "
        "لا تضف معلومات من خارج النص، ولا تحول العنوان إلى حقيقة مؤكدة. "
        "إذا كانت البيانات غير كافية قل ذلك بوضوح.\n"
        + json.dumps(compact, ensure_ascii=False)
    )


def summarize_locally(prompt: str) -> tuple[str, str]:
    errors: list[str] = []
    for model in (PRIMARY_MODEL, FALLBACK_MODEL):
        try:
            result = post_json(
                f"{OLLAMA_URL}/api/chat",
                {
                    "model": model,
                    "messages": [
                        {
                            "role": "system",
                            "content": "أنت محلل عناوين إخبارية لا محقق حقائق. اكتب بالعربية المصرية فقط. لا تختلق معلومات ولا تصف أي خبر بأنه مؤكد أو Verified؛ العنوان والمقتطف وحدهما لا يثبتان صحة الخبر.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "stream": False,
                    "think": False,
                    "options": {"temperature": 0.2, "num_predict": 180, "num_ctx": 2048},
                },
                timeout=150,
            )
            answer = (result.get("message") or {}).get("content", "").strip()
            arabic_chars = len(re.findall(r"[\u0600-\u06FF]", answer))
            if answer and arabic_chars >= 12:
                return answer, model
            errors.append(f"{model}: empty or non-Arabic output")
        except Exception as exc:
            errors.append(f"{model}: {type(exc).__name__}")
    raise RuntimeError("; ".join(errors))


def format_article(article: dict[str, Any]) -> str:
    title = article.get("title") or "عنوان غير متاح"
    publisher = article.get("source") or "ناشر غير محدد"
    published = article.get("published_at") or "تاريخ النشر غير متاح"
    snippet = (article.get("summary") or "").strip()
    url = article.get("url") or ""
    line = f"- {title}\n  الناشر: {publisher} | النشر: {published}"
    if snippet:
        line += f"\n  مقتطف: {snippet[:180]}"
    if url:
        line += f"\n  المصدر: {url}"
    if article.get("category") == "global_impact_egypt":
        channel = impact_channel(article)
        if channel:
            line += f"\n  قناة تأثير محتمل على مصر (استنتاج تقريبي): {channel}"
        else:
            line += "\n  قناة تأثير محتمل على مصر: غير واضحة من العنوان — يحتاج قراءة المقال."
    return line


def check_http_service(name: str, url: str) -> tuple[str, str]:
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "BIXO-Morning-Report/1.0"})
        with urllib.request.urlopen(request, timeout=4) as response:
            payload = json.loads(response.read().decode("utf-8"))
        status = payload.get("status") or payload.get("web") if isinstance(payload, dict) else None
        return name, (f"سليم ({status})" if status else "مستجيب بدون status")
    except Exception as exc:
        return name, f"غير متاح ({type(exc).__name__})"


def check_systemd_units() -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for label, unit, legacy_unit in SERVICE_UNITS:
        state = "inactive"
        for candidate in dict.fromkeys((unit, legacy_unit)):
            try:
                result = subprocess.run(
                    ["systemctl", "--user", "is-active", candidate],
                    capture_output=True,
                    text=True,
                    timeout=8,
                    check=False,
                )
                lines = [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
                current = lines[0] if lines else "unknown"
            except Exception as exc:
                current = f"تعذر الفحص ({type(exc).__name__})"
            if current == "active":
                state = current
                break
            if state == "inactive":
                state = current
        rows.append((label, state))
    return rows


def collect_service_status() -> list[tuple[str, str]]:
    rows = [check_http_service(name, url) for name, url in SERVICE_HTTP_CHECKS]
    rows.extend(check_systemd_units())
    return rows


def format_services_section(rows: list[tuple[str, str]]) -> list[str]:
    lines = [f"{name}: {state}" for name, state in rows]
    failed = [name for name, state in rows if state not in ("active",) and "سليم" not in state]
    if failed:
        lines.append("ملاحظة: " + "، ".join(failed) + " بحاجة لمراجعة.")
    return lines


def build_report(
    weather: dict[str, Any] | None,
    articles: list[dict[str, Any]],
    summary: str | None,
    model: str | None,
    source_errors: list[str],
    service_rows: list[tuple[str, str]] | None = None,
) -> str:
    now = datetime.now(CAIRO).strftime("%Y-%m-%d %H:%M")
    lines = [f"موجز DIVA الصباحي | {now} بتوقيت القاهرة", "", "تجميع الأخبار: DIVA كواجهة التقرير، مع فصل الادعاءات المنشورة عن المعلومات التي تم التحقق منها."]

    grouped: dict[str, list[dict[str, Any]]] = {label: [] for label in CATEGORY_ORDER}
    for article in articles:
        label = CATEGORY_LABELS.get(article.get("category", ""), "")
        if label in grouped:
            grouped[label].append(article)

    for index, label in enumerate(CATEGORY_ORDER, start=1):
        lines.extend(["", f"{index}) {label}"])
        if grouped[label]:
            lines.extend(format_article(item) for item in grouped[label][:2])
        else:
            lines.append("لم يظهر عنوان حديث مناسب لهذه الفئة ضمن نتائج الجولة؛ ده لا يعني عدم وجود أخبار.")

    lines.extend(["", "6) ملخص وتحليل محلي"])
    if summary:
        lines.append(f"النموذج المستخدم: {model}")
        lines.append(summary)
    else:
        lines.append("تعذر الحصول على تلخيص عربي من النماذج المحلية؛ العناوين وروابطها معروضة بالأعلى بدون استنتاجات إضافية.")

    if source_errors:
        lines.extend(["", "ملاحظة المصادر: تعذر جلب بعض خلاصات الأخبار: " + "، ".join(source_errors)])
    lines.extend([
        "",
        "حدود التقرير: الأخبار مجمعة من Google News RSS؛ ظهور الخبر في أكثر من نتيجة لا يثبت استقلال المصادر أو صحة الادعاء. كل عنوان غير مدعوم بمصدر أولي أو تحقق مستقل يظل غير مؤكد. قناة مراجعة BIXO للعناصر غير المؤكدة والتعارضات ما زالت ضمن التنفيذ ولم يتم تفعيلها بعد.",
    ])
    return "\n".join(lines)


def send_telegram(message: str) -> None:
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        raise RuntimeError("Telegram credentials are missing from the service environment")
    chunks = [message[i:i + 3800] for i in range(0, len(message), 3800)] or ["تعذر إنشاء التقرير."]
    for chunk in chunks:
        result = post_json(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            {
                "chat_id": int(TELEGRAM_CHAT_ID),
                "text": chunk,
                "disable_web_page_preview": True,
            },
            timeout=30,
        )
        if not result.get("ok"):
            raise RuntimeError("Telegram rejected the morning report")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Print the report without sending Telegram")
    args = parser.parse_args()

    try:
        # Fetch a broad candidate pool first, then balance the final shortlist by category.
        news = get_news(max(40, NEWS_LIMIT * 5))
    except Exception as exc:
        news = {
            "generated_at": datetime.now(UTC).isoformat(),
            "articles": [],
            "source_errors": [type(exc).__name__],
        }
    try:
        weather = get_weather()
    except Exception:
        weather = None

    articles = collect_articles(news)
    service_rows = collect_service_status()
    summary = None
    model = None
    if articles:
        try:
            summary, model = summarize_locally(build_local_summary_prompt(articles))
        except Exception:  # noqa: S110 - a failed local summary must not block the report
            pass

    report = build_report(weather, articles, summary, model, news.get("source_errors", []), service_rows)
    if args.dry_run:
        print(report)
        return 0
    send_telegram(report)
    print("MORNING_REPORT_SENT")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
