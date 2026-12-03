"""Shared contracts for the DIVA media provider layer.

Every capability runs an ordered chain of providers. The default order starts
with free / open-source backends (Hugging Face Spaces, Pollinations, Edge TTS,
faster-whisper, Ollama) and keeps quota-limited cloud models as an explicit
last resort. Provider selection, daily limits and timeouts are configuration,
never model-controlled.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.config import get_settings

WORKSPACE = Path("/home/basil/BIXOHEROAI")
MEDIA_BASE = WORKSPACE / "library" / "media"
USAGE_FILE = MEDIA_BASE / ".provider-usage.json"

USER_AGENT = "BIXO-DIVA-Media/1.0 (+local)"

CAPABILITY_TIMEOUTS: dict[str, float] = {
    "image": 300.0,
    "video": 900.0,
    "tts": 180.0,
    "stt": 600.0,
    "vision": 120.0,
}

DEFAULT_CHAINS: dict[str, str] = {
    "image": "flux2_klein,pollinations,chitra_local",
    "video": "ltx_space",
    "tts": "edge_tts,piper",
    "stt": "local_whisper",
    "vision": "ollama_vision",
}

DEFAULT_LIMITS: dict[str, int] = {
    "pollinations": 200,
    "flux2_klein": 40,
    "flux_space": 0,
    "chitra_local": 200,
    "ltx_space": 40,
    "ltx2_image_to_video": 40,
    "gemini_image": 0,
    "gemini_video": 0,
    "gemini_tts": 0,
    "gemini_transcribe": 0,
    "gemini_vision": 0,
    "edge_tts": 500,
    "piper": 500,
    "local_whisper": 500,
    "groq_whisper": 0,
    "ollama_vision": 500,
}


class MediaProviderError(RuntimeError):
    """A single provider failed; the chain may continue with the next one."""

    def __init__(
        self,
        provider: str,
        message: str,
        *,
        quota_exhausted: bool = False,
        retryable: bool = False,
    ) -> None:
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.detail = message
        self.quota_exhausted = quota_exhausted
        self.retryable = retryable


class MediaCapabilityError(RuntimeError):
    """No provider in the chain could satisfy the request."""

    def __init__(self, capability: str, failures: list[str]) -> None:
        joined = " | ".join(failures) if failures else "لا يوجد مزود مهيأ"
        super().__init__(f"تعذر تنفيذ الطلب ({capability}): {joined}")
        self.capability = capability
        self.failures = failures


@dataclass(frozen=True)
class MediaAsset:
    """Binary output produced by a media provider."""

    data: bytes
    mime_type: str
    suffix: str
    provider: str
    model: str
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def label(self) -> str:
        return f"{self.provider} · {self.model}" if self.model else self.provider


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str
    provider: str
    model: str
    duration: float | None = None
    segments: tuple[dict[str, Any], ...] = ()


# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------

def settings():
    return get_settings()


def provider_chain(capability: str) -> list[str]:
    attribute = f"media_{capability}_providers"
    raw = getattr(settings(), attribute, "") or DEFAULT_CHAINS.get(capability, "")
    return [name.strip() for name in raw.split(",") if name.strip()]


def _limits() -> dict[str, int]:
    limits = dict(DEFAULT_LIMITS)
    raw = getattr(settings(), "media_daily_limits", "") or ""
    for item in raw.split(","):
        if "=" not in item:
            continue
        name, value = item.split("=", 1)
        try:
            limits[name.strip()] = int(value.strip())
        except ValueError:
            continue
    return limits


def timeout_for(capability: str) -> float:
    override = getattr(settings(), "media_request_timeout_seconds", 0.0)
    base = CAPABILITY_TIMEOUTS.get(capability, 180.0)
    if not override or override <= 0:
        return base
    if capability == "video":
        return max(override, 300.0)
    return min(base, max(override, 30.0)) if override < base else base


# ---------------------------------------------------------------------------
# Daily usage guard (per provider)
# ---------------------------------------------------------------------------

_usage_lock = asyncio.Lock()


def _today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def _read_usage() -> dict[str, Any]:
    try:
        raw = json.loads(USAGE_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return raw
    except (OSError, ValueError):
        pass
    return {}


def _write_usage(state: dict[str, Any]) -> None:
    MEDIA_BASE.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = USAGE_FILE.with_suffix(".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(state, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(USAGE_FILE)


async def _quota_available(provider: str) -> bool:
    limits = _limits()
    limit = limits.get(provider)
    if limit is None:
        return True
    if limit <= 0:
        return False
    async with _usage_lock:
        state = _read_usage()
        if state.get("date") != _today():
            return True
        if provider in (state.get("exhausted") or {}):
            return False
        return int((state.get("counts") or {}).get(provider, 0)) < limit


async def record_usage(provider: str, *, ok: bool, quota_exhausted: bool = False) -> None:
    async with _usage_lock:
        state = _read_usage()
        if state.get("date") != _today():
            state = {"date": _today(), "counts": {}, "exhausted": {}}
        counts = state.setdefault("counts", {})
        counts[provider] = int(counts.get(provider, 0)) + 1
        if quota_exhausted:
            state.setdefault("exhausted", {})[provider] = _today()
        _write_usage(state)


async def usage_snapshot() -> dict[str, Any]:
    state = _read_usage()
    if state.get("date") != _today():
        state = {"date": _today(), "counts": {}, "exhausted": {}}
    limits = _limits()
    counts = state.get("counts") or {}
    exhausted = state.get("exhausted") or {}
    return {
        "date": state.get("date"),
        "providers": {
            name: {
                "used": int(counts.get(name, 0)),
                "limit": limits.get(name),
                "exhausted": name in exhausted,
            }
            for name in sorted(set(limits) | set(counts))
        },
    }


# ---------------------------------------------------------------------------
# Chain runner
# ---------------------------------------------------------------------------

ProviderFn = Callable[[str], Awaitable[Any]]


async def run_chain(capability: str, call: ProviderFn, *, chain: list[str] | None = None) -> Any:
    """Run providers in configured order until one returns an asset."""
    chain = chain if chain is not None else provider_chain(capability)
    if not chain:
        raise MediaCapabilityError(capability, ["لم يتم ضبط أي مزود"])
    failures: list[str] = []
    for provider in chain:
        if not await _quota_available(provider):
            failures.append(f"{provider}: الحد اليومي مستنفد أو غير متاح")
            continue
        try:
            result = await call(provider)
        except MediaProviderError as exc:
            await record_usage(provider, ok=False, quota_exhausted=exc.quota_exhausted)
            failures.append(str(exc))
            continue
        except (TimeoutError, httpx.HTTPError, OSError, ValueError, KeyError) as exc:
            await record_usage(provider, ok=False)
            failures.append(f"{provider}: {type(exc).__name__} — {exc}"[:300])
            continue
        await record_usage(provider, ok=True)
        return result
    raise MediaCapabilityError(capability, failures)


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def http_client(capability: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout_for(capability), connect=20.0),
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    )


def ensure_public_https(url: str) -> str:
    """Only plain HTTPS to a public host; prevents SSRF through provider data."""
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise MediaProviderError("chain", "عنوان مزود غير صالح", retryable=False)
    host = parts.hostname
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and (ip.is_private or ip.is_loopback or ip.is_reserved):
        raise MediaProviderError("chain", "عنوان مزود غير عام", retryable=False)
    return url


def detect_image(data: bytes) -> tuple[str, str]:
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg", "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png", "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp", "image/webp"
    raise MediaProviderError("chain", "بيانات الصورة غير معروفة", retryable=True)


def detect_video(data: bytes) -> tuple[str, str]:
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return ".mp4", "video/mp4"
    raise MediaProviderError("chain", "بيانات الفيديو غير معروفة", retryable=True)


def detect_audio(data: bytes) -> tuple[str, str]:
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return ".wav", "audio/wav"
    if data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return ".mp3", "audio/mpeg"
    if data[:4] == b"OggS":
        return ".ogg", "audio/ogg"
    raise MediaProviderError("chain", "بيانات الصوت غير معروفة", retryable=True)
