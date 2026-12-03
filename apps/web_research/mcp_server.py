"""MCP entry point for BIXO's read-only web research tools."""
import asyncio

from mcp.server.mcpserver import MCPServer

from web_research import (
    browser_open_webpage,
    open_webpage,
    read_wikipedia_page,
    search_web,
    search_wikipedia,
)

server = MCPServer(
    name="bixo-web-research",
    version="1.0.0",
    description="Read-only public web search and page extraction with SSRF protections",
)


@server.tool()
async def search_public_web(query: str, max_results: int = 6) -> dict:
    """Search the public web. Returns source titles, snippets, and URLs; open sources before relying on material claims."""
    return await search_web(query, max_results)


@server.tool()
async def open_public_webpage(url: str) -> dict:
    """Read a public HTTP/HTTPS webpage and extract its title and text. GET only; no login, forms, clicks, downloads, or JavaScript."""
    return await open_webpage(url)


@server.tool()
async def browse_public_webpage_with_brave(url: str) -> dict:
    """Render a public webpage with the installed Brave browser and read visible content. Read-only: no clicks, logins, forms, downloads, or submissions."""
    return await browser_open_webpage(url)


@server.tool()
async def search_wikipedia_pages(query: str, language: str = "ar", limit: int = 5) -> dict:
    """Search public Wikipedia articles via the official MediaWiki REST API; read-only and no API key required."""
    return await search_wikipedia(query, language, limit)


@server.tool()
async def read_wikipedia_article(title: str, language: str = "ar", max_chars: int = 16000) -> dict:
    """Read a public Wikipedia article with revision and license metadata; GET only, no editing or authentication."""
    return await read_wikipedia_page(title, language, max_chars)


async def main() -> None:
    await server.run_stdio_async()


if __name__ == "__main__":
    asyncio.run(main())
