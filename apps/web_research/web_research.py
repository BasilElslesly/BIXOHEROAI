"""Safe, read-only web search and page extraction for BIXO.

This module deliberately performs HTTP GET requests only. It does not run page
scripts, submit forms, download files, or access private/local network targets.
"""
from __future__ import annotations

import asyncio
import ipaddress
import os
import shutil
import socket
from html.parser import HTMLParser
from typing import ClassVar
from urllib.parse import parse_qs, quote_plus, unquote, urljoin, urlparse

import httpx
from playwright.sync_api import sync_playwright

USER_AGENT = "BIXO-WebResearch/1.0 (+read-only)"
MAX_RESPONSE_BYTES = 1_500_000
MAX_TEXT_CHARS = 18_000
ALLOWED_SCHEMES = {"http", "https"}


class UnsafeURLError(ValueError):
    pass


def _validate_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise UnsafeURLError("Only public HTTP and HTTPS pages are supported.")
    if not parsed.hostname or parsed.username or parsed.password:
        raise UnsafeURLError("Invalid URL or embedded credentials.")
    host = parsed.hostname.rstrip(".").lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".localhost", ".local", ".internal")):
        raise UnsafeURLError("Local and internal network addresses are blocked.")
    try:
        addresses = {ipaddress.ip_address(item[4][0].split("%")[0]) for item in socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)}
    except (OSError, ValueError) as exc:
        raise UnsafeURLError("The destination host could not be resolved safely.") from exc
    if not addresses or any(not address.is_global for address in addresses):
        raise UnsafeURLError("Private, reserved, and non-public network addresses are blocked.")
    return url.strip()


async def _fetch(url: str, *, max_redirects: int = 4) -> tuple[str, str, bytes]:
    current = _validate_url(url)
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1"}
    async with httpx.AsyncClient(timeout=18.0, follow_redirects=False, headers=headers) as client:
        for hop in range(max_redirects + 1):
            async with client.stream("GET", current) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location or hop >= max_redirects:
                        raise RuntimeError("Too many or invalid redirects.")
                    current = _validate_url(urljoin(current, location))
                    continue
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").lower()
                if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
                    raise ValueError(f"Unsupported content type: {content_type or 'unknown'}")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise ValueError("Page exceeds the 1.5 MB reading limit.")
                return current, content_type, bytes(body)
    raise RuntimeError("Unable to fetch page.")


class _TextExtractor(HTMLParser):
    BLOCKED: ClassVar[frozenset[str]] = frozenset(
        {"script", "style", "noscript", "svg", "iframe", "form", "nav", "footer"}
    )
    BLOCKS: ClassVar[frozenset[str]] = frozenset(
        {"p", "div", "article", "section", "main", "br", "li", "h1", "h2", "h3", "h4", "tr"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self.in_title = False
        self.skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in self.BLOCKED:
            self.skip_depth += 1
        if tag == "title":
            self.in_title = True
        if self.skip_depth == 0 and tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "title":
            self.in_title = False
        if tag in self.BLOCKED and self.skip_depth:
            self.skip_depth -= 1
        if self.skip_depth == 0 and tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        text = " ".join(data.split())
        if not text:
            return
        if self.in_title:
            self.title_parts.append(text)
        if self.skip_depth == 0:
            self.parts.append(text)


def _extract(html: bytes) -> tuple[str, str]:
    parser = _TextExtractor()
    parser.feed(html.decode("utf-8", errors="replace"))
    title = " ".join(parser.title_parts).strip()
    text = "\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip())
    return title, text[:MAX_TEXT_CHARS]


class _SearchParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._anchor: dict[str, str] | None = None
        self._capture_snippet = False
        self._snippet = ""

    def handle_starttag(self, tag: str, attrs) -> None:
        attrs = dict(attrs)
        classes = set((attrs.get("class") or "").split())
        if tag == "a" and "result__a" in classes:
            self._anchor = {"url": attrs.get("href", ""), "title": ""}
        if "result__snippet" in classes:
            self._capture_snippet = True
            self._snippet = ""

    def handle_data(self, data: str) -> None:
        if self._anchor is not None:
            self._anchor["title"] += data
        if self._capture_snippet:
            self._snippet += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._anchor is not None:
            raw = self._anchor["url"]
            parsed = urlparse(raw)
            if parsed.netloc.endswith("duckduckgo.com") and parsed.path.startswith("/l/"):
                raw = parse_qs(parsed.query).get("uddg", [""])[0]
            raw = unquote(raw)
            if raw.startswith(("https://", "http://")) and self._anchor["title"].strip():
                self.results.append({"title": self._anchor["title"].strip(), "url": raw, "snippet": self._snippet.strip()[:700]})
            self._anchor = None
        if self._capture_snippet and tag in {"div", "td"}:
            self._capture_snippet = False


async def search_web(query: str, max_results: int = 6) -> dict:
    """Search the public web and return result titles, snippets, and source URLs."""
    query = " ".join(query.split())
    if not query or len(query) > 500:
        raise ValueError("Search query must contain 1-500 characters.")
    limit = max(1, min(int(max_results), 8))
    search_url = "https://html.duckduckgo.com/html/?q=" + quote_plus(query)
    _, _, body = await _fetch(search_url)
    parser = _SearchParser()
    parser.feed(body.decode("utf-8", errors="replace"))
    results = []
    seen = set()
    for item in parser.results:
        try:
            safe_url = _validate_url(item["url"])
        except UnsafeURLError:
            continue
        if safe_url in seen:
            continue
        seen.add(safe_url)
        results.append({**item, "url": safe_url})
        if len(results) >= limit:
            break
    return {"query": query, "provider": "DuckDuckGo HTML", "count": len(results), "results": results}


async def open_webpage(url: str) -> dict:
    """Open a public web page using a bounded read-only GET and extract readable text."""
    final_url, content_type, body = await _fetch(url)
    title, text = _extract(body)
    return {
        "requested_url": url,
        "final_url": final_url,
        "title": title,
        "content_type": content_type,
        "text": text,
        "truncated": len(text) >= MAX_TEXT_CHARS,
        "fetched_bytes": len(body),
        "mode": "read_only_http_no_javascript",
    }


def _brave_executable() -> str:
    """Resolve the installed Brave executable without assuming Google Chrome."""
    configured = os.getenv("BRAVE_EXECUTABLE_PATH")
    executable = configured or shutil.which("brave-browser") or shutil.which("brave")
    if not executable or not os.path.isfile(executable):
        raise RuntimeError("Brave Browser executable not found. Set BRAVE_EXECUTABLE_PATH.")
    return executable


def _browser_open_sync(url: str) -> dict:
    """Use an isolated, headless Brave instance to render a public page read-only."""
    safe_url = _validate_url(url)
    executable = _brave_executable()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=executable,
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        try:
            context = browser.new_context(
                java_script_enabled=True,
                accept_downloads=False,
                service_workers="block",
                ignore_https_errors=False,
            )

            def guard_route(route):
                request_url = route.request.url
                if request_url.startswith(("data:", "blob:", "about:")):
                    route.continue_()
                    return
                try:
                    _validate_url(request_url)
                except (UnsafeURLError, ValueError):
                    route.abort("blockedbyclient")
                    return
                route.continue_()

            context.route("**/*", guard_route)
            page = context.new_page()
            response = page.goto(safe_url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(700)
            title = page.title()
            text = page.locator("body").inner_text(timeout=10000)[:MAX_TEXT_CHARS]
            return {
                "requested_url": safe_url,
                "final_url": page.url,
                "title": title,
                "text": text,
                "status": response.status if response else None,
                "mode": "brave_playwright_read_only_rendered",
                "javascript_enabled": True,
                "truncated": len(text) >= MAX_TEXT_CHARS,
            }
        finally:
            browser.close()


async def browser_open_webpage(url: str) -> dict:
    """Render a public page in isolated Brave and return visible text; no clicks or submissions."""
    return await asyncio.to_thread(_browser_open_sync, url)

# Wikipedia / MediaWiki REST API integration (public, read-only GET requests).
import html as _html
import re
from urllib.parse import quote as _quote

_WIKI_LANGUAGE = re.compile(r"^[a-z][a-z0-9-]{0,11}$")
_WIKI_MAX_BYTES = 2_000_000

def _wiki_base(language: str) -> str:
    language = language.strip().lower()
    if not _WIKI_LANGUAGE.fullmatch(language):
        raise ValueError("لغة ويكيبيديا غير صالحة.")
    return f"https://{language}.wikipedia.org/w/rest.php/v1"

async def _wiki_get(url: str, params: dict | None = None) -> dict:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True, headers=headers) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        if len(response.content) > _WIKI_MAX_BYTES:
            raise ValueError("استجابة ويكيبيديا أكبر من الحد المسموح.")
        return response.json()

async def search_wikipedia(query: str, language: str = "ar", limit: int = 5) -> dict:
    """Search Wikipedia pages in Arabic or another language using the official read-only REST API."""
    query = query.strip()
    if not query or len(query) > 300:
        raise ValueError("عبارة البحث لازم تكون بين حرف واحد و300 حرف.")
    limit = max(1, min(int(limit), 10))
    base = _wiki_base(language)
    data = await _wiki_get(f"{base}/search/page", {"q": query, "limit": limit})
    pages = []
    for item in data.get("pages", [])[:limit]:
        excerpt = re.sub(r"<[^>]+>", " ", str(item.get("excerpt") or ""))
        excerpt = " ".join(_html.unescape(excerpt).split())
        key = str(item.get("key") or item.get("title") or "")
        pages.append({
            "title": item.get("title"),
            "description": item.get("description"),
            "excerpt": excerpt,
            "url": f"https://{language}.wikipedia.org/wiki/{_quote(key.replace(' ', '_'), safe='')}" if key else None,
            "page_id": item.get("id"),
        })
    return {"query": query, "language": language, "count": len(pages), "source": "MediaWiki REST API", "results": pages}

async def read_wikipedia_page(title: str, language: str = "ar", max_chars: int = 16000) -> dict:
    """Read the latest public Wikipedia article and return plain text, revision and license metadata."""
    title = title.strip()
    if not title or len(title) > 300:
        raise ValueError("عنوان المقال لازم يكون بين حرف واحد و300 حرف.")
    base = _wiki_base(language)
    encoded_title = _quote(title.replace(" ", "_"), safe="")
    data = await _wiki_get(f"{base}/page/{encoded_title}/with_html")
    html_content = str(data.get("html") or "")
    extracted_title, text = _extract(html_content.encode("utf-8", errors="replace"))
    max_chars = max(500, min(int(max_chars), 20000))
    return {
        "title": data.get("title") or extracted_title or title,
        "page_id": data.get("id"),
        "revision": data.get("latest"),
        "license": data.get("license"),
        "url": f"https://{language}.wikipedia.org/wiki/{encoded_title}",
        "text": text[:max_chars],
        "truncated": len(text) > max_chars,
        "source": "MediaWiki REST API",
    }
