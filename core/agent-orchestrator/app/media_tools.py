"""DIVA-only creative media tools with per-user output isolation.

Image generation uses hosted FLUX.2 Klein, Pollinations, and offline Chitra Tiny.
Video uses LTX Spaces; speech uses Edge TTS or local Piper; transcription uses
local faster-whisper; image understanding uses local Qwen2.5-VL. Gemini is
opt-in only and disabled in the default free-first configuration.

The tools themselves own the security boundary: server-derived identity,
per-user directories, no symlinks, no overwrite, size/type validation and an
append-only audit log. No publishing or social-account tools are exposed here.
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic_ai import RunContext

from app import media
from app.media.base import MediaCapabilityError, MediaProviderError

WORKSPACE = Path("/home/basil/BIXOHEROAI")
MEDIA_BASE = WORKSPACE / "library" / "media"
MEDIA_ROOT = MEDIA_BASE / "generated"
AUDIT_FILE = MEDIA_BASE / ".audit.jsonl"
MAX_PROMPT_CHARS = 5000
MAX_INPUT_IMAGE_BYTES = 20 * 1024 * 1024
MAX_INPUT_AUDIO_BYTES = 24 * 1024 * 1024
MAX_OUTPUT_BYTES = 48 * 1024 * 1024
ALLOWED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
ALLOWED_AUDIO_SUFFIXES = {".mp3", ".wav", ".ogg", ".oga", ".opus", ".m4a", ".flac"}
ALLOWED_VIDEO_SUFFIXES = {".mp4", ".mov", ".webm", ".m4v"}
ALLOWED_OUTPUT_SUFFIXES = ALLOWED_IMAGE_SUFFIXES | ALLOWED_AUDIO_SUFFIXES | ALLOWED_VIDEO_SUFFIXES
ALLOWED_RATIOS = {"1:1", "16:9", "9:16", "4:5", "5:4", "3:2", "2:3", "4:3", "3:4", "21:9"}
MAX_TTS_CHARS = 3000


@dataclass(frozen=True)
class MediaToolContext:
    """Server-derived identity; never accept a user scope from model arguments."""

    user_id: str


def _scope_name(user_id: str) -> str:
    if not user_id or len(user_id) > 128:
        raise ValueError("هوية المستخدم غير صالحة لمساحة الوسائط.")
    return hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:20]


def _scope_dir(user_id: str) -> Path:
    scope = _scope_name(user_id)
    MEDIA_BASE.mkdir(parents=True, exist_ok=True, mode=0o700)
    if MEDIA_BASE.is_symlink() or MEDIA_ROOT.is_symlink():
        raise ValueError("مساحة الوسائط الأساسية لا تقبل روابط رمزية.")
    MEDIA_BASE.chmod(0o700)
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    MEDIA_ROOT.chmod(0o700)
    target = MEDIA_ROOT / scope
    if target.is_symlink():
        raise ValueError("مجلد الوسائط الخاص بالمستخدم لا يقبل روابط رمزية.")
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    target.chmod(0o700)
    return target


def _new_output(ctx: RunContext[MediaToolContext], suffix: str) -> Path:
    if suffix.lower() not in ALLOWED_OUTPUT_SUFFIXES:
        raise ValueError("امتداد ملف الإخراج غير مسموح.")
    folder = _scope_dir(ctx.deps.user_id)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return folder / f"diva-{stamp}-{uuid.uuid4().hex[:10]}{suffix.lower()}"


def _safe_input(raw_path: str, allowed: set[str], max_bytes: int) -> Path:
    candidate = Path(raw_path)
    if not candidate.is_absolute() or candidate.is_symlink():
        raise ValueError("المسار لازم يكون ملفًا مطلقًا داخل مساحة DIVA الخاصة بك.")
    if not candidate.is_file() or candidate.suffix.lower() not in allowed:
        raise ValueError("نوع الملف غير مدعوم.")
    if candidate.stat().st_size > max_bytes:
        raise ValueError(f"حجم الملف أكبر من الحد المسموح ({max_bytes // (1024 * 1024)}MB).")
    return candidate


def _scope_input(ctx: RunContext[MediaToolContext], raw_path: str, allowed: set[str], max_bytes: int) -> Path:
    folder = _scope_dir(ctx.deps.user_id).resolve()
    candidate = Path(raw_path)
    if not candidate.is_absolute() or candidate.is_symlink():
        raise ValueError("المسار لازم يكون ملفًا مطلقًا داخل مساحة DIVA الخاصة بك.")
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(folder)
    except (OSError, ValueError) as exc:
        raise ValueError("الملف غير موجود أو خارج مساحة الوسائط الخاصة بحسابك.") from exc
    if not resolved.is_file() or resolved.suffix.lower() not in allowed:
        raise ValueError("نوع الملف غير مدعوم.")
    if resolved.stat().st_size > max_bytes:
        raise ValueError(f"حجم الملف أكبر من الحد المسموح ({max_bytes // (1024 * 1024)}MB).")
    return resolved


# Backwards-compatible name for the scope-enforcing input check.
_safe_input = _scope_input


def _validate_prompt(prompt: str) -> str:
    value = prompt.strip()
    if not value or len(value) > MAX_PROMPT_CHARS:
        raise ValueError(f"الوصف مطلوب وبحد أقصى {MAX_PROMPT_CHARS} حرف.")
    return value


def _validate_ratio(aspect_ratio: str) -> str:
    if aspect_ratio not in ALLOWED_RATIOS:
        raise ValueError("نسبة الأبعاد غير مدعومة.")
    return aspect_ratio


def _audit(ctx: RunContext[MediaToolContext], event: str, asset: media.MediaAsset | None, output: Path, extra: dict | None = None) -> None:
    record = {
        "event": event,
        "user_scope": _scope_name(ctx.deps.user_id),
        "provider": asset.provider if asset else "",
        "model": asset.model if asset else "",
        "output": str(output),
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    if extra:
        record.update(extra)
    AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(AUDIT_FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def _write_new(path: Path, content: bytes) -> None:
    if path.exists() or path.is_symlink():
        raise FileExistsError("ملف الإخراج موجود بالفعل؛ لن يتم استبداله.")
    if len(content) > MAX_OUTPUT_BYTES:
        raise ValueError("الملف الناتج أكبر من الحد المسموح.")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def _failure_message(exc: Exception) -> str:
    if isinstance(exc, MediaCapabilityError):
        return (
            "تعذر تنفيذ طلب الوسائط: كل المزودين المتاحين فشلوا أو استنفدوا حدهم اليومي.\n"
            f"تفاصيل للفحص: {' | '.join(exc.failures)[:600]}"
        )
    if isinstance(exc, MediaProviderError):
        return f"مزود الوسائط رفض الطلب: {exc.detail}"
    return f"تعذر تنفيذ طلب الوسائط ({type(exc).__name__})."


def save_incoming_media(user_id: str, data: bytes, suggested_name: str) -> Path:
    """Persist an inbound attachment inside the caller's private media scope."""
    if not data:
        raise ValueError("الملف المرفوع فارغ.")
    if len(data) > MAX_INPUT_AUDIO_BYTES:
        raise ValueError("حجم المرفق أكبر من الحد المسموح.")
    suffix = Path(suggested_name or "").suffix.lower()
    if suffix not in ALLOWED_OUTPUT_SUFFIXES:
        guessed = mimetypes.guess_extension(mimetypes.guess_type(suggested_name or "")[0] or "")
        suffix = guessed or ".bin"
    if suffix not in ALLOWED_OUTPUT_SUFFIXES:
        raise ValueError("نوع المرفق غير مدعوم.")
    folder = _scope_dir(user_id)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = folder / f"incoming-{stamp}-{uuid.uuid4().hex[:10]}{suffix}"
    _write_new(path, data)
    return path


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

async def _image(ctx: RunContext[MediaToolContext], prompt: str, aspect_ratio: str, image_size: str, source_image_path: str | None, local_only: bool = False) -> str:
    prompt = _validate_prompt(prompt)
    ratio = _validate_ratio(aspect_ratio)
    if image_size not in {"1K", "2K", "4K"}:
        raise ValueError("حجم الصورة لازم يكون 1K أو 2K أو 4K.")
    source: tuple[bytes, str] | None = None
    if source_image_path:
        path = _scope_input(ctx, source_image_path, ALLOWED_IMAGE_SUFFIXES, MAX_INPUT_IMAGE_BYTES)
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        source = (path.read_bytes(), mime)
    try:
        asset = await media.generate_image(prompt, ratio, image_size, source, local_only=local_only)
    except Exception as exc:
        raise RuntimeError(_failure_message(exc)) from exc
    output = _new_output(ctx, asset.suffix)
    _write_new(output, asset.data)
    _audit(ctx, "image_edited" if source else "image_generated", asset, output)
    action = "تعديل" if source else "إنشاء"
    actual_width = asset.meta.get("width")
    actual_height = asset.meta.get("height")
    actual_size = f"{actual_width}×{actual_height}" if actual_width and actual_height else image_size
    return (
        f"تم {action} الصورة بنجاح.\nMEDIA_FILE: {output}\n"
        f"الموديل: {asset.label}\nالمقاس الفعلي: {ratio} / {actual_size}"
    )


async def _video(ctx: RunContext[MediaToolContext], prompt: str, aspect_ratio: str, resolution: str, duration_seconds: float, source_image_path: str | None) -> str:
    prompt = _validate_prompt(prompt)
    ratio = _validate_ratio(aspect_ratio)
    if resolution not in {"720p", "1080p"}:
        raise ValueError("الدقة المسموحة 720p أو 1080p.")
    duration = float(duration_seconds or 2.0)
    if not 0.5 <= duration <= 10.0:
        raise ValueError("مدة المقطع لازم تكون بين 0.5 و10 ثانية.")
    source: tuple[bytes, str] | None = None
    if source_image_path:
        path = _scope_input(ctx, source_image_path, ALLOWED_IMAGE_SUFFIXES, MAX_INPUT_IMAGE_BYTES)
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        source = (path.read_bytes(), mime)
    try:
        asset = await media.generate_video(prompt, ratio, resolution, duration, source)
    except Exception as exc:
        raise RuntimeError(_failure_message(exc)) from exc
    output = _new_output(ctx, asset.suffix)
    _write_new(output, asset.data)
    _audit(ctx, "video_generated", asset, output, {"seconds": duration})
    return (
        f"تم إنتاج الفيديو بنجاح.\nMEDIA_FILE: {output}\n"
        f"الموديل: {asset.label}\nالدقة: {resolution} / {ratio} / {duration:g} ثانية"
    )


async def _voice(ctx: RunContext[MediaToolContext], text: str, voice: str, rate: str) -> str:
    text = text.strip()
    if not text:
        raise ValueError("النص المطلوب نطقه مطلوب.")
    if len(text) > MAX_TTS_CHARS:
        raise ValueError(f"النص أطول من {MAX_TTS_CHARS} حرف؛ قسّمه على مقاطع.")
    try:
        asset = await media.synthesize_speech(text, voice, rate)
    except Exception as exc:
        raise RuntimeError(_failure_message(exc)) from exc
    output = _new_output(ctx, asset.suffix)
    _write_new(output, asset.data)
    _audit(ctx, "voice_generated", asset, output, {"chars": len(text)})
    return (
        f"تم توليد المقطع الصوتي.\nMEDIA_FILE: {output}\n"
        f"الموديل: {asset.label}\nالصوت الفعلي: {asset.model} / السرعة: {rate}"
    )


async def _transcribe(ctx: RunContext[MediaToolContext], source_audio_path: str, language: str) -> str:
    path = _scope_input(ctx, source_audio_path, ALLOWED_AUDIO_SUFFIXES, MAX_INPUT_AUDIO_BYTES)
    try:
        transcript = await media.transcribe_audio(path.read_bytes(), language or None)
    except Exception as exc:
        raise RuntimeError(_failure_message(exc)) from exc
    _audit(ctx, "audio_transcribed", None, path, {"provider": transcript.provider, "model": transcript.model})
    duration = f"{transcript.duration:.1f}s" if transcript.duration else "غير معروفة"
    return (
        f"النص المفرّغ ({transcript.language or 'auto'}، المدة {duration}):\n{transcript.text}\n"
        f"المزود: {transcript.provider} · {transcript.model}"
    )


async def _describe(ctx: RunContext[MediaToolContext], source_image_path: str, question: str) -> str:
    path = _scope_input(ctx, source_image_path, ALLOWED_IMAGE_SUFFIXES, MAX_INPUT_IMAGE_BYTES)
    mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    try:
        answer = await media.describe_image(path.read_bytes(), mime, question)
    except Exception as exc:
        raise RuntimeError(_failure_message(exc)) from exc
    _audit(ctx, "image_described", None, path, {"provider_chain": "vision"})
    return answer


def register_media_tools(agent) -> None:
    """Register creative tools on the DIVA-only content-design agent."""

    @agent.tool(name="diva_generate_image", timeout=360)
    async def diva_generate_image(
        ctx: RunContext[MediaToolContext],
        prompt: str,
        aspect_ratio: str = "1:1",
        image_size: str = "1K",
        local_only: bool = False,
    ) -> str:
        """أنشئ صورة من وصف نصي. استخدم local_only=True للتوليد دون إنترنت عبر Chitra Tiny بدقة 256×256 وجودة مسودّة؛ الوضع الافتراضي يجرب FLUX.2 ثم Pollinations ثم المحلي."""
        return await _image(ctx, prompt, aspect_ratio, image_size, None, local_only)

    @agent.tool(name="diva_edit_image", timeout=240)
    async def diva_edit_image(
        ctx: RunContext[MediaToolContext],
        source_image_path: str,
        prompt: str,
        aspect_ratio: str = "1:1",
        image_size: str = "1K",
    ) -> str:
        """عدّل صورة سبق أن أنشأتها DIVA داخل مساحة حسابك فقط؛ لا تستبدل الصورة الأصلية."""
        return await _image(ctx, prompt, aspect_ratio, image_size, source_image_path, False)

    @agent.tool(name="diva_generate_video", timeout=900)
    async def diva_generate_video(
        ctx: RunContext[MediaToolContext],
        prompt: str,
        aspect_ratio: str = "9:16",
        resolution: str = "720p",
        duration_seconds: float = 2.0,
        source_image_path: str | None = None,
    ) -> str:
        """أنشئ فيديو من وصف نصي عبر LTX، أو حرّك صورة عبر LTX-2.3. يتطلبان توكن Hugging Face مجانيًا وحصة ZeroGPU يومية؛ لا يوجد توليد فيديو محلي عملي على الجهاز الحالي. المدة 0.5-10 ثوانٍ."""
        return await _video(ctx, prompt, aspect_ratio, resolution, duration_seconds, source_image_path)

    @agent.tool(name="diva_generate_voice", timeout=240)
    async def diva_generate_voice(
        ctx: RunContext[MediaToolContext],
        text: str,
        voice: str = "auto",
        rate: str = "+0%",
    ) -> str:
        """حوّل النص إلى صوت. auto/salma/shakir/amina تستخدم أصواتًا مصرية عبر Edge TTS؛ piper-kareem يستخدم نموذجًا محليًا دون إنترنت بصوت عربي أردني."""
        return await _voice(ctx, text, voice, rate)

    @agent.tool(name="diva_transcribe_audio", timeout=600)
    async def diva_transcribe_audio(
        ctx: RunContext[MediaToolContext],
        source_audio_path: str,
        language: str = "ar",
    ) -> str:
        """فرّغ ملف صوتي/رسالة صوتية داخل مساحة حسابك إلى نص."""
        return await _transcribe(ctx, source_audio_path, language)

    @agent.tool(name="diva_describe_image", timeout=180)
    async def diva_describe_image(
        ctx: RunContext[MediaToolContext],
        source_image_path: str,
        question: str = "",
    ) -> str:
        """اقرأ صورة داخل مساحة حسابك: وصف العناصر، النص الظاهر، وتفاصيل يحتاجها المستخدم."""
        return await _describe(ctx, source_image_path, question)
