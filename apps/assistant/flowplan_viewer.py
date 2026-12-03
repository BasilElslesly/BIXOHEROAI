"""FlowPlan board viewer: read-only web mirror of the FlowPlan plan state.

The FlowPlan desktop app (Tauri/WebKit AppImage) aborts its WebKitWebProcess on
Fedora 44's current graphics stack (upstream EGL incompatibility), so the owner
cannot see the board in the GUI. This viewer renders the same plan data —
served by FlowPlan's own UI API on 127.0.0.1:3100 — as a read-only web page on
127.0.0.1:3101. No writes, no mutation, no new framework.
"""
from __future__ import annotations

import os
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

FLOWPLAN_STATE_URL = os.getenv("BIXOHEROAI_FLOWPLAN_STATE_URL", "http://127.0.0.1:3100/api/state")
HTML_FILE = Path(__file__).with_name("flowplan_viewer.html")

app = FastAPI(title="FlowPlan Board Viewer", version="0.1.0", docs_url=None, redoc_url=None)


@app.get("/api/state")
async def state():
    try:
        async with httpx.AsyncClient(timeout=4) as client:
            response = await client.get(FLOWPLAN_STATE_URL)
            response.raise_for_status()
            return response.json()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="FlowPlan غير متاح الآن (تطبيق اللوحة مطفأ).") from exc


@app.get("/", response_class=HTMLResponse)
async def home():
    return HTML_FILE.read_text(encoding="utf-8")
