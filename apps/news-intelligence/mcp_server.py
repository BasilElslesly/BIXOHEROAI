"""MCP tools for BIXOHEROAI news and local weather intelligence (MCP SDK v2)."""
import asyncio

from mcp.server.mcpserver import MCPServer
from news_intelligence import get_news, get_weather

server = MCPServer(name="bixoheroai-news-intelligence", version="0.1.0", description="Egypt-focused news RSS and Tanta weather tools")

@server.tool()
def tanta_weather() -> dict:
    """Get current weather and a three-day forecast for Tanta, Gharbia, Egypt."""
    return get_weather()

@server.tool()
def egypt_news(limit: int = 25) -> dict:
    """Collect recent Egyptian economic, political, and global news that may affect Egypt from Google News RSS in Arabic and English. Returns source links and publication times; assess impact separately and do not treat headlines as verified financial advice."""
    return get_news(max(1, min(int(limit), 50)))

async def main() -> None:
    await server.run_stdio_async()

if __name__ == "__main__":
    asyncio.run(main())
