"""Read-only MCP configuration preflight and live toolset state."""
from __future__ import annotations
import json,shutil
from pathlib import Path
def inspect_mcp_health(config_path: str,toolsets_by_name: dict[str,object]) -> dict:
    try: config=json.loads(Path(config_path).read_text(encoding="utf-8"))
    except Exception as exc:return {"status":"degraded","error":type(exc).__name__,"servers":[]}
    servers=[]
    for name,spec in (config.get("mcpServers") or {}).items():
        command=str(spec.get("command") or ""); resolved=command if command.startswith("/") else shutil.which(command)
        cwd=Path(str(spec.get("cwd") or ".")); executable_ok=bool(resolved and Path(resolved).exists()) if command.startswith("/") else bool(resolved)
        cwd_ok=cwd.is_dir(); toolset=toolsets_by_name.get(name); running=bool(getattr(toolset,"is_running",False)) if toolset is not None else False
        servers.append({"name":name,"configured":True,"executable_ready":executable_ok,"cwd_ready":cwd_ok,"connection_state":"connected" if running else "lazy_not_connected","status":"ready" if executable_ok and cwd_ok else "degraded"})
    return {"status":"ok" if all(x["status"]=="ready" for x in servers) else "degraded","mode":"lazy_per_domain","configured":len(servers),"servers":servers}


async def probe_mcp_servers(config_path: str, timeout_seconds: float = 10.0) -> dict:
    """Perform read-only MCP initialize/list_tools handshakes for configured stdio servers."""
    import asyncio, os
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client, StdioServerParameters
    try: config=json.loads(Path(config_path).read_text(encoding="utf-8"))
    except Exception as exc: return {"status":"degraded","error":type(exc).__name__,"servers":[]}
    semaphore=asyncio.Semaphore(3)
    async def probe(name: str, spec: dict) -> dict:
        command=str(spec.get("command") or "")
        args=[str(x) for x in spec.get("args",[])]
        cwd=str(spec.get("cwd") or ".")
        resolved=command if command.startswith("/") else shutil.which(command)
        if not resolved or (command.startswith("/") and not Path(resolved).exists()) or not Path(cwd).is_dir():
            return {"name":name,"status":"not_ready","tools":0,"error":"executable_or_cwd_missing"}
        params=StdioServerParameters(command=resolved,args=args,env=spec.get("env"),cwd=cwd)
        async with semaphore:
            try:
                async with asyncio.timeout(timeout_seconds):
                    with open(os.devnull,"w",encoding="utf-8") as errlog:
                        async with stdio_client(params,errlog=errlog) as (read_stream,write_stream):
                            async with ClientSession(read_stream,write_stream) as session:
                                initialized=await session.initialize()
                                tools=await session.list_tools()
                                return {"name":name,"status":"healthy","tools":len(tools.tools),
                                        "server_name":getattr(getattr(initialized,"serverInfo",None),"name",None)}
            except TimeoutError:
                return {"name":name,"status":"timeout","tools":0,"error":"handshake_timeout"}
            except Exception as exc:
                return {"name":name,"status":"unhealthy","tools":0,"error":type(exc).__name__}
    results=await asyncio.gather(*(probe(name,spec) for name,spec in (config.get("mcpServers") or {}).items()))
    return {"status":"ok" if all(x["status"]=="healthy" for x in results) else "degraded",
            "mode":"read_only_initialize_and_list_tools","servers":results}
