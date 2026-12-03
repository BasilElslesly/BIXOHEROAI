"""جمع البيانات من مصادر متعددة وموثوقة نسبيًا لـ SIRA.

كل مصدر يُرجع سجلات موحّدة تحمل: العنوان، النص، الرابط، الناشر، وقت النشر،
المصدر، والفئة. أي فشل في مصدر يظهر كـ`source_errors` ولا يوقف باقي المصادر.
"""

from __future__ import annotations

import html
import json
import re
import urllib.parse
import time
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

USER_AGENT = "BIXO-Hero-AI-SIRA/1.0 (+research agent)"
REQUEST_TIMEOUT = 12

# استعلامات أوسع من تقرير BIXO: تغطي الاقتصاد والأسواق والشركات والسياسات
# والتكنولوجيا والبحث العلمي، بالعربية والإنجليزية.
NEWS_QUERIES: tuple[tuple[str, str, str, str], ...] = (
    ("egypt_economy", "Egypt economy OR Egyptian pound OR Central Bank of Egypt OR inflation Egypt", "en-US", "US"),
    ("egypt_economy_ar", "اقتصاد مصر OR الجنيه المصري OR التضخم OR البنك المركزي المصري", "ar", "EG"),
    ("egypt_markets", "EGX OR Egyptian Exchange OR EGX30 OR بورصة مصر OR أسهم مصر", "en-US", "US"),
    (
        "egypt_macro",
        "Egypt IMF OR Egypt investment OR Egypt Central Bank rate OR Egypt oil OR Egypt exports",
        "en-US",
        "US",
    ),
    ("business_ar", "شركات OR أسواق OR استثمار OR تجارة", "ar", "EG"),
    ("global_impact", "oil prices OR Fed rates OR Suez Canal OR Red Sea shipping OR tariffs", "en-US", "US"),
    ("regional_impact", "Egypt Gulf investments OR Saudi UAE Egypt deals OR IMF Egypt", "en-US", "US"),
    ("technology_ai", "artificial intelligence OR AI models OR robotics OR semiconductors OR cybersecurity", "en-US", "US"),
    ("technology_ai_ar", "الذكاء الاصطناعي OR نماذج لغوية OR الأمن السيبراني", "ar", "EG"),
    (
        "ai_tools_learning",
        "AI agent framework OR retrieval augmented generation OR fine-tuning OR model evaluation"
        " OR open source LLM OR Google Colab OR Hugging Face",
        "en-US",
        "US",
    ),
    (
        "ai_tools_learning_ar",
        "أدوات الذكاء الاصطناعي OR وكلاء ذكية OR استرجاع معرفي OR تدريب النماذج OR أدوات مفتوحة المصدر",
        "ar",
        "EG",
    ),
    (
        "ai_business",
        "AI startup funding OR open source model release OR AI infrastructure OR GPU demand OR developer tools",
        "en-US",
        "US",
    ),
    # --- توسعة دائرة البحث: مصر قطاعيًا ---
    (
        "egypt_energy",
        "Egypt natural gas exports OR Egypt LNG OR Egypt petroleum production OR energy investment Egypt",
        "en-US",
        "US",
    ),
    (
        "egypt_logistics",
        "Suez Canal revenue OR Red Sea shipping disruption OR Egypt ports logistics OR Nile transport",
        "en-US",
        "US",
    ),
    (
        "egypt_banking",
        "Egypt banking sector OR Egypt fintech OR Central Bank of Egypt credit OR Egypt bank loans",
        "en-US",
        "US",
    ),
    (
        "egypt_tourism_realestate",
        "Egypt tourism arrivals OR Egypt real estate prices OR Egypt resorts OR North Coast investment",
        "en-US",
        "US",
    ),
    (
        "egypt_startups_ar",
        "ريادة مصر OR شركات ناشئة OR استثمار خاص OR تمويل OR بيئة ريادة",
        "ar",
        "EG",
    ),
    (
        "egypt_food_health_ar",
        "الأمن الغذائي OR المحاصيل OR الصحة ORTerrace OR تصنيع OR سلاسل توريد",
        "ar",
        "EG",
    ),
    # --- الذكاء الاصطناعي بالتطبيق ---
    (
        "ai_agents_production",
        "AI agents in production OR agentic workflows OR autonomous agents deployment OR tool use agents",
        "en-US",
        "US",
    ),
    (
        "ai_evaluation",
        "LLM evaluation benchmarks OR model evals OR hallucination measurement OR agent benchmarks",
        "en-US",
        "US",
    ),
    (
        "ai_arabic",
        "Arabic language model OR Arabic NLP OR multilingual LLM Arabic benchmarks OR Arabic AI",
        "en-US",
        "US",
    ),
    (
        "ai_chips_supply",
        "AI chip supply chain OR GPU export controls OR semiconductor foundry OR data center capacity AI",
        "en-US",
        "US",
    ),
    (
        "ai_context_memory",
        "context engineering OR long context memory agents OR retrieval memory architecture OR agent memory design",
        "en-US",
        "US",
    ),
)

ARXIV_FEEDS: tuple[tuple[str, str], ...] = (
    ("ai_research", "https://export.arxiv.org/rss/cs.AI"),
    ("ml_research", "https://export.arxiv.org/rss/cs.LG"),
    ("nlp_research", "https://export.arxiv.org/rss/cs.CL"),
    ("cybersecurity_research", "https://export.arxiv.org/rss/cs.CR"),
    ("software_engineering_research", "https://export.arxiv.org/rss/cs.SE"),
    ("distributed_systems_research", "https://export.arxiv.org/rss/cs.DC"),
    ("robotics_research", "https://export.arxiv.org/rss/cs.RO"),
    ("networking_research", "https://export.arxiv.org/rss/cs.NI"),
)

# مصادر أسعار تُستخدم للتحقق من الأرقام المذكورة في الأخبار.
MARKET_SYMBOLS: tuple[tuple[str, str, str], ...] = (
    ("gold", "GC=F", "أونصة الذهب"),
    ("oil", "BZ=F", "برنت"),
    ("dollar_index", "DX-Y.NYB", "مؤشر الدولار"),
)

YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range={range}&interval=1d"
EXCHANGE_RATE_API = "https://open.er-api.com/v6/latest/USD"

EGYPT_CITIES: tuple[tuple[str, float, float], ...] = (
    ("طنطا", 30.7865, 31.0004),
    ("القاهرة", 30.0444, 31.2357),
    ("الإسكندرية", 31.2001, 29.9187),
)


class SourceError(RuntimeError):
    """فشل جلب مصدر واحد مع بقاء بقية المصادر صالحة."""


def fetch(url: str, *, timeout: int = REQUEST_TIMEOUT, headers: dict[str, str] | None = None) -> bytes:
    request_headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    request_headers.update(headers or {})
    request = urllib.request.Request(url, headers=request_headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise SourceError(f"HTTP {response.status}")
        payload = response.read(6_000_000)
    encoding = (response.headers.get("Content-Encoding") or "").lower()
    if "gzip" in encoding or payload[:2] == b"\x1f\x8b":
        import gzip

        try:
            payload = gzip.decompress(payload)
        except OSError:
            pass
    return payload


def _tag(node: ET.Element) -> str:
    return node.tag.rsplit("}", 1)[-1].lower()


def _child_text(node: ET.Element, names: set[str]) -> str:
    for child in node.iter():
        if child is not node and _tag(child) in names and child.text:
            return child.text.strip()
    return ""


def _strip_html(value: str) -> str:
    return re.sub(r"<[^>]+>", " ", html.unescape(value)).strip()


def _parse_timestamp(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        parsed = parsedate_to_datetime(raw)
    except (TypeError, ValueError, OverflowError):
        return raw or None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat()


def parse_feed(data: bytes, category: str, publisher_default: str) -> list[dict[str, Any]]:
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        # بعض المصادر تُخرج XML غير نظيف؛ نحاول sitemap regex كبديل آمن.
        rows = _parse_feed_fallback(data, category, publisher_default)
        if rows:
            return rows
        text = data.decode("utf-8", "replace").lstrip()[:400].lower()
        if "<rss" in text or "<feed" in text or "<?xml" in text:
            # الملف يشبه RSS لكنه ناقص: مصدر فارغ وليس عطلًا.
            return []
        raise
    rows: list[dict[str, Any]] = []
    for item in root.iter():
        if _tag(item) not in {"item", "entry"}:
            continue
        title = _strip_html(_child_text(item, {"title"}))
        link = ""
        for node in item:
            if _tag(node) == "link":
                link = (node.attrib.get("href") or node.text or "").strip()
                if link:
                    break
        if not title or not link:
            continue
        summary = _strip_html(_child_text(item, {"description", "summary", "content"}))
        published = _parse_timestamp(_child_text(item, {"pubdate", "published", "updated", "date"}))
        publisher = _child_text(item, {"source", "author", "creator"}) or publisher_default
        publisher_url = ""
        for node in item.iter():
            if _tag(node) == "source" and node.attrib.get("url"):
                publisher_url = node.attrib["url"]
                break
        rows.append(
            {
                "title": title,
                "summary": summary[:1200],
                "url": link,
                "source": publisher,
                "publisher_url": publisher_url,
                "published_at": published,
                "category": category,
            }
        )
    return rows


def _parse_feed_fallback(data: bytes, category: str, publisher_default: str) -> list[dict[str, Any]]:
    """Fallback parser for feeds whose XML is not strictly valid."""
    text = data.decode("utf-8", "replace")
    rows: list[dict[str, Any]] = []
    blocks = re.findall(r"<item\b.*?</item>", text, flags=re.S | re.I)
    if not blocks:
        # Atom: <entry><title/><link href="..."/><summary/></entry>
        blocks = re.findall(r"<entry\b.*?</entry>", text, flags=re.S | re.I)
    for block in blocks:
        title_match = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", block, re.S | re.I)
        link_match = re.search(r"<link[^>]*>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</link>", block, re.S | re.I)
        if not link_match:
            link_match = re.search(r'<link[^>]*href=["\']([^"\']+)["\']', block, re.S | re.I)
        if not title_match or not link_match:
            continue
        title = _strip_html(title_match.group(1).strip())
        link = link_match.group(1).strip()
        if not title or not link:
            continue
        summary_match = re.search(
            r"<(?:description|summary|content)[^>]*>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</(?:description|summary|content)>",
            block,
            re.S | re.I,
        )
        date_match = re.search(
            r"<(?:pubDate|published|updated)[^>]*>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</(?:pubDate|published|updated)>",
            block,
            re.S | re.I,
        )
        rows.append(
            {
                "title": title,
                "summary": _strip_html(summary_match.group(1).strip())[:1200] if summary_match else "",
                "url": link,
                "source": publisher_default,
                "publisher_url": "",
                "published_at": _parse_timestamp(date_match.group(1).strip()) if date_match else "",
                "category": category,
            }
        )
    return rows


def collect_news(limit_per_query: int = 25) -> tuple[list[dict[str, Any]], list[str]]:
    """يجمع عناوين الأخبار من استعلامات Google News RSS بمصدر مستقل لكل مقال."""

    def fetch_one(spec: tuple[str, str, str, str]) -> tuple[list[dict[str, Any]], str | None]:
        category, query, language, country = spec
        params = urllib.parse.urlencode(
            {"q": query, "hl": language, "gl": country, "ceid": f"{country}:{language}"}
        )
        url = f"https://news.google.com/rss/search?{params}"
        last_error: Exception | None = None
        # إعادة محاولة واحدة مع تأخير قصير: المصادر الإخبارية تحدّ الطلبات
        # المتزامنة، والدائرة أوسع الآن من السابق.
        for attempt in range(2):
            try:
                rows = parse_feed(fetch(url), category, "Google News RSS")
                return rows[:limit_per_query], None
            except Exception as exc:  # noqa: BLE001 - مصدر واحد معطل لا يوقف الجمع
                last_error = exc
                if attempt == 0:
                    time.sleep(1.5)
        return [], f"{category}: {type(last_error).__name__}"

    articles: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    # تزامن أقل = ضغط أقل على المصدر، وبطء أقل من أخطاء الحد.
    with ThreadPoolExecutor(max_workers=min(4, len(NEWS_QUERIES))) as pool:
        for rows, error in pool.map(fetch_one, NEWS_QUERIES):
            if error:
                errors.append(error)
            for article in rows:
                articles.setdefault(article["url"], article)
    ordered = sorted(articles.values(), key=lambda row: row.get("published_at") or "", reverse=True)
    return ordered, errors


def collect_research() -> tuple[list[dict[str, Any]], list[str]]:
    """يجمع أحدث أوراق بحثية من arXiv عبر RSS."""

    def fetch_one(spec: tuple[str, str]) -> tuple[list[dict[str, Any]], str | None]:
        category, url = spec
        try:
            rows = parse_feed(fetch(url), category, "arXiv")
        except Exception as exc:  # noqa: BLE001
            return [], f"{category}: {type(exc).__name__}"
        return rows[:12], None

    papers: list[dict[str, Any]] = []
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=len(ARXIV_FEEDS)) as pool:
        for rows, error in pool.map(fetch_one, ARXIV_FEEDS):
            if error:
                errors.append(error)
            papers.extend(rows)
    papers.sort(key=lambda row: row.get("published_at") or "", reverse=True)
    return papers[:20], errors


def collect_market() -> tuple[dict[str, Any], list[str]]:
    """يجمع بيانات الأسعار: الذهب، النفط، مؤشر الدولار، وسعر الدولار مقابل الجنيه."""
    snapshot: dict[str, Any] = {"symbols": {}, "fx": {}}
    errors: list[str] = []

    def fetch_symbol(label: str, symbol: str, name: str) -> tuple[str, str | None]:
        url = YAHOO_CHART.format(symbol=urllib.parse.quote(symbol), range="10d")
        try:
            payload = json.loads(fetch(url, headers={"Accept": "application/json"}).decode("utf-8"))
            result = (payload.get("chart") or {}).get("result") or []
            if not result:
                return label, f"{label}: empty result"
            meta = result[0].get("meta") or {}
            closes = [value for value in (result[0].get("indicators", {}).get("quote", [{}])[0].get("close") or []) if value]
            if not closes:
                return label, f"{label}: no close values"
            snapshot["symbols"][label] = {
                "name": name,
                "symbol": symbol,
                "price": round(float(closes[-1]), 4),
                "previous": round(float(closes[-2]), 4) if len(closes) > 1 else None,
                "change_pct": (
                    round((float(closes[-1]) / float(closes[-2]) - 1) * 100, 2) if len(closes) > 1 else None
                ),
                "currency": meta.get("currency"),
                "as_of": datetime.now(UTC).isoformat(),
            }
            return label, None
        except Exception as exc:  # noqa: BLE001
            return label, f"{label}: {type(exc).__name__}"

    with ThreadPoolExecutor(max_workers=len(MARKET_SYMBOLS)) as pool:
        for _, error in pool.map(lambda spec: fetch_symbol(*spec), MARKET_SYMBOLS):
            if error:
                errors.append(error)

    try:
        payload = json.loads(fetch(EXCHANGE_RATE_API).decode("utf-8"))
        rates = payload.get("rates") or {}
        snapshot["fx"] = {
            "usd_egp": round(float(rates["EGP"]), 4) if rates.get("EGP") else None,
            "usd_eur": round(float(rates["EUR"]), 4) if rates.get("EUR") else None,
            "usd_sar": round(float(rates["SAR"]), 4) if rates.get("SAR") else None,
            "updated_at": payload.get("time_last_update_utc"),
            "provider": "open.er-api.com (exchangerate-api.com)",
        }
    except Exception as exc:  # noqa: BLE001
        errors.append(f"fx: {type(exc).__name__}")

    return snapshot, errors


def collect_weather() -> tuple[dict[str, Any], list[str]]:
    """يجمع طقس 3 مدن مصرية عبر Open-Meteo بدون مفاتيح."""
    cities: dict[str, Any] = {}
    errors: list[str] = []

    def fetch_city(city: tuple[str, float, float]) -> tuple[str, str | None]:
        name, latitude, longitude = city
        params = urllib.parse.urlencode(
            {
                "latitude": latitude,
                "longitude": longitude,
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "forecast_days": 2,
                "timezone": "Africa/Cairo",
            }
        )
        try:
            payload = json.loads(fetch(f"https://api.open-meteo.com/v1/forecast?{params}").decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            return name, f"weather {name}: {type(exc).__name__}"
        current = payload.get("current") or {}
        daily = payload.get("daily") or {}
        cities[name] = {
            "temperature": current.get("temperature_2m"),
            "apparent": current.get("apparent_temperature"),
            "humidity": current.get("relative_humidity_2m"),
            "precipitation": current.get("precipitation"),
            "wind": current.get("wind_speed_10m"),
            "max": (daily.get("temperature_2m_max") or [None])[0],
            "min": (daily.get("temperature_2m_min") or [None])[0],
            "rain_probability": (daily.get("precipitation_probability_max") or [None])[0],
            "as_of": payload.get("generationtime_ms"),
        }
        return name, None

    with ThreadPoolExecutor(max_workers=len(EGYPT_CITIES)) as pool:
        for _, error in pool.map(fetch_city, EGYPT_CITIES):
            if error:
                errors.append(error)

    air: dict[str, Any] = {}
    try:
        params = urllib.parse.urlencode(
            {
                "latitude": EGYPT_CITIES[0][1],
                "longitude": EGYPT_CITIES[0][2],
                "current": "pm2_5,pm10,european_aqi",
                "timezone": "Africa/Cairo",
            }
        )
        payload = json.loads(fetch(f"https://air-quality-api.open-meteo.com/v1/air-quality?{params}").decode("utf-8"))
        air = payload.get("current") or {}
    except Exception as exc:  # noqa: BLE001
        errors.append(f"air_quality: {type(exc).__name__}")

    return {"cities": cities, "air_quality_tanta": air}, errors


def gather(limit_per_query: int = 25) -> dict[str, Any]:
    """يجمع كل المصادر دفعة واحدة مع أخطاء لكل مصدر على حدة."""
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        news_future = pool.submit(collect_news, limit_per_query)
        research_future = pool.submit(collect_research)
        market_future = pool.submit(collect_market)
        weather_future = pool.submit(collect_weather)
        technology_future = pool.submit(collect_technology_repositories)
        technology_feeds_future = pool.submit(collect_technology_feeds)
        official_future = pool.submit(collect_official_feeds)

        news, news_errors = news_future.result()
        research, research_errors = research_future.result()
        market, market_errors = market_future.result()
        weather, weather_errors = weather_future.result()
        technology, technology_errors = technology_future.result()
        technology_feeds, technology_feeds_errors = technology_feeds_future.result()
        official, official_errors = official_future.result()

    errors.extend(news_errors)
    errors.extend(research_errors)
    errors.extend(market_errors)
    errors.extend(weather_errors)
    errors.extend(technology_errors)
    errors.extend(technology_feeds_errors)
    errors.extend(official_errors)

    return {
        "collected_at": datetime.now(UTC).isoformat(),
        "news": news,
        "research": research,
        "market": market,
        "weather": weather,
        "technology": technology,
        "technology_feeds": technology_feeds,
        "official": official,
        "source_errors": errors,
    }


# Search lanes cover practical engineering as well as AI research. Queries are
# deliberately bounded and metadata-only; no repository code is downloaded or run.
TECH_RSS_FEEDS: tuple[tuple[str, str, str], ...] = (
    ("cybersecurity_advisories", "https://www.cisa.gov/cybersecurity-advisories/all.xml", "CISA Cybersecurity Advisories"),
    ("developer_platforms", "https://github.blog/feed/", "GitHub Blog"),
    ("containers_devops", "https://www.docker.com/blog/feed/", "Docker Blog"),
    ("cloud_native", "https://kubernetes.io/feed.xml", "Kubernetes Blog"),
    ("security_research", "https://security.googleblog.com/feeds/posts/default?alt=rss", "Google Security Blog"),
    ("ai_platforms", "https://openai.com/news/rss.xml", "OpenAI News"),
)


def collect_technology_feeds() -> tuple[list[dict[str, Any]], list[str]]:
    """Collect official technology, AI, developer and cybersecurity announcements."""
    def fetch_one(spec: tuple[str, str, str]) -> tuple[list[dict[str, Any]], str | None]:
        category, url, publisher = spec
        try:
            rows = parse_feed(fetch(url), f"technology_{category}", publisher)
            return rows[:30], None
        except Exception as exc:  # noqa: BLE001 - isolate individual feed failures
            return [], f"technology_feed_{category}: {type(exc).__name__}"

    records: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for rows, error in pool.map(fetch_one, TECH_RSS_FEEDS):
            if error:
                errors.append(error)
            for row in rows:
                records.setdefault(row["url"], row)
    return sorted(records.values(), key=lambda row: row.get("published_at") or "", reverse=True), errors


TECH_SEARCHES = (
    ("multi_agent", "multi-agent AI agents orchestration framework", "multi-agent"),
    ("rag", "retrieval augmented generation vector database evaluation", "RAG"),
    ("automation", "workflow automation n8n temporal airflow MCP integration", "automation"),
    ("programming_devops", "developer tools programming language compiler SDK DevOps Kubernetes Docker observability", "developer-tools"),
    ("cybersecurity_appsec", "cybersecurity application security SAST DAST vulnerability OWASP", "cybersecurity"),
    ("databases", "PostgreSQL database vector search pgvector distributed database", "database"),
    ("llmops_inference", "LLMOps model serving inference quantization evaluation", "llmops"),
    ("ai_research", "open source machine learning deep learning AI research", "machine-learning"),
)

def _fetch_json(url: str) -> Any:
    payload = fetch(url, headers={"Accept": "application/json"})
    return json.loads(payload.decode("utf-8"))


#: نافذة تهدئة لمصدر ما بعد تجاوز حدّه (بالثواني).
GITHUB_SUSPEND_SECONDS = 600
_GITHUB_SUSPENDED_UNTIL = [0.0]


def collect_technology_repositories(limit_per_query: int = 5) -> tuple[list[dict[str, Any]], list[str]]:
    """Discover public Hugging Face and GitHub projects; metadata only, never fetch or execute code."""
    limit = max(2, min(int(limit_per_query), 8))
    records: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    def hf_search(category: str, query: str, repo_type: str) -> tuple[list[dict[str, Any]], str | None]:
        endpoint = {"models": "models", "datasets": "datasets", "spaces": "spaces"}[repo_type]
        params = urllib.parse.urlencode({"search": query, "sort": "downloads", "direction": "-1", "limit": limit})
        url = f"https://huggingface.co/api/{endpoint}?{params}"
        try:
            rows = _fetch_json(url)
            output = []
            for item in rows[:limit]:
                repo_id = str(item.get("id") or item.get("modelId") or "").strip()
                if not repo_id:
                    continue
                tags = item.get("tags") or []
                license_tag = next((tag.split(":", 1)[1] for tag in tags if str(tag).startswith("license:")), "")
                output.append({
                    "title": repo_id,
                    "summary": str(item.get("pipeline_tag") or item.get("description") or "")[:700],
                    "url": f"https://huggingface.co/{repo_id}" if repo_type == "models" else f"https://huggingface.co/{repo_type}/{repo_id}",
                    "source": "Hugging Face Hub",
                    "publisher_url": "https://huggingface.co",
                    "published_at": item.get("lastModified"),
                    "category": f"technology_{category}",
                    "license": license_tag or "not_reported",
                    "repo_type": repo_type,
                    "downloads": item.get("downloads"),
                    "likes": item.get("likes"),
                    "tags": tags[:30],
                    "source_kind": "huggingface",
                })
            return output, None
        except Exception as exc:  # noqa: BLE001
            return [], f"huggingface_{repo_type}_{category}: {type(exc).__name__}"

    def github_search(category: str, query: str) -> tuple[list[dict[str, Any]], str | None]:
        params = urllib.parse.urlencode({"q": query + " fork:false", "sort": "updated", "order": "desc", "per_page": limit})
        url = f"https://api.github.com/search/repositories?{params}"
        try:
            # حد GitHub غير المُصادَق: 10 عمليات بحث في الدقيقة. عند تجاوزه
            # يردّ 403/429، فنتوقف عن further البحث حتى ينتهي النافذة.
            payload = _fetch_json(url)
            output = []
            for item in (payload.get("items") or [])[:limit]:
                license_info = item.get("license") or {}
                full_name = str(item.get("full_name") or "").strip()
                if not full_name:
                    continue
                output.append({
                    "title": full_name,
                    "summary": str(item.get("description") or "")[:700],
                    "url": str(item.get("html_url") or f"https://github.com/{full_name}"),
                    "source": "GitHub",
                    "publisher_url": "https://github.com",
                    "published_at": item.get("updated_at"),
                    "category": f"technology_{category}",
                    "license": license_info.get("spdx_id") or "not_reported",
                    "stars": item.get("stargazers_count"),
                    "forks": item.get("forks_count"),
                    "language": item.get("language"),
                    "archived": bool(item.get("archived")),
                    "topics": item.get("topics") or [],
                    "source_kind": "github",
                })
            return output, None
        except Exception as exc:  # noqa: BLE001
            _GITHUB_SUSPENDED_UNTIL[0] = time.monotonic() + GITHUB_SUSPEND_SECONDS
            return [], f"github_{category}: {type(exc).__name__}"

    jobs = []
    for category, query, hf_query in TECH_SEARCHES:
        jobs.append(("github", category, query))
        jobs.append(("hf", category, hf_query))
    # GitHub searches run one after another (its unauthenticated quota punishes
    # bursts), while Hugging Face is queried in parallel.
    with ThreadPoolExecutor(max_workers=3) as pool:
        hf_futures = [
            pool.submit(hf_search, category, query, "models")
            for kind, category, query in jobs
            if kind == "hf"
        ]
        for index, (kind, category, query) in enumerate(
            [job for job in jobs if job[0] == "github"]
        ):
            if index:
                time.sleep(0.8)
            if _GITHUB_SUSPENDED_UNTIL[0] > time.monotonic():
                errors.append("github_suspended: تجاوز حد المصدر — تخطّي حتى الدورة القادمة")
                break
            try:
                rows, error = github_search(category, query)
            except Exception as exc:  # noqa: BLE001
                rows, error = [], f"github_{category}: {type(exc).__name__}"
            if error:
                errors.append(error)
            for row in rows:
                records.setdefault(row["url"], row)
        for future in hf_futures:
            rows, error = future.result()
            if error:
                errors.append(error)
            for row in rows:
                records.setdefault(row["url"], row)

    # Add a small sample of datasets and Spaces for applied learning and demos.
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(hf_search, "automation", "agent workflow automation", "spaces"),
            pool.submit(hf_search, "rag", "retrieval augmented generation", "datasets"),
            pool.submit(hf_search, "cybersecurity", "cybersecurity vulnerability detection", "datasets"),
            pool.submit(hf_search, "programming", "code generation programming", "datasets"),
        ]
        for future in futures:
            rows, error = future.result()
            if error:
                errors.append(error)
            for row in rows:
                records.setdefault(row["url"], row)

    return list(records.values()), errors


# ---------------------------------------------------------------------
# الدائرة البحثية الموسّعة: مصادر رسمية (أولية) درجت بعد اختبار الوصول
# الفعلي من بيئة التشغيل. كل مصدر هنا نص أولي من المؤسسة نفسها، وهو
# أعلى مستوى من الدليل المتاح، ويبقى «مبدئي» حتى يتقاطع مع مصدر مستقل.
# ---------------------------------------------------------------------

OFFICIAL_FEEDS: tuple[tuple[str, str, str], ...] = (
    ("central_banks", "https://www.federalreserve.gov/feeds/press_all.xml", "Federal Reserve"),
    ("monetary_policy", "https://www.federalreserve.gov/feeds/press_monetary.xml", "Federal Reserve (Monetary)"),
    ("ecb", "https://www.ecb.europa.eu/rss/press.html", "European Central Bank"),
    ("energy", "https://www.eia.gov/rss/todayinenergy.xml", "U.S. Energy Information Administration"),
    ("economics_research", "https://back.nber.org/rss/new.xml", "NBER Working Papers"),
    ("global_health", "https://www.who.int/rss-feeds/news-english.xml", "World Health Organization"),
    ("un_goals", "https://sdgs.un.org/rss.xml", "United Nations (SDGs)"),
    ("ai_labs", "https://openai.com/news/rss.xml", "OpenAI"),
    ("ai_labs_google", "https://blog.google/technology/ai/rss/", "Google AI"),
    ("ai_labs_deepmind", "https://deepmind.google/blog/rss.xml", "Google DeepMind"),
    ("ai_models_hub", "https://huggingface.co/blog/feed.xml", "Hugging Face"),
    ("ai_hardware", "https://spectrum.ieee.org/feeds/topic/artificial-intelligence.rss", "IEEE Spectrum (AI)"),
    ("ai_chips", "https://blogs.nvidia.com/feed/", "NVIDIA Blog"),
    ("ai_industry", "https://techcrunch.com/category/artificial-intelligence/feed/", "TechCrunch (AI)"),
)


def collect_official_feeds(limit_per_feed: int = 25) -> tuple[list[dict[str, Any]], list[str]]:
    """Collect first-party announcements from institutions, central banks and labs."""
    def fetch_one(spec: tuple[str, str, str]) -> tuple[list[dict[str, Any]], str | None, str, int]:
        category, url, publisher = spec
        started = time.monotonic()
        last_error: Exception | None = None
        # بعض المصادر تخفّض الضغط تحت التزامن: محاولة ثانية بعد مهلة قصيرة.
        for attempt in range(2):
            try:
                rows = parse_feed(fetch(url), f"official_{category}", publisher)
                duration_ms = int((time.monotonic() - started) * 1000)
                for row in rows:
                    row["source_kind"] = "official"
                    row["publisher"] = publisher
                return rows[:limit_per_feed], None, category, duration_ms
            except Exception as exc:  # noqa: BLE001 - isolate individual feed failures
                last_error = exc
                if attempt == 0:
                    time.sleep(1.5)
        duration_ms = int((time.monotonic() - started) * 1000)
        return [], f"official_{category}: {type(last_error).__name__}", category, duration_ms

    records: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    timings: list[tuple[str, int]] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for rows, error, category, duration_ms in pool.map(fetch_one, OFFICIAL_FEEDS):
            timings.append((category, duration_ms))
            if error:
                errors.append(error)
            for row in rows:
                records.setdefault(row["url"], row)
    result = sorted(
        records.values(), key=lambda row: row.get("published_at") or "", reverse=True
    )
    result_payload = result
    if timings:
        result_payload = result
        SOURCE_TIMINGS.clear()
        SOURCE_TIMINGS.update({f"official_{name}": ms for name, ms in timings})
    return result_payload, errors


# آخر مدة لكل مصدر (مللي ثانية) — تُقاس في كل دورة وتُستخدم لكفاءة الدائرة.
SOURCE_TIMINGS: dict[str, int] = {}


def source_timings() -> dict[str, int]:
    """Durations of the last collection round, per source family."""
    return dict(SOURCE_TIMINGS)
