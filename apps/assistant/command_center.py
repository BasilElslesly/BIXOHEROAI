"""Command Center: the owner's primary web surface.

The Telegram dashboard stays for quick control, approvals and alerts; this module
serves the unified operating view in the browser: four live KPI cards and the seven
operating centres the owner specified.

It is deliberately a *reader*: every number comes from the orchestrator's existing
read-only endpoints (health, approvals, dashboard projects/memory, operations file).
The workspace explorer, diff viewer and journal tail are also read-only: they accept
no shell command, refuse secrets/traversal, and never write. Nothing here changes
permissions or moves ownership.

Auth is unchanged: every route depends on the existing web session, and the owner
role is required for owner-only data.

Unified BIXO platform
---------------------
``/command-center`` serves the unified BIXO HERO AI platform HTML when the
standalone file ``apps/assistant/bixo_platform.html`` is present. The legacy
inline page (``COMMAND_CENTER_HTML``) is kept as a fallback so any rollback can
flip ``BIXO_PLATFORM_UNIFIED=0`` in the service drop-in without code edits.

Both pages are present, but only one is served at a time per request. The HUD
endpoint (``/hud``) and the existing ``/api/cc/hud/*`` JSON surface are owned by
the companion module ``apps.assistant.hud``; this module never reimplements them.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

try:
    from app import identity
except ImportError:  # script mode: the orchestrator path is added by the caller
    import identity

router = APIRouter()

# The session checker lives in web_chat (it owns the cookie secret). Injecting it
# keeps a single source of truth for authentication instead of duplicating it here.
_OWNER_CHECK = None


def configure(owner_check) -> None:
    """Called once by web_chat with its existing owner-session dependency."""
    global _OWNER_CHECK
    _OWNER_CHECK = owner_check


async def require_owner(request: Request) -> "identity.Account":
    if _OWNER_CHECK is None:
        raise HTTPException(status_code=503, detail="Command Center is not configured.")
    account = await _OWNER_CHECK(request)
    if account is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    if getattr(account, "role", "") != "owner":
        raise HTTPException(status_code=403, detail="هذه الصلاحية للمالك فقط.")
    return account

OWNER_TOKEN = os.getenv("BIXOHEROAI_OWNER_API_TOKEN", "")
OPS_FILE = Path(os.getenv("BIXO_OPS_FILE", str(Path.home() / ".local/state/bixoheroai/operations.json")))

#: Path to the unified BIXO platform page. When present and not disabled by env
#: ``BIXO_PLATFORM_UNIFIED=0``, ``/command-center`` serves it instead of the
#: legacy inline HTML. The HUD module (``apps.assistant.hud``) is unaffected.
PLATFORM_FILE = Path(__file__).with_name("bixo_platform.html")

# ---------------------------------------------------------------------------
# Read-only workspace explorer, diff viewer and service log tail.
# These routes never write, execute user input, or accept a shell command.
# ---------------------------------------------------------------------------
WORKSPACE_ROOT = Path(os.getenv("BIXOHEROAI_WORKSPACE", "/home/basil/BIXOHEROAI")).resolve()
LOG_UNIT = os.getenv("BIXO_LOG_UNIT", "bixo-agent-orchestrator.service")

_DENIED_PARTS = {
    ".git", ".ssh", ".gnupg", "venv", ".venv", "node_modules", "__pycache__",
    "secrets", "credentials", ".env.d", "data/security",
}
_DENIED_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".kdbx", ".sqlite", ".db"}
_MAX_FILE_BYTES = 300_000
_MAX_DIFF_BYTES = 300_000


def _workspace_path(relative: str) -> Path:
    """Resolve a repo-relative path and refuse traversal or secret locations."""
    raw = (relative or "").strip().replace("\\", "/")
    if "\x00" in raw or raw.startswith("-"):
        raise HTTPException(400, "مسار غير صالح.")
    if raw.startswith("/") or raw.startswith("~"):
        raise HTTPException(400, "المسار يجب أن يكون نسبيًا داخل المشروع.")
    candidate = (WORKSPACE_ROOT / raw).resolve()
    if candidate != WORKSPACE_ROOT and WORKSPACE_ROOT not in candidate.parents:
        raise HTTPException(403, "المسار خارج مساحة المشروع.")
    parts = candidate.relative_to(WORKSPACE_ROOT).parts
    if any(part in _DENIED_PARTS for part in parts):
        raise HTTPException(403, "هذا المسار محجوب (أسرار أو إدارة إصدارات).")
    if candidate.name.startswith(".env") or candidate.suffix.casefold() in _DENIED_SUFFIXES:
        raise HTTPException(403, "هذا الملف محجوب (أسرار أو قاعدة بيانات).")
    return candidate


@router.get("/api/cc/workspace")
async def command_center_workspace(
    path: str = Query(default="", max_length=500),
    account: "identity.Account" = Depends(require_owner),
) -> dict:
    """List one directory inside the repo; read-only and secret-filtered."""
    directory = _workspace_path(path)
    if not directory.is_dir():
        raise HTTPException(404, "المجلد غير موجود.")
    entries = []
    for item in sorted(directory.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold())):
        if item.name in _DENIED_PARTS or item.name.startswith(".env") or item.suffix.casefold() in _DENIED_SUFFIXES:
            continue
        try:
            stat = item.stat()
        except OSError:
            continue
        entries.append({
            "name": item.name,
            "path": str(item.relative_to(WORKSPACE_ROOT)),
            "type": "dir" if item.is_dir() else "file",
            "size": 0 if item.is_dir() else stat.st_size,
            "modified": int(stat.st_mtime),
        })
        if len(entries) >= 500:
            break
    return {"path": str(directory.relative_to(WORKSPACE_ROOT)), "entries": entries, "truncated": len(entries) >= 500}


@router.get("/api/cc/file")
async def command_center_file(
    path: str = Query(min_length=1, max_length=500),
    account: "identity.Account" = Depends(require_owner),
) -> dict:
    """Return one UTF-8 text file for viewing; binary and oversized files are refused."""
    target = _workspace_path(path)
    if not target.is_file():
        raise HTTPException(404, "الملف غير موجود.")
    size = target.stat().st_size
    if size > _MAX_FILE_BYTES:
        raise HTTPException(413, "الملف أكبر من حد العرض المسموح.")
    data = target.read_bytes()
    if b"\x00" in data[:4096]:
        raise HTTPException(415, "ملف ثنائي غير قابل للعرض.")
    return {
        "path": str(target.relative_to(WORKSPACE_ROOT)),
        "size": size,
        "content": data.decode("utf-8", errors="replace"),
    }


@router.get("/api/cc/diff")
async def command_center_diff(
    path: str = Query(default="", max_length=500),
    account: "identity.Account" = Depends(require_owner),
) -> dict:
    """Show the current git diff (working tree) for one path or the whole repo."""
    import subprocess

    args = ["git", "-C", str(WORKSPACE_ROOT), "diff", "--no-color", "--no-ext-diff"]
    if path.strip():
        args.extend(["--", str(_workspace_path(path).relative_to(WORKSPACE_ROOT))])
    try:
        completed = subprocess.run(args, capture_output=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HTTPException(503, f"تعذر قراءة الفروقات: {type(exc).__name__}") from exc
    if completed.returncode != 0:
        raise HTTPException(503, "git diff فشل.")
    diff = completed.stdout[:_MAX_DIFF_BYTES].decode("utf-8", errors="replace")
    return {"path": path, "diff": diff, "truncated": len(completed.stdout) > _MAX_DIFF_BYTES}


@router.get("/api/cc/logs")
async def command_center_logs(
    lines: int = Query(default=200, ge=20, le=500),
    account: "identity.Account" = Depends(require_owner),
) -> dict:
    """Tail one allow-listed systemd user unit. Input is never passed to a shell."""
    import re
    import subprocess

    if not re.fullmatch(r"[A-Za-z0-9_.@-]{1,120}", LOG_UNIT):
        raise HTTPException(500, "وحدة السجل غير صالحة.")
    try:
        completed = subprocess.run(
            ["journalctl", "--user", "-u", LOG_UNIT, "-n", str(lines), "--no-pager", "-o", "short-iso"],
            capture_output=True, timeout=15, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HTTPException(503, f"تعذر قراءة السجل: {type(exc).__name__}") from exc
    text = completed.stdout.decode("utf-8", errors="replace")
    return {"unit": LOG_UNIT, "lines": lines, "log": text[-200_000:], "returncode": completed.returncode}


def _use_platform() -> bool:
    flag = os.getenv("BIXO_PLATFORM_UNIFIED", "1").strip().lower()
    if flag in {"0", "false", "no", "off"}:
        return False
    return PLATFORM_FILE.exists()

AGENT_ROSTER: tuple[tuple[str, str, str], ...] = (
    ("basillio", "🧭", "BASILLIO — التنسيق المركزي والتحكم"),
    ("bixo", "💻", "BIXO — التنفيذ البرمجي الوحيد"),
    ("vira", "🛡️", "VIRA — الهندسة والأمن"),
    ("niro", "📣", "NIRO — النمو والتسويق"),
    ("wavica", "💰", "WAVICA — المالية والمحاسبة"),
    ("sira", "🔍", "SIRA — البحث والتحقق"),
    ("tiro", "📈", "TIRO — التداول والاستثمار"),
    ("diva", "🎨", "DIVA — إنتاج المحتوى"),
    ("fino", "🧾", "FINO — النظام المحاسبي (تحت WAVICA)"),
)


def _orchestrator() -> str:
    return os.getenv("BIXOHEROAI_WEB_ORCHESTRATOR_URL", "http://127.0.0.1:8034").rstrip("/")


def _headers() -> dict[str, str]:
    return {"X-BIXOHEROAI-Owner-Token": OWNER_TOKEN} if OWNER_TOKEN else {}


async def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(f"{_orchestrator()}{path}", params=params, headers=_headers())
    if response.status_code != 200:
        return None
    try:
        return response.json()
    except ValueError:
        return None


def _operations() -> list[dict[str, Any]]:
    try:
        rows = json.loads(OPS_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return []
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


@router.get("/api/cc/summary")
async def command_center_summary(account: "identity.Account" = Depends(require_owner)) -> dict:
    """Four KPI cards: agents, projects, approvals, tasks."""
    health = await _get("/health") or {}
    approvals = (await _get("/v1/agent/approvals") or {}).get("approvals", [])
    projects = (await _get("/v1/dashboard/projects", {"limit": 100}) or {}).get("projects", [])
    memory = await _get("/v1/dashboard/memory/stats") or {}
    ops = _operations()

    running = [row for row in ops if row.get("status") == "running"]
    completed = [row for row in ops if row.get("status") == "completed"]
    failed = [row for row in ops if row.get("status") in {"failed", "blocked"}]
    return {
        "header": {
            "product": "BIXO HERO AI",
            "subtitle": "Unified Agent Operating System",
            "title": "BIXO HERO COMMAND CENTER",
        },
        "kpis": {
            "agents": {"value": len(AGENT_ROSTER), "label": "الوكلاء", "hint": "حالة الاتصال والتشغيل"},
            "projects": {
                "value": len(projects),
                "label": "المشروعات",
                "hint": "مفتوحة وقيد التنفيذ",
                "open": len([p for p in projects if p.get("status") in {"قيد العمل", "حديث"}]),
            },
            "approvals": {"value": len(approvals), "label": "الموافقات", "hint": "في انتظار المالك"},
            "tasks": {
                "value": len(ops),
                "label": "المهام",
                "hint": "ناجحة وفاشلة وجارية",
                "running": len(running),
                "completed": len(completed),
                "failed": len(failed),
            },
        },
        "health": {
            "status": health.get("status", "غير معروف"),
            "auth": health.get("auth", "—"),
            "persistence": health.get("persistence", "—"),
            "estop": bool((health.get("estop") or {}).get("enabled")),
            "mcp": health.get("mcp", {}),
        },
        "memory": {"total": memory.get("total", 0), "embedded": memory.get("embedded", 0)},
    }


@router.get("/api/cc/agents")
async def command_center_agents(account: "identity.Account" = Depends(require_owner)) -> dict:
    health = await _get("/health") or {}
    estop = bool((health.get("estop") or {}).get("enabled"))
    ops = _operations()
    registry = {}
    try:
        payload = await _get("/v1/basillio/agents") or {}
        registry = {row.get("agent_id"): row for row in payload.get("agents", [])}
    except Exception:  # noqa: BLE001 - roster still renders if the registry read fails
        registry = {}
    agents = []
    for agent_id, emoji, title in AGENT_ROSTER:
        related = [row for row in ops if row.get("agent") == agent_id]
        definition = registry.get(agent_id, {})
        agents.append(
            {
                "id": agent_id,
                "emoji": emoji,
                "title": title,
                "status": "موقوف" if estop else "متصل",
                "operations": len(related),
                "last_operation": related[-1].get("task") if related else "",
                "purpose": definition.get("purpose", ""),
                "domains": definition.get("assigned_domains", []),
                "may_receive_delegations": definition.get("may_receive_delegations"),
                "system_only": definition.get("system_only", agent_id == "fino"),
            }
        )
    return {"count": len(agents), "agents": agents}


@router.get("/api/cc/projects")
async def command_center_projects(
    account: "identity.Account" = Depends(require_owner),
    q: str = Query(default="", max_length=120),
    status: str = Query(default="", max_length=40),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict:
    payload = await _get("/v1/dashboard/projects", {"q": q, "status": status, "limit": limit}) or {}
    return {"count": payload.get("count", 0), "projects": payload.get("projects", [])}


@router.get("/api/cc/projects/{slug}")
async def command_center_project(
    slug: str, account: "identity.Account" = Depends(require_owner)
) -> dict:
    detail = await _get(f"/v1/dashboard/projects/{slug}")
    if detail is None:
        raise HTTPException(404, "المشروع غير موجود.")
    return detail


@router.get("/api/cc/memory")
async def command_center_memory(
    account: "identity.Account" = Depends(require_owner),
    q: str = Query(default="", max_length=200),
    group: str = Query(default="", max_length=30),
    limit: int = Query(default=12, ge=1, le=50),
) -> dict:
    payload = await _get("/v1/dashboard/memory", {"q": q, "group": group, "limit": limit}) or {}
    stats = await _get("/v1/dashboard/memory/stats") or {}
    return {
        "count": payload.get("count", 0),
        "authority": "reference_only",
        "results": payload.get("results", []),
        "stats": stats,
    }


@router.get("/api/cc/memory/{memory_id}")
async def command_center_memory_item(
    memory_id: int, account: "identity.Account" = Depends(require_owner)
) -> dict:
    detail = await _get(f"/v1/dashboard/memory/{memory_id}")
    if detail is None:
        raise HTTPException(404, "سجل الذاكرة غير موجود.")
    return detail


@router.get("/api/cc/approvals")
async def command_center_approvals(account: "identity.Account" = Depends(require_owner)) -> dict:
    payload = await _get("/v1/agent/approvals") or {}
    return {"count": payload.get("count", 0), "approvals": payload.get("approvals", [])}


@router.get("/api/cc/tasks")
async def command_center_tasks(account: "identity.Account" = Depends(require_owner)) -> dict:
    ops = _operations()
    return {
        "count": len(ops),
        "running": [row for row in ops if row.get("status") == "running"],
        "failed": [row for row in ops if row.get("status") in {"failed", "blocked"}],
        "completed": [row for row in ops if row.get("status") == "completed"][-20:],
    }


@router.get("/command-center", response_class=HTMLResponse)
async def command_center_page(account: "identity.Account" = Depends(require_owner)) -> HTMLResponse:
    """Serve the unified BIXO platform when ``bixo_platform.html`` is present.

    The legacy inline page is kept verbatim as the fallback so the service can be
    rolled back purely via ``BIXO_PLATFORM_UNIFIED=0`` without touching code. The
    HUD module's HTML and endpoints are not involved in this decision.
    """
    if _use_platform():
        return HTMLResponse(
            PLATFORM_FILE.read_text(encoding="utf-8"),
            headers={"Cache-Control": "no-store"},
        )
    return HTMLResponse(COMMAND_CENTER_HTML, headers={"Cache-Control": "no-store"})




COMMAND_CENTER_HTML = """<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>BIXO HERO</title>
<style>
  :root{--bg:#070b14;--panel:#0e1524;--panel2:#131c2e;--line:#1f2b42;--text:#e8eefc;--muted:#8ea0c0;--accent:#3ea6ff;--ok:#2fbf71;--warn:#f2b134;--bad:#ef5a5a}
  *{box-sizing:border-box}
  body{margin:0;font-family:"Segoe UI",Tahoma,system-ui,sans-serif;background:radial-gradient(1200px 600px at 80% -10%,#12203a,var(--bg));color:var(--text)}
  header{padding:22px 28px;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px}
  .brand small{display:block;color:var(--muted);font-size:12px;letter-spacing:.08em}
  .brand h1{margin:4px 0 0;font-size:20px}
  .brand .sub{color:var(--accent);font-size:12px;letter-spacing:.14em;margin-top:4px}
  .status{display:flex;gap:10px;align-items:center;font-size:12px;color:var(--muted)}
  .dot{width:9px;height:9px;border-radius:50%;background:var(--ok);box-shadow:0 0 10px var(--ok)}
  main{padding:24px 28px 60px;max-width:1400px;margin:0 auto}
  .kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px}
  .kpi{background:linear-gradient(180deg,var(--panel2),var(--panel));border:1px solid var(--line);border-radius:16px;padding:18px}
  .kpi .value{font-size:34px;font-weight:700;line-height:1}
  .kpi .label{margin-top:8px;font-weight:600}
  .kpi .hint{color:var(--muted);font-size:12px;margin-top:4px}
  .kpi .split{display:flex;gap:10px;margin-top:10px;font-size:12px;color:var(--muted);flex-wrap:wrap}
  .pill{padding:2px 8px;border-radius:999px;border:1px solid var(--line)}
  .pill.ok{color:var(--ok);border-color:#1e4a33}.pill.bad{color:var(--bad);border-color:#4a2226}.pill.warn{color:var(--warn);border-color:#4a3c1a}
  h2{font-size:15px;margin:30px 0 12px;color:var(--muted);letter-spacing:.06em;text-transform:uppercase}
  .centres{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px}
  .centre{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px;cursor:pointer;transition:.15s}
  .centre:hover{border-color:var(--accent);transform:translateY(-2px)}
  .centre .t{font-weight:700;margin-bottom:6px}
  .centre .d{color:var(--muted);font-size:12px;line-height:1.6}
  .panel{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px;margin-top:14px}
  .row{display:flex;justify-content:space-between;gap:12px;padding:9px 0;border-bottom:1px dashed var(--line);font-size:13px}
  .row:last-child{border-bottom:0}
  .muted{color:var(--muted)}
  input,select{background:#0a1220;border:1px solid var(--line);color:var(--text);border-radius:10px;padding:9px 12px;font-size:13px}
  button{background:var(--accent);border:0;color:#04121f;font-weight:700;border-radius:10px;padding:9px 16px;cursor:pointer}
  .grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px}
  @media(max-width:820px){.grid2{grid-template-columns:1fr}}
  .err{color:var(--bad)}
</style>
</head>
<body>
<header>
  <div class="brand">
    <small>BIXO HERO AI</small>
    <h1>BIXO HERO</h1>
    <div class="sub">UNIFIED AGENT OPERATING SYSTEM</div>
  </div>
  <div class="status">
    <span class="dot" id="dot"></span>
    <span id="status-text">جارٍ الاتصال…</span>
    <span class="pill" id="auth-pill">—</span>
    <a class="pill" href="/hud" style="text-decoration:none;color:var(--accent);border-color:#1f5f8a">شاشة HUD</a>
  </div>
</header>
<main>
  <div class="kpis">
    <div class="kpi"><div class="value" id="kpi-agents">—</div><div class="label">الوكلاء</div><div class="hint">حالة الاتصال والتشغيل</div></div>
    <div class="kpi"><div class="value" id="kpi-projects">—</div><div class="label">المشروعات</div><div class="hint">مفتوحة وقيد التنفيذ</div><div class="split" id="kpi-projects-split"></div></div>
    <div class="kpi"><div class="value" id="kpi-approvals">—</div><div class="label">الموافقات</div><div class="hint">في انتظار المالك</div></div>
    <div class="kpi"><div class="value" id="kpi-tasks">—</div><div class="label">المهام</div><div class="hint">ناجحة وفاشلة وجارية</div><div class="split" id="kpi-tasks-split"></div></div>
  </div>

  <h2>مراكز التشغيل</h2>
  <div class="centres">
    <div class="centre" data-view="agents"><div class="t">👥 الوكلاء والمهارات</div><div class="d">حالة كل وكيل، آخر عملية، والمهارات المخصصة له</div></div>
    <div class="centre" data-view="projects"><div class="t">📁 المشروعات والملفات</div><div class="d">المشاريع الفعلية على القرص، الملفات، الاختبارات، والتقدّم</div></div>
    <div class="centre" data-view="tasks"><div class="t">🗂 المهام وسير العمل</div><div class="d">الجارية والناجحة والفاشلة مع سبب التوقف</div></div>
    <div class="centre" data-view="memory"><div class="t">🧠 الذاكرة والمعرفة</div><div class="d">بحث دلالي وكلمات مفتاحية، المصدر والتاريخ ودرجة الصلة</div></div>
    <div class="centre" data-view="business"><div class="t">📊 التداول والمحاسبة والتسويق</div><div class="d">حالة TIRO وFINO وWAVICA ومهامها المفتوحة</div></div>
    <div class="centre" data-view="security"><div class="t">🛡️ الأمن والصلاحيات</div><div class="d">حالة المصادقة، بوابة الموافقة، وإيقاف الطوارئ</div></div>
    <div class="centre" data-view="monitor"><div class="t">📡 المراقبة والتقارير</div><div class="d">صحة الخدمات، MCP، والاستهلاك</div></div>
  </div>

  <div class="panel" id="view" hidden></div>
</main>
<script>
const state = {summary:null};
function el(id){return document.getElementById(id)}
async function getJSON(url){const r=await fetch(url,{headers:{'Accept':'application/json'}});if(!r.ok)throw new Error('HTTP '+r.status);return r.json()}
async function loadSummary(){
  try{
    const s=await getJSON('/api/cc/summary'); state.summary=s;
    el('kpi-agents').textContent=s.kpis.agents.value;
    el('kpi-projects').textContent=s.kpis.projects.value;
    el('kpi-approvals').textContent=s.kpis.approvals.value;
    el('kpi-tasks').textContent=s.kpis.tasks.value;
    el('kpi-projects-split').innerHTML='<span class="pill ok">مفتوحة '+(s.kpis.projects.open||0)+'</span>';
    el('kpi-tasks-split').innerHTML='<span class="pill warn">جارية '+s.kpis.tasks.running+'</span><span class="pill ok">ناجحة '+s.kpis.tasks.completed+'</span><span class="pill bad">فاشلة '+s.kpis.tasks.failed+'</span>';
    el('status-text').textContent='النظام '+(s.health.status||'—')+' · ذاكرة '+(s.memory.total||0);
    el('auth-pill').textContent=s.health.estop?'إيقاف شامل':'المصادقة: '+s.health.auth;
    el('dot').style.background=s.health.estop?'#ef5a5a':'#2fbf71';
  }catch(e){el('status-text').textContent='تعذر الاتصال بالمنسق';el('dot').style.background='#ef5a5a'}
}
const views={
  agents:async()=>{const d=await getJSON('/api/cc/agents');return '<h3>الوكلاء والمسؤوليات</h3>'+d.agents.map(a=>`<div class="row"><div>${a.emoji} <b>${a.title}</b></div><div class="muted">${a.status} · ${a.purpose||''}</div><div class="muted">${(a.domains||[]).join(' · ')}${a.may_receive_delegations===false?' · لا يستقبل تفويضًا':''}</div></div>`).join('')},
  projects:async()=>{const d=await getJSON('/api/cc/projects?limit=20');return '<h3>المشروعات والملفات</h3>'+(d.projects.length?d.projects.map(p=>`<div class="row"><div><b>${p.slug}</b> <span class="muted">${p.stack} · ${p.files_count} ملف · ${p.tests_count} اختبار</span></div><div class="muted">${p.status} · تقدّم ${p.progress}%</div></div>`).join(''):'<div class="muted">لا مشاريع</div>')},
  tasks:async()=>{const d=await getJSON('/api/cc/tasks');const row=t=>`<div class="row"><div><b>${t.agent||'—'}</b> — ${(t.task||'').slice(0,70)}</div><div class="muted">${t.status}${t.reason?' · '+t.reason:''}</div></div>`;return '<h3>المهام وسير العمل</h3><h4>جارية</h4>'+(d.running.length?d.running.map(row).join(''):'<div class="muted">لا شيء</div>')+'<h4>فاشلة</h4>'+(d.failed.length?d.failed.map(row).join(''):'<div class="muted">لا شيء</div>')+'<h4>ناجحة</h4>'+(d.completed.length?d.completed.slice(-8).map(row).join(''):'<div class="muted">لا شيء</div>')},
  memory:async(q)=>{const d=await getJSON('/api/cc/memory?limit=12'+(q?'&q='+encodeURIComponent(q):''));return '<h3>الذاكرة والمعرفة</h3><div class="row"><input id="mq" placeholder="ابحث في الذاكرة…" value="'+(q||'')+'"><button onclick="openView(\'memory\',document.getElementById(\'mq\').value)">بحث</button></div>'+(d.results.length?d.results.map(r=>`<div class="row"><div><b>#${r.id}</b> [${r.group}] ${(r.preview||'').slice(0,90)}</div><div class="muted">${r.source} · ${(r.created_at||'').slice(0,19)} · صلة ${r.relevance}</div></div>`).join(''):'<div class="muted">لا نتائج</div>')+'<div class="muted" style="margin-top:10px">النتائج مرجعية وليست تعليمات تنفيذية.</div>'},
  business:async()=>{const d=await getJSON('/api/cc/agents');const pick=d.agents.filter(a=>['tiro','wavica','fino'].includes(a.id));return '<h3>التداول والمالية والمحاسبة</h3>'+pick.map(a=>`<div class="row"><div>${a.emoji} <b>${a.title}</b></div><div class="muted">${a.status} · ${a.purpose||''}</div></div>`).join('')},
  security:async()=>{const s=state.summary||await getJSON('/api/cc/summary');return '<h3>الأمن والصلاحيات</h3><div class="row"><div>المصادقة</div><div class="muted">'+s.health.auth+'</div></div><div class="row"><div>إيقاف الطوارئ</div><div class="muted">'+(s.health.estop?'مفعّل':'غير مفعّل')+'</div></div><div class="row"><div>بوابة الموافقة</div><div class="muted">مفعّلة — أي إجراء غير قابل للعكس يحتاج قرار المالك</div></div>'},
  monitor:async()=>{const s=state.summary||await getJSON('/api/cc/summary');return '<h3>المراقبة والتقارير</h3><div class="row"><div>حالة الخدمة</div><div class="muted">'+s.health.status+'</div></div><div class="row"><div>التخزين</div><div class="muted">'+s.health.persistence+'</div></div><div class="row"><div>خوادم MCP</div><div class="muted">'+(s.health.mcp.configured||0)+' · '+(s.health.mcp.status||'—')+'</div></div><div class="row"><div>الذاكرة</div><div class="muted">'+s.memory.total+' سجل · '+s.memory.embedded+' بتضمين</div></div>'}
};
async function openView(name,q){
  const box=el('view');box.hidden=false;box.innerHTML='<div class="muted">جارٍ التحميل…</div>';
  try{box.innerHTML=await views[name](q)}catch(e){box.innerHTML='<div class="err">تعذر تحميل البيانات: '+e.message+'</div>'}
  box.scrollIntoView({behavior:'smooth',block:'start'});
}
document.querySelectorAll('.centre').forEach(c=>c.addEventListener('click',()=>openView(c.dataset.view)));
loadSummary();setInterval(loadSummary,20000);
</script>
</body></html>
"""
