"""Free-first video generation for DIVA (LTX-Video on HF Spaces, Gemini optional)."""
from __future__ import annotations

import base64
import random
from dataclasses import dataclass

import httpx

from app.media import spaces
from app.media.base import (
    MediaAsset,
    MediaProviderError,
    detect_video,
    http_client,
    run_chain,
    settings,
)
from app.media.image import RATIOS

LTX_SPACE = "lightricks-ltx-video-distilled"
LTX2_SPACE = "lightricks-ltx-2-3"
NEGATIVE = "worst quality, inconsistent motion, blurry, jittery, distorted, watermark"
MAX_VIDEO_BYTES = 48 * 1024 * 1024


@dataclass(frozen=True)
class VideoRequest:
    prompt: str
    aspect_ratio: str = "9:16"
    resolution: str = "720p"
    duration: float = 2.0
    source_image: tuple[bytes, str] | None = None


def dimensions(aspect_ratio: str, resolution: str) -> tuple[int, int]:
    """LTX expects multiples of 32 between 256 and 1280 per side."""
    long_side = 768 if resolution == "720p" else 1024
    ratio_w, ratio_h = RATIOS[aspect_ratio]
    if ratio_w >= ratio_h:
        width = long_side
        height = round(long_side * ratio_h / ratio_w)
    else:
        height = long_side
        width = round(long_side * ratio_w / ratio_h)
    width = max(256, min(1280, (width // 32) * 32))
    height = max(256, min(1280, (height // 32) * 32))
    return width, height


async def _ltx_space(provider: str, request: VideoRequest) -> MediaAsset:
    width, height = dimensions(request.aspect_ratio, request.resolution)
    duration = max(0.5, min(float(request.duration or 2.0), 8.5))
    seed = random.randint(1, 2_147_483_646)
    payload = await spaces.call_space(
        LTX_SPACE,
        "text_to_video",
        [
            request.prompt,
            NEGATIVE,
            None,
            None,
            height,
            width,
            "text-to-video",
            duration,
            9,
            seed,
            True,
            1.0,
            False,
        ],
        capability="video",
        timeout=900.0,
    )
    url = spaces.extract_file_url(payload)
    if not url:
        raise MediaProviderError(provider, "لم ترجع المساحة رابط فيديو", retryable=True)
    body = await spaces.download(url, capability="video", max_bytes=MAX_VIDEO_BYTES)
    suffix, mime = detect_video(body)
    return MediaAsset(
        body,
        mime,
        suffix,
        provider,
        "LTX-Video (distilled)",
        {"width": width, "height": height, "seconds": duration, "seed": seed},
    )


async def _ltx2_image_to_video(provider: str, request: VideoRequest) -> MediaAsset:
    if not request.source_image:
        raise MediaProviderError(provider, "هذا المزود يحتاج صورة مرجعية")
    raw, mime = request.source_image
    extension = ".png" if "png" in mime else ".jpg"
    remote = await spaces.upload_file(LTX2_SPACE, "reference" + extension, raw, mime)
    width, height = dimensions(request.aspect_ratio, request.resolution)
    duration = max(1.0, min(float(request.duration or 3.0), 10.0))
    seed = random.randint(1, 2_147_483_646)
    file_data = {
        "path": remote,
        "orig_name": "reference" + extension,
        "mime_type": mime,
        "meta": {"_type": "gradio.FileData"},
    }
    payload = await spaces.call_space(
        LTX2_SPACE,
        "generate_video",
        [file_data, request.prompt, duration, True, seed, False, height, width],
        capability="video",
        timeout=900.0,
    )
    url = spaces.extract_file_url(payload)
    if not url:
        raise MediaProviderError(provider, "لم ترجع المساحة رابط فيديو", retryable=True)
    body = await spaces.download(url, capability="video", max_bytes=MAX_VIDEO_BYTES)
    suffix, detected = detect_video(body)
    return MediaAsset(
        body,
        detected,
        suffix,
        provider,
        "LTX-2.3 · image-to-video",
        {"width": width, "height": height, "seconds": duration, "seed": seed, "mode": "image-to-video"},
    )


async def _gemini(provider: str, request: VideoRequest) -> MediaAsset:
    key = (settings().cloud_api_key or "").strip()
    if not key:
        raise MediaProviderError(provider, "مفتاح Gemini غير مضبوط")
    model = getattr(settings(), "media_gemini_video_model", "gemini-omni-1.1-flash")
    payload = {
        "model": model,
        "input": request.prompt,
        "response_format": {
            "type": "video",
            "resolution": request.resolution,
            "aspect_ratio": request.aspect_ratio,
        },
    }
    if request.source_image:
        raw, mime = request.source_image
        payload["input"] = [
            {"type": "image", "data": base64.b64encode(raw).decode("ascii"), "mime_type": mime},
            {"type": "text", "text": request.prompt},
        ]
        payload["generation_config"] = {"video_config": {"task": "image_to_video"}}
    async with http_client("video") as client:
        response = await client.post(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json=payload,
            timeout=httpx.Timeout(600.0, connect=20.0),
        )
    if response.status_code == 429:
        raise MediaProviderError(provider, "الحصة غير متاحة", quota_exhausted=True)
    if response.is_error:
        raise MediaProviderError(provider, f"HTTP {response.status_code}: {response.text[:200]}")
    data = response.json()
    for step in data.get("steps", []):
        if step.get("type") != "model_output":
            continue
        for block in step.get("content", []):
            if block.get("type") == "video" and block.get("data"):
                body = base64.b64decode(block["data"], validate=True)
                suffix, mime = detect_video(body)
                return MediaAsset(body, mime, suffix, provider, model, {"request_id": data.get("id", "")})
    raise MediaProviderError(provider, "لم يرجع Gemini أي فيديو")


PROVIDERS = {
    "ltx_space": _ltx_space,
    "ltx2_image_to_video": _ltx2_image_to_video,
    "gemini_video": _gemini,
}


def _chain_for(source_image: tuple[bytes, str] | None) -> list[str] | None:
    if not source_image:
        return None
    raw = getattr(settings(), "media_video_image_providers", "") or "ltx2_image_to_video,gemini_video"
    return [name.strip() for name in raw.split(",") if name.strip()]


async def generate_video(
    prompt: str,
    aspect_ratio: str = "9:16",
    resolution: str = "720p",
    duration: float = 2.0,
    source_image: tuple[bytes, str] | None = None,
) -> MediaAsset:
    request = VideoRequest(prompt, aspect_ratio, resolution, duration, source_image)

    async def call(provider: str) -> MediaAsset:
        handler = PROVIDERS.get(provider)
        if handler is None:
            raise MediaProviderError(provider, "مزود فيديو غير معروف")
        if provider == "ltx_space" and source_image:
            raise MediaProviderError(provider, "هذا المزود يصنع فيديو من نص فقط")
        if provider in {"ltx2_image_to_video"} and not source_image:
            raise MediaProviderError(provider, "هذا المزود يحتاج صورة مرجعية")
        return await handler(provider, request)

    return await run_chain("video", call, chain=_chain_for(source_image))
