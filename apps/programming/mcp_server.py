"""Restricted MCP bridge exposing BIXO's guarded code patch and fixed checks to OpenCode."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path("/home/basil/BIXOHEROAI").resolve()
sys.path.insert(0, str(PROJECT_ROOT / "core/agent-orchestrator"))

from app.self_development import apply_bixo_patch
from app.self_development import run_bixo_project_check as _run_bixo_project_check
from mcp.server.mcpserver import MCPServer

server = MCPServer(
    name="bixo-restricted-development",
    version="1.0.0",
    description="Owner-scoped code patching and fixed project checks; no arbitrary shell or deletion",
)

@server.tool()
def apply_bixo_code_patch(patch: str) -> str:
    """Apply a validated, non-deleting unified diff to allowed BIXO source/documentation paths only."""
    return apply_bixo_patch(patch)

@server.tool()
def run_bixo_project_check(check: str) -> str:
    """Run only git_status, git_diff_check, unit_tests, or compile_orchestrator; arbitrary commands are rejected."""
    allowed = {"git_status", "git_diff_check", "unit_tests", "compile_orchestrator"}
    if check not in allowed:
        raise ValueError(f"الفحص غير مسموح. الاختيارات: {', '.join(sorted(allowed))}")
    return _run_bixo_project_check(check)  # type: ignore[arg-type]

async def main() -> None:
    await server.run_stdio_async()

if __name__ == "__main__":
    asyncio.run(main())
