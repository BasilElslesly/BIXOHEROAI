"""Minimal async client for public Hugging Face Gradio Spaces.

Used to reach open-source models that run on free community GPU hosts
(LTX-Video, FLUX.1-schnell, Wan2.2 when a token quota is available).
No `gradio_client` dependency and no arbitrary endpoint input: hosts and
endpoints are fixed constants inside the provider modules.
"""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.media.base import (
    MediaProviderError,
    ensure_public_https,
    http_client,
    settings,
)


def _auth_headers() -> dict[str, str]:
    token = getattr(settings(), "hf_token", "") or ""
    return {"Authorization": f"Bearer {token}"} if token else {}


def extract_file_url(value: Any) -> str | None:
    """Walk a Gradio payload and return the first transferable file URL."""
    if isinstance(value, str):
        if value.startswith("https://") and "/gradio_api/file=" in value:
            return value
        return None
    if isinstance(value, dict):
        url = value.get("url")
        if isinstance(url, str) and url.startswith("https://"):
            return url
        for item in value.values():
            found = extract_file_url(item)
            if found:
                return found
        return None
    if isinstance(value, (list, tuple)):
        for item in value:
            found = extract_file_url(item)
            if found:
                return found
    return None


async def call_space(
    host: str,
    endpoint: str,
    data: list[Any],
    *,
    capability: str = "video",
    timeout: float | None = None,
) -> list[Any]:
    """POST to a fixed Gradio API endpoint and stream the result event."""
    base = ensure_public_https(f"https://{host}.hf.space/gradio_api/call/{endpoint}")
    headers = {"Content-Type": "application/json", **_auth_headers()}
    budget = timeout or 900.0
    async with http_client(capability) as client:
        try:
            response = await client.post(
                base, json={"data": data}, headers=headers, timeout=httpx.Timeout(60.0, connect=20.0)
            )
        except httpx.HTTPError as exc:
            raise MediaProviderError(host, f"تعذر بدء المهمة ({type(exc).__name__})", retryable=True) from exc
        if response.status_code == 503:
            raise MediaProviderError(host, "المساحة غير متاحة الآن", retryable=True)
        if response.is_error:
            raise MediaProviderError(host, f"HTTP {response.status_code}", retryable=response.status_code >= 500)
        try:
            event_id = response.json()["event_id"]
        except (ValueError, KeyError) as exc:
            raise MediaProviderError(host, "استجابة غير متوقعة من المساحة") from exc

        event = ""
        payload: Any = None
        async with client.stream(
            "GET",
            f"{base}/{event_id}",
            headers=_auth_headers(),
            timeout=httpx.Timeout(budget, connect=20.0),
        ) as stream:
            if stream.status_code != 200:
                raise MediaProviderError(host, f"HTTP {stream.status_code} عند قراءة النتيجة", retryable=True)
            async for line in stream.aiter_lines():
                line = line.strip()
                if not line:
                    continue
                if line.startswith("event:"):
                    event = line[6:].strip()
                    continue
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                try:
                    decoded = json.loads(raw)
                except ValueError:
                    continue
                if event == "error":
                    detail = ""
                    if isinstance(decoded, dict):
                        detail = str(decoded.get("error") or decoded.get("message") or "")
                    quota = "quota" in detail.lower() or "exceeded" in detail.lower()
                    if not detail:
                        # ZeroGPU spaces answer a bare `null` when the anonymous GPU quota is spent.
                        raise MediaProviderError(
                            host,
                            "الحصة المجانية للمساحة (ZeroGPU) مستنفدة لهذا الجهاز. "
                            "أضف توكن Hugging Face مجاني في ~/.config/bixoheroai/hf.env لتفعيل الفيديو.",
                            quota_exhausted=True,
                        )
                    raise MediaProviderError(
                        host,
                        detail[:300],
                        quota_exhausted=quota,
                        retryable=not quota,
                    )
                if event == "complete":
                    payload = decoded
                    break
    if payload is None:
        raise MediaProviderError(host, "لم ترجع المساحة نتيجة", retryable=True)
    return payload if isinstance(payload, list) else [payload]


async def upload_file(host: str, filename: str, data: bytes, mime_type: str) -> str:
    """Upload a reference asset to a Gradio Space and return its server path."""
    url = ensure_public_https(f"https://{host}.hf.space/gradio_api/upload")
    files = {"files": (filename, data, mime_type)}
    async with http_client("video") as client:
        try:
            response = await client.post(
                url, files=files, headers=_auth_headers(), timeout=httpx.Timeout(180.0, connect=20.0)
            )
        except httpx.HTTPError as exc:
            raise MediaProviderError(host, f"تعذر رفع الصورة المرجعية ({type(exc).__name__})", retryable=True) from exc
    if response.status_code in {401, 403}:
        raise MediaProviderError(host, "رفع الملفات يحتاج توكن Hugging Face مجاني", quota_exhausted=True)
    if response.is_error:
        raise MediaProviderError(host, f"HTTP {response.status_code} عند رفع الصورة", retryable=response.status_code >= 500)
    try:
        payload = response.json()
    except ValueError as exc:
        raise MediaProviderError(host, "استجابة رفع غير متوقعة") from exc
    if isinstance(payload, list) and payload and isinstance(payload[0], str):
        return payload[0]
    raise MediaProviderError(host, "لم يرجع مسار الملف المرفوع")


async def download(url: str, *, capability: str = "video", max_bytes: int = 80 * 1024 * 1024) -> bytes:
    safe = ensure_public_https(url)
    if urlsplit(safe).hostname and not urlsplit(safe).hostname.endswith((".hf.space", "huggingface.co", "pollinations.ai")):
        raise MediaProviderError("chain", "مصدر ملف غير مسموح")
    async with http_client(capability) as client:
        try:
            response = await client.get(safe)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise MediaProviderError("chain", f"تعذر تنزيل الناتج ({type(exc).__name__})", retryable=True) from exc
    body = response.content
    if len(body) > max_bytes:
        raise MediaProviderError("chain", "الناتج أكبر من الحد المسموح")
    return body
