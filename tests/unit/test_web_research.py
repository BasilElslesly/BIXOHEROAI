
import pytest

from apps.web_research.web_research import UnsafeURLError, _extract, _validate_url


def test_rejects_local_and_private_urls(monkeypatch):
    monkeypatch.setattr("apps.web_research.web_research.socket.getaddrinfo", lambda *a, **k: [(None, None, None, None, ("127.0.0.1", 0))])
    with pytest.raises(UnsafeURLError):
        _validate_url("http://example.com")


def test_rejects_non_http_scheme():
    with pytest.raises(UnsafeURLError):
        _validate_url("file:///etc/passwd")


def test_extracts_title_and_visible_text():
    title, text = _extract(b"<html><head><title>Example title</title></head><body><h1>Hello</h1><script>secret()</script><p>World</p></body></html>")
    assert title == "Example title"
    assert "Hello" in text and "World" in text
    assert "secret" not in text


def test_brave_executable_resolves_installed_browser(monkeypatch):
    from apps.web_research.web_research import _brave_executable
    monkeypatch.setattr("apps.web_research.web_research.shutil.which", lambda name: "/usr/bin/brave-browser" if name == "brave-browser" else None)
    monkeypatch.delenv("BRAVE_EXECUTABLE_PATH", raising=False)
    assert _brave_executable() == "/usr/bin/brave-browser"


def test_wikipedia_language_is_validated():
    from apps.web_research.web_research import _wiki_base

    assert _wiki_base("ar") == "https://ar.wikipedia.org/w/rest.php/v1"
    with pytest.raises(ValueError):
        _wiki_base("ar.wikipedia.org/evil")


def test_wikipedia_search_returns_safe_article_links(monkeypatch):
    import asyncio

    import apps.web_research.web_research as research

    async def fake_get(url, params=None):
        assert url.endswith("/search/page")
        assert params == {"q": "ذكاء اصطناعي", "limit": 2}
        return {"pages": [{"id": 1, "key": "ذكاء اصطناعي", "title": "ذكاء اصطناعي", "description": "موضوع", "excerpt": "<span>ذكاء</span> اصطناعي"}]}

    monkeypatch.setattr(research, "_wiki_get", fake_get)
    result = asyncio.run(research.search_wikipedia("ذكاء اصطناعي", "ar", 2))
    assert result["count"] == 1
    assert result["results"][0]["url"].startswith("https://ar.wikipedia.org/wiki/")
    assert "<span>" not in result["results"][0]["excerpt"]


def test_wikipedia_article_extracts_text_and_license(monkeypatch):
    import asyncio

    import apps.web_research.web_research as research

    async def fake_get(url, params=None):
        assert url.endswith("/page/Test/with_html")
        return {"id": 2, "title": "Test", "latest": {"timestamp": "2026-01-01T00:00:00Z"}, "license": {"title": "CC BY-SA"}, "html": "<html><head><title>Test</title></head><body><h1>Hello</h1><p>World</p></body></html>"}

    monkeypatch.setattr(research, "_wiki_get", fake_get)
    result = asyncio.run(research.read_wikipedia_page("Test", "en", 1000))
    assert result["title"] == "Test"
    assert "Hello" in result["text"] and "World" in result["text"]
    assert result["license"]["title"] == "CC BY-SA"
