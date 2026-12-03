"""Executable capabilities: SIRA's learning turned into code every agent can run.

A skill tells an agent *how* to do something. A capability *does* it. Until
now SIRA could only write skills, so its learning stayed prose. This module
closes the gap: every method SIRA proved on real failures becomes a small,
read-only function with a stable name that any agent can call in any task.

The implementations here are deliberately conservative:

* read-only: nothing writes to a source, a database row, or a filesystem path
  outside the workspace;
* bounded: every network call has a timeout and a small result cap;
* deterministic where possible: no model call, so the same input always gives
  the same verdict;
* honest: when a source cannot be reached, the capability says so instead of
  guessing.

Each capability declares the skill it came from, so the link between "what
SIRA learned" and "what the agent can execute" stays visible.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable

REQUEST_TIMEOUT = 12
USER_AGENT = "BIXO-Hero-AI-SIRA/1.0 (+research agent)"
MAX_URLS = 8
MAX_TEXT_CHARS = 6000


@dataclass
class Capability:
    """One executable method, with the skill that documents it."""

    name: str
    description: str
    func: Callable[..., Any]
    skill: str = ""
    domains: tuple[str, ...] = ()
    params: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "skill": self.skill,
            "domains": list(self.domains),
            "params": list(self.params),
        }


def _host(url: str) -> str:
    match = re.search(r"https?://([^/]+)", url or "")
    host = match.group(1).lower() if match else ""
    return host[4:] if host.startswith("www.") else host


def _json_get(url: str, timeout: int = REQUEST_TIMEOUT) -> tuple[Any, str]:
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read(2_000_000)
    except urllib.error.HTTPError as exc:
        return None, f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001 - network failures are reported, not raised
        return None, f"{type(exc).__name__}: {str(exc)[:80]}"
    try:
        return json.loads(payload.decode("utf-8", "replace")), ""
    except Exception as exc:  # noqa: BLE001
        return None, f"invalid JSON: {type(exc).__name__}"


# --------------------------------------------------------------------------- #
# Capability 1: is this source the institution itself?
# --------------------------------------------------------------------------- #
def verify_official_source(urls: str) -> dict[str, Any]:
    """Classify sources as first-party institution or wire/press.

    The rule SIRA learned: a statement from the institution itself is a
    primary source; the same statement in a news outlet is not. One primary
    source alone stays "مبدئي"; a primary source plus an independent outlet
    is "متقاطع".
    """
    from shared.sira.verification import is_official_source, is_primary_source

    raw = [item.strip() for item in (urls or "").replace(",", " ").split() if item.strip()]
    rows = []
    official_hosts: set[str] = set()
    publishers: set[str] = set()
    for url in raw[:MAX_URLS]:
        host = _host(url)
        official = is_official_source(url)
        primary = is_primary_source(url)
        if official:
            official_hosts.add(host)
        publishers.add(host)
        rows.append(
            {
                "url": url,
                "host": host,
                "first_party": official,
                "established_outlet": primary,
                "verdict": (
                    "مصدر أولي (الجهة نفسها)" if official
                    else "ناشر معتاد" if primary
                    else "مصدر غير أولي — يحتاج مصدرًا مستقلًا"
                ),
            }
        )
    distinct_press = len({host for host in publishers if host not in official_hosts})
    if official_hosts and distinct_press >= 1:
        grade = "متقاطع"
        reason = "مصدر من الجهة نفسها + ناشر مستقل آخر"
    elif official_hosts:
        grade = "مبدئي"
        reason = "مصدر من الجهة نفسها وحده؛ يحتاج مصدرًا ثانيًا"
    elif distinct_press >= 2:
        grade = "متقاطع"
        reason = "ناشران مستقلان مختلفان"
    elif rows:
        grade = "ادعاء"
        reason = "مصدر واحد فقط؛ لا يُعتمد كحقيقة"
    else:
        grade = "لا مصادر"
        reason = "لم يُمرَّر أي رابط"
    return {"grade": grade, "reason": reason, "sources": rows, "first_party_hosts": sorted(official_hosts)}


# --------------------------------------------------------------------------- #
# Capability 2: two independent prices for the same symbol
# --------------------------------------------------------------------------- #
def crosscheck_market_quote(symbol: str) -> dict[str, Any]:
    """Fetch the same quote from two independent providers and diff them.

    SIRA's rule: never use a price from one provider in a recommendation.
    """
    symbol = (symbol or "").strip().upper()
    if not symbol:
        return {"error": "الرمز مطلوب."}
    results: dict[str, Any] = {}
    # Yahoo distinguishes currency pairs with a trailing "=X" (EURUSD=X).
    chart_symbol = symbol if "=" in symbol else symbol
    if len(symbol) == 6 and symbol.isalpha():
        chart_symbol = f"{symbol}=X"
    chart_url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(chart_symbol)}"
        "?range=5d&interval=1d"
    )
    payload, error = _json_get(chart_url)
    if error and chart_symbol != symbol:
        chart_url = (
            f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}"
            "?range=5d&interval=1d"
        )
        payload, error = _json_get(chart_url)
    if payload and not error:
        try:
            meta = payload["chart"]["result"][0]["meta"]
            results["yahoo"] = {
                "price": meta.get("regularMarketPrice"),
                "currency": meta.get("currency"),
                "previous_close": meta.get("chartPreviousClose"),
                "time": meta.get("regularMarketTime"),
            }
        except Exception as exc:  # noqa: BLE001
            results["yahoo"] = {"error": f"unexpected shape: {type(exc).__name__}"}
    else:
        results["yahoo"] = {"error": error}

    er_url = f"https://open.er-api.com/v6/latest/{urllib.parse.quote(symbol)}"
    payload, error = _json_get(er_url)
    if payload and not error:
        try:
            results["er_api"] = {
                "price": payload.get("rates", {}).get("EGP"),
                "base": payload.get("base_code"),
                "updated": payload.get("time_last_update_utc"),
            }
        except Exception as exc:  # noqa: BLE001
            results["er_api"] = {"error": f"unexpected shape: {type(exc).__name__}"}
    else:
        results["er_api"] = {"error": error}

    yahoo_price = (results.get("yahoo") or {}).get("price")
    er_value = (results.get("er_api") or {}).get("price")
    if isinstance(yahoo_price, (int, float)) and isinstance(er_value, (int, float)) and yahoo_price:
        difference = abs(yahoo_price - er_value)
        spread_pct = round(difference / abs(yahoo_price) * 100, 4)
    else:
        difference = None
        spread_pct = None

    available = sum(1 for value in results.values() if not value.get("error"))
    if available == 2 and spread_pct is not None:
        verdict = "متقاطع" if spread_pct <= 2.0 else "مبدئي — فرق أكبر من 2% بين المصدرين"
    elif available == 1:
        verdict = "مبدئي — مصدر واحد فقط متاح"
    else:
        verdict = "تعذّر جلب أي مصدر"
    return {
        "symbol": symbol,
        "providers": results,
        "difference": difference,
        "spread_pct": spread_pct,
        "verdict": verdict,
        "rule": "لا تدخل سعرًا من مصدر واحد في قرار قابل للتنفيذ.",
    }


# --------------------------------------------------------------------------- #
# Capability 3: do two texts disagree on a number or a date?
# --------------------------------------------------------------------------- #
_NUMBER_RE = re.compile(r"-?\d[\d,.]*\s*%?")
_DATE_RE = re.compile(
    r"(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|\d{1,2}\s+\S+\s+\d{4})"
)


def compare_source_texts(text_a: str, text_b: str) -> dict[str, Any]:
    """Extract the numbers and dates from two texts and report the conflicts.

    This is the check SIRA kept needing: two articles about one event can
    disagree on a figure or a date, and the difference must be surfaced, not
    averaged away.
    """
    def _numbers(text: str) -> list[str]:
        return [match.group(0).strip() for match in _NUMBER_RE.finditer(text or "")]

    def _dates(text: str) -> list[str]:
        return [match.group(0).strip() for match in _DATE_RE.finditer(text or "")]

    numbers_a = _numbers(text_a or "")
    numbers_b = _numbers(text_b or "")
    dates_a = _dates(text_a or "")
    dates_b = _dates(text_b or "")
    only_a = sorted(set(numbers_a) - set(numbers_b))
    only_b = sorted(set(numbers_b) - set(numbers_a))
    date_conflicts = sorted(set(dates_a) - set(dates_b)) + sorted(set(dates_b) - set(dates_a))
    return {
        "numbers_only_in_a": only_a[:20],
        "numbers_only_in_b": only_b[:20],
        "date_conflicts": date_conflicts[:10],
        "numbers_common": sorted(set(numbers_a) & set(numbers_b))[:20],
        "verdict": (
            "تعارض في الأرقام أو التواريخ — لا تعتمد الرقم قبل توضيحه"
            if only_a or only_b or date_conflicts
            else "لا تعارض ظاهر في الأرقام والتواريخ"
        ),
        "rule": "الفرق بين روايتين ليس خطأً في واحدة منهما؛ بل يحتاج تحديد أيهما صحيح ومصدره.",
    }


# --------------------------------------------------------------------------- #
# Capability 4: what is the research circle actually doing right now?
# --------------------------------------------------------------------------- #
def check_research_circle_health(database_url: str = "") -> dict[str, Any]:
    """Read the measured state of SIRA's sources: yield, latency, failures."""
    import asyncio

    async def _read() -> dict[str, Any]:
        from shared.sira.worker import research_circle_report

        url = database_url or ""
        if not url:
            try:
                from app.config import Settings

                url = Settings().database_url or ""
            except Exception:  # noqa: BLE001
                url = ""
        if not url:
            url = "postgresql:///bixoheroai_orchestrator?user=basil"
        return await research_circle_report(url)

    try:
        report = asyncio.run(_read())
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
    health = report.get("source_health") or {}
    stale = [
        family
        for family, row in health.items()
        if int(row.get("failures") or 0) > 0 and not row.get("last_ok_at")
    ]
    return {
        "source_health": health,
        "knowledge": report.get("knowledge") or {},
        "memory": report.get("memory") or {},
        "families_without_ok": stale,
        "rule": "المصدر الذي يفشل متكررًا يُعلَن كفجوة، ولا يُسقط الدائرة.",
    }


CAPABILITIES: tuple[Capability, ...] = (
    Capability(
        name="verify_official_source",
        description=(
            "أداة سيرا: صنّف روابط المصدر هل هي من الجهة الرسمية نفسها (بيان أو إحصاء) "
            "أم من ناشر ناقل، ثم أعطِ التصنيف (متقاطع/مبدئي/ادعاء) وسببه. "
            "استخدمها قبل بناء أي رقم أو قرار على مصدر واحد."
        ),
        func=verify_official_source,
        skill="official-statement-verification",
        params=("urls",),
    ),
    Capability(
        name="crosscheck_market_quote",
        description=(
            "أداة سيرا: اجلب سعر الأصل من مصدرين مستقلين وقارن بينهما وأعطِ نسبة الفرق "
            "والتصنيف. لا تستخدم سعرًا من مصدر واحد في توصية أو قرار."
        ),
        func=crosscheck_market_quote,
        skill="market-claim-crosscheck",
        params=("symbol",),
    ),
    Capability(
        name="compare_source_texts",
        description=(
            "أداة سيرا: استخرج الأرقام والتواريخ من نصين واذكر ما اتفق وما تعارض. "
            "استخدمها عند مقارنة روايتين عن الحدث نفسه قبل اعتماد أي رقم."
        ),
        func=compare_source_texts,
        skill="source-crosschecking-procedure",
        params=("text_a", "text_b"),
    ),
    Capability(
        name="check_research_circle_health",
        description=(
            "أداة سيرا: اقرأ حالة دائرة البحث المقيسة (العائد لكل مصدر وزمن الاستجابة "
            "أداة سيرا: اقرأ حالة دائرة البحث المقيسة (العادد لكل مصدر وزن الاستجابة "
            "والإخفاقات) ومخزون المعرفة والذاكرة. "
            "استخدمها عند تحديد إن كان المصدر متعثرًا."
        ),
        func=check_research_circle_health,
        skill="source-crosschecking-procedure",
        params=(),
    ),
)


def capabilities_for(domain: str = "") -> list[Capability]:
    """Every capability is available to every agent; domains may narrow later."""
    return list(CAPABILITIES)


def capability(name: str) -> Capability | None:
    for item in CAPABILITIES:
        if item.name == name:
            return item
    return None
