"""Free-first image generation/editing for DIVA.

FLUX.2 Klein 4B runs in a hosted Hugging Face Space (text-to-image and image edit).
Pollinations is a public fallback. Chitra Tiny is the offline CPU draft model.
"""
from __future__ import annotations

import asyncio
import base64
import os
import random
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import httpx

from app.media import spaces
from app.media.base import (
    MediaAsset,
    MediaProviderError,
    detect_image,
    http_client,
    run_chain,
    settings,
)

RATIOS: dict[str, tuple[int, int]] = {
    "1:1": (1, 1),
    "16:9": (16, 9),
    "9:16": (9, 16),
    "4:5": (4, 5),
    "5:4": (5, 4),
    "3:2": (3, 2),
    "2:3": (2, 3),
    "4:3": (4, 3),
    "3:4": (3, 4),
    "21:9": (21, 9),
}

LONG_SIDE = {"1K": 1024, "2K": 1536, "4K": 2048}
FLUX2_SPACE = "black-forest-labs-flux-2-klein-4b"
FLUX1_SPACE = "black-forest-labs-flux-1-schnell"
POLLINATIONS_URL = "https://image.pollinations.ai/prompt/"


@dataclass(frozen=True)
class ImageRequest:
    prompt: str
    aspect_ratio: str = "1:1"
    image_size: str = "1K"
    source_image: tuple[bytes, str] | None = None


def dimensions(aspect_ratio: str, image_size: str, *, max_side: int = 1024) -> tuple[int, int]:
    ratio_w, ratio_h = RATIOS[aspect_ratio]
    target = min(LONG_SIDE.get(image_size, 1024), max_side)
    if ratio_w >= ratio_h:
        width = target
        height = round(target * ratio_h / ratio_w)
    else:
        height = target
        width = round(target * ratio_w / ratio_h)
    width = max(256, (width // 16) * 16)
    height = max(256, (height // 16) * 16)
    return width, height


async def _pollinations(provider: str, request: ImageRequest) -> MediaAsset:
    if request.source_image:
        raise MediaProviderError(provider, "Pollinations لا يدعم تعديل صورة مرجعية في المسار المجاني")
    width, height = dimensions(request.aspect_ratio, request.image_size)
    model = getattr(settings(), "media_pollinations_model", "sana") or "sana"
    seed = random.randint(1, 2_147_483_646)
    url = (
        f"{POLLINATIONS_URL}{quote(request.prompt)}"
        f"?width={width}&height={height}&model={quote(model)}&nologo=true&seed={seed}"
    )
    async with http_client("image") as client:
        try:
            response = await client.get(url)
        except httpx.HTTPError as exc:
            raise MediaProviderError(provider, f"تعذر الاتصال ({type(exc).__name__})", retryable=True) from exc
    if response.status_code == 429:
        raise MediaProviderError(provider, "تجاوز حد الطلبات", quota_exhausted=True)
    if response.is_error:
        raise MediaProviderError(provider, f"HTTP {response.status_code}", retryable=response.status_code >= 500)
    body = response.content
    if len(body) < 4096:
        raise MediaProviderError(provider, "ناتج صورة غير صالح", retryable=True)
    suffix, mime = detect_image(body)
    return MediaAsset(body, mime, suffix, provider, model, {"width": width, "height": height, "seed": seed})


async def _flux2_klein(provider: str, request: ImageRequest) -> MediaAsset:
    """FLUX.2 Klein 4B hosted Space; supports both text-to-image and image editing."""
    width, height = dimensions(request.aspect_ratio, request.image_size, max_side=1024)
    seed = random.randint(1, 2_147_483_646)
    input_images: list[dict] = []
    if request.source_image:
        raw, mime = request.source_image
        extension = ".png" if "png" in mime else ".webp" if "webp" in mime else ".jpg"
        remote = await spaces.upload_file(FLUX2_SPACE, "reference" + extension, raw, mime)
        input_images = [
            {
                "path": remote,
                "orig_name": "reference" + extension,
                "mime_type": mime,
                "meta": {"_type": "gradio.FileData"},
            }
        ]
    payload = await spaces.call_space(
        FLUX2_SPACE,
        "infer",
        [
            request.prompt,
            input_images,
            "Distilled (4 steps)",
            seed,
            False,
            width,
            height,
            4,
            1.0,
            False,
        ],
        capability="image",
        timeout=240.0,
    )
    url = spaces.extract_file_url(payload)
    if not url:
        raise MediaProviderError(provider, "لم ترجع مساحة FLUX.2 رابط صورة", retryable=True)
    body = await spaces.download(url, capability="image", max_bytes=24 * 1024 * 1024)
    suffix, mime = detect_image(body)
    return MediaAsset(
        body,
        mime,
        suffix,
        provider,
        "FLUX.2 Klein 4B",
        {
            "width": width,
            "height": height,
            "seed": seed,
            "mode": "image-edit" if request.source_image else "text-to-image",
        },
    )


async def _flux1_space(provider: str, request: ImageRequest) -> MediaAsset:
    if request.source_image:
        raise MediaProviderError(provider, "FLUX.1-schnell لا يدعم تعديل صورة مرجعية")
    width, height = dimensions(request.aspect_ratio, request.image_size, max_side=1024)
    seed = random.randint(1, 2_147_483_646)
    steps = int(getattr(settings(), "media_flux_steps", 4) or 4)
    payload = await spaces.call_space(
        FLUX1_SPACE,
        "infer",
        [request.prompt, seed, True, width, height, max(1, min(steps, 8))],
        capability="image",
        timeout=180.0,
    )
    url = spaces.extract_file_url(payload)
    if not url:
        raise MediaProviderError(provider, "لم ترجع مساحة FLUX.1 رابط صورة", retryable=True)
    body = await spaces.download(url, capability="image", max_bytes=24 * 1024 * 1024)
    suffix, mime = detect_image(body)
    return MediaAsset(body, mime, suffix, provider, "FLUX.1-schnell", {"width": width, "height": height, "seed": seed})


async def _chitra_local(provider: str, request: ImageRequest) -> MediaAsset:
    """Run Chitra Tiny locally on CPU for private/offline 256px draft images."""
    if request.source_image:
        raise MediaProviderError(provider, "Chitra Tiny لا يدعم تعديل صورة مرجعية")
    python = getattr(settings(), "media_chitra_python", "") or ""
    script = Path(getattr(settings(), "media_chitra_script", "") or "")
    model = getattr(settings(), "media_chitra_model", "udgamlabs/Chitra-Tiny")
    if not python or not Path(python).is_file() or not script.is_file():
        raise MediaProviderError(provider, "بيئة Chitra Tiny المحلية غير مكتملة")
    steps = int(getattr(settings(), "media_chitra_steps", 50) or 50)
    guidance = float(getattr(settings(), "media_chitra_guidance", 7.0) or 7.0)
    seed = random.randint(1, 2_147_483_646)
    cache_dir = "/home/basil/BIXOHEROAI/models/hf-cache"

    with tempfile.TemporaryDirectory(prefix="bixo-chitra-") as temp_dir:
        output = Path(temp_dir) / "chitra-output.png"
        env = os.environ.copy()
        env.update(
            {
                "HF_HOME": cache_dir,
                "OMP_NUM_THREADS": "4",
                "MKL_NUM_THREADS": "4",
                "OPENBLAS_NUM_THREADS": "1",
                "TOKENIZERS_PARALLELISM": "false",
            }
        )

        def _run() -> tuple[bytes, str]:
            try:
                completed = subprocess.run(
                    [
                        python,
                        str(script),
                        "--prompt",
                        request.prompt,
                        "--output",
                        str(output),
                        "--model",
                        model,
                        "--steps",
                        str(max(1, min(steps, 50))),
                        "--guidance",
                        str(guidance),
                        "--seed",
                        str(seed),
                        "--cache-dir",
                        cache_dir,
                    ],
                    cwd=str(script.parent),
                    env=env,
                    capture_output=True,
                    timeout=300,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise MediaProviderError(provider, "توليد الصورة محليًا تجاوز 5 دقائق", retryable=True) from exc
            if completed.returncode != 0 or not output.is_file():
                detail = (completed.stderr or completed.stdout).decode("utf-8", errors="replace")[-400:]
                raise MediaProviderError(provider, f"فشل Chitra Tiny: {detail}")
            return output.read_bytes(), completed.stdout.decode("utf-8", errors="replace")[-500:]

        body, details = await asyncio.to_thread(_run)
    suffix, mime = detect_image(body)
    return MediaAsset(
        body,
        mime,
        suffix,
        provider,
        "Chitra Tiny 212M · CPU · 256×256",
        {"width": 256, "height": 256, "seed": seed, "steps": steps, "details": details},
    )


async def _gemini(provider: str, request: ImageRequest) -> MediaAsset:
    key = (settings().cloud_api_key or "").strip()
    if not key:
        raise MediaProviderError(provider, "مفتاح Gemini غير مضبوط")
    model = getattr(settings(), "media_gemini_image_model", "gemini-3.1-flash-image")
    if request.source_image:
        raw, mime = request.source_image
        user_input: object = [
            {"type": "image", "data": base64.b64encode(raw).decode("ascii"), "mime_type": mime},
            {"type": "text", "text": request.prompt},
        ]
    else:
        user_input = request.prompt
    payload = {
        "model": model,
        "input": user_input,
        "response_format": {
            "type": "image",
            "mime_type": "image/jpeg",
            "aspect_ratio": request.aspect_ratio,
            "image_size": request.image_size,
        },
    }
    async with http_client("image") as client:
        response = await client.post(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json=payload,
            timeout=httpx.Timeout(300.0, connect=20.0),
        )
    if response.status_code == 429:
        detail = response.text[:200]
        raise MediaProviderError(provider, f"الحصة غير متاحة: {detail}", quota_exhausted=True)
    if response.is_error:
        raise MediaProviderError(provider, f"HTTP {response.status_code}: {response.text[:200]}")
    data = response.json()
    for step in data.get("steps", []):
        if step.get("type") != "model_output":
            continue
        for block in step.get("content", []):
            if block.get("type") == "image" and block.get("data"):
                body = base64.b64decode(block["data"], validate=True)
                suffix, mime = detect_image(body)
                return MediaAsset(body, mime, suffix, provider, model, {"request_id": data.get("id", "")})
    raise MediaProviderError(provider, "لم يرجع Gemini أي صورة")


PROVIDERS = {
    "flux2_klein": _flux2_klein,
    "pollinations": _pollinations,
    "flux_space": _flux1_space,
    "chitra_local": _chitra_local,
    "gemini_image": _gemini,
}


async def generate_image(
    prompt: str,
    aspect_ratio: str = "1:1",
    image_size: str = "1K",
    source_image: tuple[bytes, str] | None = None,
    *,
    local_only: bool = False,
) -> MediaAsset:
    request = ImageRequest(prompt, aspect_ratio, image_size, source_image)
    if local_only and source_image:
        raise MediaProviderError("chitra_local", "التعديل المحلي على الصور غير متاح؛ اطلب توليد صورة جديدة أو استخدم FLUX.2 مع توكن Hugging Face")

    async def call(provider: str) -> MediaAsset:
        handler = PROVIDERS.get(provider)
        if handler is None:
            raise MediaProviderError(provider, "مزود صور غير معروف")
        if source_image and provider in {"pollinations", "flux_space", "chitra_local"}:
            raise MediaProviderError(provider, "هذا المزود لا يدعم التعديل على صورة مرجعية")
        return await handler(provider, request)

    return await run_chain("image", call, chain=["chitra_local"] if local_only else None)


def available_providers() -> list[str]:
    return [name for name in (getattr(settings(), "media_image_providers", "") or "").split(",") if name] or list(
        PROVIDERS
    )


__all__ = ["available_providers", "dimensions", "generate_image"]
