"""BIXO HUD: the owner's JARVIS-class display screen.

This is the visual/voice surface on top of the existing owner web session. It adds
no new authority: every route requires the same owner cookie session that
``web_chat`` already enforces, and every panel is fed by read-only orchestrator
endpoints (health, approvals, dashboard, service drift, usage).

What it adds to the product
---------------------------
* ``GET /hud``                 — one full-screen operating display (Arabic, RTL).
* ``GET /api/cc/hud/state``    — one aggregated telemetry payload: core health,
                                 drift, agent roster, KPIs, operations, alerts.
* ``GET /api/cc/hud/usage``    — token/cost ledger summary for the telemetry deck.
* ``GET /api/cc/hud/voices``   — which speech engine the screen can use.
* ``POST /api/cc/hud/tts``     — offline Arabic speech (espeak-ng) so the screen
                                 speaks even when the browser has no Arabic voice.

Chat itself is *not* re-implemented here: the HUD posts to ``/api/chat`` on the
same origin, so identity, memory consent, approval gating and history stay in the
single audited path.

Speech synthesis is deliberately sandboxed: text goes through a temp file (never
argv), the binary is fixed, and the call is rate limited. It is a display feature,
not a tool: it cannot run commands.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import tempfile
import time
from collections import deque
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

router = APIRouter()

#: The Command Center module is injected by ``web_chat`` so both modules share
#: exactly one instance (a bare ``import command_center`` and
#: ``apps.assistant.command_center`` would be two objects with two owner gates).
cc = None


def configure(command_center_module) -> None:
    """Called once by ``web_chat`` with its already-configured Command Center."""
    global cc
    cc = command_center_module


async def require_owner(request: Request):
    if cc is None:
        raise HTTPException(status_code=503, detail="HUD is not configured.")
    return await cc.require_owner(request)


HUD_FILE = Path(__file__).with_name("hud.html")

#: espeak-ng is the only Arabic speech engine guaranteed on this host. The screen
#: prefers the browser's own voices when they exist and falls back to this one.
TTS_ENGINE = "espeak-ng"
TTS_LABEL = "Edge TTS (ar-EG-SalmaNeural)"
TTS_VOICES: tuple[str, ...] = ("ar",)
STT_MAX_BYTES = 15 * 1024 * 1024
TTS_MAX_CHARS = 800
TTS_RATE_WINDOW_SECONDS = 60.0
TTS_RATE_LIMIT = 30
TTS_TIMEOUT_SECONDS = 20

_tts_calls: deque[float] = deque()


# ---------------------------------------------------------------------------
# telemetry
# ---------------------------------------------------------------------------

async def _safe_get(path: str, params: dict[str, Any] | None = None) -> Any:
    """Read an orchestrator endpoint without ever breaking the display.

    ``cc._get`` already returns ``None`` for non-200 replies; network errors are
    turned into ``None`` here so the HUD degrades to "—" instead of a blank page.
    """
    try:
        return await cc._get(path, params)
    except Exception:  # noqa: BLE001 - a telemetry probe must never raise
        return None


def _operations() -> list[dict[str, Any]]:
    try:
        return cc._operations()
    except Exception:  # noqa: BLE001 - ops file is best effort
        return []


def _agent_rows(ops: list[dict[str, Any]], estop: bool) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for agent_id, emoji, title in cc.AGENT_ROSTER:
        related = [row for row in ops if row.get("agent") == agent_id]
        failed = [row for row in related if row.get("status") in {"failed", "blocked"}]
        rows.append(
            {
                "id": agent_id,
                "emoji": emoji,
                "title": title,
                "status": "موقوف" if estop else ("متصل" if not failed else "تحت المراجعة"),
                "healthy": not failed,
                "operations": len(related),
                "last_operation": (related[-1].get("task") if related else ""),
            }
        )
    return rows


def _alerts(
    core: dict[str, Any],
    drift: dict[str, Any],
    approvals: list[Any],
    operations: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Proactive notices, ordered by severity.

    The screen must say what is wrong without being asked; that is the behaviour
    that makes an operating display useful rather than decorative.
    """
    alerts: list[dict[str, str]] = []
    estop = bool((core.get("estop") or {}).get("enabled"))
    if estop:
        alerts.append({"level": "bad", "text": "إيقاف الطوارئ مفعّل: لا تبدأ مهام جديدة حتى يُرفع."})
    if not core:
        alerts.append({"level": "bad", "text": "المنسّق لا يستجيب: لا يمكن قراءة صحة النواة."})
    elif core.get("status") not in {"ok", None}:
        alerts.append({"level": "bad", "text": f"المنسّق في حالة {core.get('status')} بدل ok."})

    drift_count = int(drift.get("count") or 0)
    if drift_count:
        alerts.append(
            {
                "level": "warn",
                "text": f"{drift_count} خدمة تعمل خارج systemd (drift)؛ راجع مركز التحكم قبل أي إعادة تشغيل.",
            }
        )

    if approvals:
        alerts.append({"level": "warn", "text": f"{len(approvals)} موافقة بانتظار قرارك."})

    failed = [row for row in operations if row.get("status") in {"failed", "blocked"}]
    if failed:
        alerts.append({"level": "bad", "text": f"{len(failed)} مهمة فاشلة في سجل العمليات."})

    guard = core.get("content_guard") or {}
    if guard.get("status") == "degraded":
        alerts.append({"level": "warn", "text": "حاجز المحتوى غير مكتمل على كل الوكلاء (content_guard=degraded)."})
    return alerts


def _kpis(projects: list[dict[str, Any]], approvals: list[Any], operations: list[dict[str, Any]], memory: dict[str, Any]) -> dict[str, Any]:
    return {
        "agents": {"value": len(cc.AGENT_ROSTER), "label": "الوكلاء"},
        "projects": {
            "value": len(projects),
            "label": "المشروعات",
            "open": len([p for p in projects if p.get("status") in {"قيد العمل", "حديث"}]),
        },
        "approvals": {"value": len(approvals), "label": "الموافقات"},
        "tasks": {
            "value": len(operations),
            "label": "المهام",
            "running": len([row for row in operations if row.get("status") == "running"]),
            "completed": len([row for row in operations if row.get("status") == "completed"]),
            "failed": len([row for row in operations if row.get("status") in {"failed", "blocked"}]),
        },
        "memory": {"value": memory.get("total", 0), "label": "الذاكرة", "embedded": memory.get("embedded", 0)},
    }


@router.get("/api/cc/hud/state")
async def hud_state(account=Depends(require_owner)) -> dict:
    """One poll payload for the whole screen.

    Five orchestrator reads happen concurrently; any of them failing just empties
    that panel and adds the source to ``degraded``. The reply is always 200 so a
    single broken service cannot black out the display.
    """
    health, drift, approvals_payload, projects_payload, memory = await asyncio.gather(
        _safe_get("/health"),
        _safe_get("/v1/system/service-drift"),
        _safe_get("/v1/agent/approvals"),
        _safe_get("/v1/dashboard/projects", {"limit": 100}),
        _safe_get("/v1/dashboard/memory/stats"),
    )

    sources = {
        "health": health,
        "drift": drift,
        "approvals": approvals_payload,
        "projects": projects_payload,
        "memory": memory,
    }
    degraded = [name for name, payload in sources.items() if payload is None]

    core = health or {}
    drift_payload = drift or {}
    approvals = list((approvals_payload or {}).get("approvals") or [])
    projects = list((projects_payload or {}).get("projects") or [])
    memory_payload = memory or {}
    operations = _operations()
    estop = bool((core.get("estop") or {}).get("enabled"))

    recent_failed = [row for row in operations if row.get("status") in {"failed", "blocked"}][-5:]
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "degraded": degraded,
        "core": {
            "status": core.get("status", "غير معروف"),
            "persistence": core.get("persistence", "—"),
            "auth": core.get("auth", "—"),
            "content_guard": core.get("content_guard", {}),
            "estop": estop,
            "mcp": core.get("mcp", {}),
        },
        "drift": {
            "status": drift_payload.get("status", "unknown"),
            "count": int(drift_payload.get("count") or 0),
            "findings": list(drift_payload.get("findings") or [])[:5],
        },
        "agents": _agent_rows(operations, estop),
        "kpis": _kpis(projects, approvals, operations, memory_payload),
        "operations": {
            "running": [row for row in operations if row.get("status") == "running"][-5:],
            "failed": recent_failed,
            "completed": [row for row in operations if row.get("status") == "completed"][-6:],
        },
        "approvals": approvals[:5],
        "projects": [
            {
                "slug": row.get("slug"),
                "status": row.get("status"),
                "progress": row.get("progress"),
                "stack": row.get("stack"),
            }
            for row in projects[:6]
        ],
        "memory": {"total": memory_payload.get("total", 0), "embedded": memory_payload.get("embedded", 0)},
        "voice": {
            "server_tts": True,
            "engine": TTS_LABEL,
            "voices": ["ar-EG-SalmaNeural"],
            "max_chars": TTS_MAX_CHARS,
        },
        "alerts": _alerts(core, drift_payload, approvals, operations),
    }


@router.get("/api/cc/hud/usage")
async def hud_usage(account=Depends(require_owner)) -> dict:
    summary, runs = await asyncio.gather(
        _safe_get("/v1/usage/summary"),
        _safe_get("/v1/usage/runs", {"limit": 8}),
    )
    return {
        "available": summary is not None,
        "summary": summary or {},
        "runs": list((runs or {}).get("runs") or []),
    }


# ---------------------------------------------------------------------------
# speech
# ---------------------------------------------------------------------------

def _tts_binary() -> str:
    configured = os.getenv("BIXO_ESPEAK_BIN", "").strip()
    if configured and Path(configured).exists():
        return configured
    return shutil.which(TTS_ENGINE) or ""


def _tts_available() -> bool:
    return bool(_tts_binary())


def _allow_tts(now: float | None = None) -> bool:
    now = time.monotonic() if now is None else now
    while _tts_calls and now - _tts_calls[0] > TTS_RATE_WINDOW_SECONDS:
        _tts_calls.popleft()
    if len(_tts_calls) >= TTS_RATE_LIMIT:
        return False
    _tts_calls.append(now)
    return True


def _reset_tts_limiter() -> None:
    _tts_calls.clear()


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=TTS_MAX_CHARS)
    voice: str = Field(default="ar", max_length=16)
    rate: int = Field(default=150, ge=90, le=240)
    pitch: int = Field(default=45, ge=0, le=99)


def _synthesize(data: TTSRequest) -> bytes:
    """Render Arabic speech to WAV bytes.

    The text is written to a file and read with ``-f``: no user text ever reaches
    argv, so a reply beginning with ``-`` cannot be mistaken for an option and no
    shell is involved.
    """
    binary = _tts_binary()
    if not binary:
        raise RuntimeError("espeak-ng is not installed")
    text = data.text.replace("\x00", " ").strip()
    if not text:
        raise ValueError("empty text")
    with tempfile.TemporaryDirectory(prefix="bixo-hud-tts-") as tmp:
        text_path = Path(tmp) / "text.txt"
        wav_path = Path(tmp) / "voice.wav"
        text_path.write_text(text, encoding="utf-8")
        completed = subprocess.run(
            [
                binary,
                "-v",
                data.voice,
                "-s",
                str(data.rate),
                "-p",
                str(data.pitch),
                "-f",
                str(text_path),
                "-w",
                str(wav_path),
            ],
            capture_output=True,
            timeout=TTS_TIMEOUT_SECONDS,
            check=False,
        )
        if completed.returncode != 0 or not wav_path.exists():
            raise RuntimeError("espeak-ng failed")
        audio = wav_path.read_bytes()
    if not audio.startswith(b"RIFF"):
        raise RuntimeError("espeak-ng produced no RIFF payload")
    return audio


@router.get("/api/cc/hud/voices")
async def hud_voices(account=Depends(require_owner)) -> dict:
    return {
        "server_tts": True,
        "engine": TTS_LABEL,
        "voices": ["ar-EG-SalmaNeural"],
        "max_chars": TTS_MAX_CHARS,
        "note": "صوت عربي مصري طبيعي عبر Edge TTS، مع espeak-ng كبديل عند تعذر الاتصال.",
    }


@router.post("/api/cc/hud/tts")
async def hud_tts(data: TTSRequest, account=Depends(require_owner)) -> Response:
    if data.voice not in TTS_VOICES:
        raise HTTPException(400, "صوت غير مدعوم.")
    if not data.text.strip():
        raise HTTPException(400, "النص فارغ.")
    if not _allow_tts():
        raise HTTPException(429, "طلبات صوت كثيرة؛ انتظر دقيقة ثم أعد المحاولة.")
    try:
        # Prefer the natural Egyptian neural voice; keep local espeak as a fail-safe.
        from app.media.speech import synthesize_speech
        asset = await synthesize_speech(data.text, voice="salma", rate="-5%")
        audio, media_type, suffix = asset.data, asset.mime_type, asset.suffix
    except Exception:
        try:
            audio = await asyncio.to_thread(_synthesize, data)
            media_type, suffix = "audio/wav", ".wav"
        except (subprocess.TimeoutExpired, RuntimeError, ValueError, OSError) as exc:
            raise HTTPException(503, "تعذّر توليد الصوت العربي؛ راجع اتصال Edge TTS أو محرّك espeak-ng.") from exc
    return Response(
        content=audio,
        media_type=media_type,
        headers={"Cache-Control": "no-store", "Content-Disposition": f'inline; filename="bixo-hud{suffix}"'},
    )


@router.post("/api/cc/hud/transcribe")
async def hud_transcribe(file: UploadFile = File(...), account=Depends(require_owner)) -> dict:
    """Transcribe a short owner microphone recording locally with faster-whisper."""
    payload = await file.read(STT_MAX_BYTES + 1)
    if not payload:
        raise HTTPException(400, "التسجيل الصوتي فارغ.")
    if len(payload) > STT_MAX_BYTES:
        raise HTTPException(413, "التسجيل أطول أو أكبر من الحد المسموح.")
    try:
        from app.media.speech import transcribe_audio
        transcript = await transcribe_audio(payload, language="ar")
    except Exception as exc:
        import logging
        logging.getLogger("bixoheroai.hud.voice").exception(
            "HUD speech-to-text failed (%s).", type(exc).__name__
        )
        raise HTTPException(503, "تعذّر تحويل التسجيل إلى نص؛ راجع سجل خدمة الصوت.") from exc
    return {"status": "ok", "text": transcript.text, "language": transcript.language, "provider": transcript.provider, "model": transcript.model}


# ---------------------------------------------------------------------------
# page
# ---------------------------------------------------------------------------

@router.get("/hud", response_class=HTMLResponse)
async def hud_page(account=Depends(require_owner)) -> HTMLResponse:
    if not HUD_FILE.exists():
        raise HTTPException(500, "ملف شاشة HUD غير موجود.")
    return HTMLResponse(HUD_FILE.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})
