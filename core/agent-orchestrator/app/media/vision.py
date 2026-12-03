"""Image understanding for DIVA: Gemini flash (free tier) + local Qwen2.5-VL."""
from __future__ import annotations

import base64
from dataclasses import dataclass

import httpx

from app.media.base import (
    MediaProviderError,
    http_client,
    run_chain,
    settings,
)

DEFAULT_PROMPT = "اوصف هذه الصورة بالعربية في سطرين: العناصر الأساسية، النص الظاهر إن وجد، والجو العام."
DEFAULT_VIDEO_PROMPT = "اوصف هذا الفيديو بالعربية في ثلاثة أسطر: الأحداث المتتابعة، الأشخاص أو العناصر المهمة، النص الظاهر إن وجد، والجو العام."


@dataclass(frozen=True)
class VisionRequest:
    image: bytes
    mime_type: str
    prompt: str


async def _gemini(provider: str, request: VisionRequest) -> str:
    key = (settings().cloud_api_key or "").strip()
    if not key:
        raise MediaProviderError(provider, "مفتاح Gemini غير مضبوط")
    model = getattr(settings(), "media_gemini_vision_model", "gemini-3.1-flash-lite")
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "inline_data": {
                            "mime_type": request.mime_type,
                            "data": base64.b64encode(request.image).decode("ascii"),
                        }
                    },
                    {"text": request.prompt},
                ]
            }
        ]
    }
    async with http_client("vision") as client:
        response = await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json=payload,
            timeout=httpx.Timeout(120.0, connect=20.0),
        )
    if response.status_code == 429:
        raise MediaProviderError(provider, "الحصة غير متاحة", quota_exhausted=True)
    if response.is_error:
        raise MediaProviderError(provider, f"HTTP {response.status_code}: {response.text[:200]}")
    data = response.json()
    text = ""
    for candidate in data.get("candidates") or []:
        for part in candidate.get("content", {}).get("parts", []):
            text += part.get("text", "")
    text = text.strip()
    if not text:
        raise MediaProviderError(provider, "لم يرجع المزود وصفًا", retryable=True)
    return text


async def _ollama(provider: str, request: VisionRequest) -> str:
    base = (getattr(settings(), "ollama_base_url", "") or "").rstrip("/")
    base = base.removesuffix("/v1")
    if not base:
        raise MediaProviderError(provider, "عنوان Ollama غير مضبوط")
    model = getattr(settings(), "media_ollama_vision_model", "qwen2.5vl:3b")
    payload = {
        "model": model,
        "stream": False,
        "messages": [
            {
                "role": "user",
                "content": request.prompt,
                "images": [base64.b64encode(request.image).decode("ascii")],
            }
        ],
        "options": {"temperature": 0.2, "num_predict": 400},
    }
    async with http_client("vision") as client:
        response = await client.post(f"{base}/api/chat", json=payload, timeout=httpx.Timeout(180.0, connect=10.0))
    if response.status_code == 404:
        raise MediaProviderError(provider, f"النموذج {model} غير محمّل في Ollama")
    if response.is_error:
        raise MediaProviderError(provider, f"HTTP {response.status_code}: {response.text[:200]}")
    text = ((response.json().get("message") or {}).get("content") or "").strip()
    if not text:
        raise MediaProviderError(provider, "لم يرجع النموذج المحلي وصفًا", retryable=True)
    return text


VISION_PROVIDERS = {
    "gemini_vision": _gemini,
    "ollama_vision": _ollama,
}


async def describe_image(image: bytes, mime_type: str = "image/jpeg", prompt: str = "") -> str:
    request = VisionRequest(image, mime_type, (prompt or DEFAULT_PROMPT).strip()[:2000])

    async def call(provider: str) -> str:
        handler = VISION_PROVIDERS.get(provider)
        if handler is None:
            raise MediaProviderError(provider, "مزود رؤية غير معروف")
        return await handler(provider, request)

    return await run_chain("vision", call)


async def describe_video(video: bytes, mime_type: str = "video/mp4", prompt: str = "") -> str:
    """Describe a short video through Gemini multimodal understanding."""
    request = VisionRequest(video, mime_type, (prompt or DEFAULT_VIDEO_PROMPT).strip()[:2000])
    return await _gemini("gemini_video", request)
