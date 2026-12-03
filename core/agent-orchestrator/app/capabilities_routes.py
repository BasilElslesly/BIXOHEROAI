"""Owner-only capability inventory: connectors, MCP plugins and browser."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool

from app.auth import require_owner_access
from app.browser_gateway import BROWSER
from app.connectors import report
from app.mcp_health import inspect_mcp_health, probe_mcp_servers

router = APIRouter(prefix="/v1/capabilities", tags=["capabilities"])


@router.get("")
async def capabilities(request: Request, _: None = Depends(require_owner_access)) -> dict:
    factory = getattr(request.app.state, "factory", None)
    toolsets = getattr(factory, "toolsets_by_name", {}) if factory is not None else {}
    from app.config import get_settings

    mcp = await run_in_threadpool(
        inspect_mcp_health, get_settings().mcp_config_path, toolsets
    )
    browser = await BROWSER.status()
    connectors = report()
    return {
        "status": "ok",
        "connectors": connectors,
        "mcp": mcp,
        "browser": browser,
        "accounts": {
            "note": "ربط الحسابات يتم يدويًا داخل متصفح المالك؛ لا تُقرأ كلمات المرور ولا تُطبع.",
            "login_surfaces": [
                {"id": "google", "name": "Google", "url": "https://accounts.google.com/"},
                {"id": "gmail", "name": "Gmail", "url": "https://mail.google.com/"},
                {"id": "outlook", "name": "Outlook", "url": "https://outlook.live.com/"},
                {"id": "notion", "name": "Notion", "url": "https://www.notion.so/login"},
                {"id": "linear", "name": "Linear", "url": "https://linear.app/login"},
                {"id": "github", "name": "GitHub", "url": "https://github.com/login"},
                {"id": "slack", "name": "Slack", "url": "https://slack.com/signin"},
                {"id": "whatsapp", "name": "WhatsApp Web", "url": "https://web.whatsapp.com/"},
            ],
        },
    }


@router.post("/plugins/probe")
async def probe_plugins(request: Request, _: None = Depends(require_owner_access)) -> dict:
    from app.config import get_settings

    return await probe_mcp_servers(get_settings().mcp_config_path)
