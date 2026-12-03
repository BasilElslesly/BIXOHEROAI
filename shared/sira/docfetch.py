"""Fetch and clean documents so SIRA can learn from authoritative pages.

Only plain HTTP GET with a timeout is used, pages are converted to readable
text, and every failure is reported instead of silently swallowed.
"""

from __future__ import annotations

import html
import ipaddress
import re
import socket
import urllib.parse
import urllib.request

USER_AGENT = "BIXO-Hero-AI-SIRA/1.0 (+research agent; document learner)"
REQUEST_TIMEOUT = 25

_DROP_TAGS = ("script", "style", "nav", "footer", "header", "noscript", "svg", "form")

_BLOCKED_PATTERNS = (
    "login",
    "signin",
    "register",
    "checkout",
    "cart",
    "logout",
)


class DocumentFetchError(RuntimeError):
    """Raised when a document cannot be fetched or is not usable."""


def html_to_text(raw: str) -> str:
    """Convert an HTML page into readable plain text."""
    text = raw
    for tag in _DROP_TAGS:
        text = re.sub(rf"<{tag}\b.*?</{tag}>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</(p|div|li|h[1-6]|tr|section)>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    lines = [line for line in lines if line]
    out: list[str] = []
    seen: set[str] = set()
    for line in lines:
        key = line.casefold()
        if key in seen and len(line) < 80:
            continue
        seen.add(key)
        out.append(line)
    return "\n".join(out)


def _assert_public_url(url: str) -> None:
    """Reject anything that is not a public http(s) address.

    The learning tool is callable by every agent, so it must not be usable to
    probe internal services or read private network resources.
    """
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in {"http", "https"}:
        raise DocumentFetchError(f"Only http and https URLs are allowed: {url}")
    host = parsed.hostname
    if not host:
        raise DocumentFetchError(f"URL has no host: {url}")
    if host.casefold() in {"localhost", "localhost.localdomain"}:
        raise DocumentFetchError(f"Local addresses are not allowed: {url}")
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except socket.gaierror as exc:
        raise DocumentFetchError(f"Cannot resolve {host}: {exc}") from exc
    for address in addresses:
        try:
            parsed_address = ipaddress.ip_address(address)
        except ValueError:
            continue
        if (
            parsed_address.is_private
            or parsed_address.is_loopback
            or parsed_address.is_link_local
            or parsed_address.is_reserved
            or parsed_address.is_multicast
        ):
            raise DocumentFetchError(f"Internal addresses are not allowed: {url}")


def fetch_document(url: str, *, timeout: int = REQUEST_TIMEOUT) -> dict[str, str]:
    """Fetch a page and return its title and readable text."""
    lowered = url.casefold()
    if any(pattern in lowered for pattern in _BLOCKED_PATTERNS):
        raise DocumentFetchError(f"URL looks like an interaction page, skipped: {url}")
    _assert_public_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            content_type = response.headers.get("Content-Type", "")
            charset = "utf-8"
            if "charset=" in content_type:
                charset = content_type.split("charset=")[-1].split(";")[0].strip() or "utf-8"
    except Exception as exc:  # noqa: BLE001 - surfaced to the caller
        raise DocumentFetchError(f"{url}: {exc}") from exc
    body = raw.decode(charset, errors="ignore")
    if body.lstrip().lower().startswith("<!doctype html") or "<html" in body[:2000].lower():
        title_match = re.search(r"<title[^>]*>(.*?)</title>", body, flags=re.S | re.I)
        title = html.unescape(re.sub(r"\s+", " ", title_match.group(1))).strip() if title_match else url
        text = html_to_text(body)
    else:
        title = url.rsplit("/", 1)[-1] or url
        text = body.strip()
    if len(text) < 200:
        raise DocumentFetchError(f"{url}: extracted text is too short to learn from")
    return {"url": url, "title": title[:300], "text": text, "content_type": content_type}
