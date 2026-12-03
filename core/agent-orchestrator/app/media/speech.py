"""Voice I/O for DIVA: Edge TTS online, Piper local, and local faster-whisper."""
from __future__ import annotations

import asyncio
import base64
import io
import shutil
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from app.media.base import (
    MediaAsset,
    MediaProviderError,
    Transcript,
    detect_audio,
    http_client,
    run_chain,
    settings,
)

EDGE_VOICES = {
    "salma": "ar-EG-SalmaNeural",
    "shakir": "ar-EG-ShakirNeural",
    "amina": "ar-EG-AminaNeural",
    "zariyah": "ar-SA-ZariyahNeural",
    "hamed": "ar-SA-HamedNeural",
    "fatima": "ar-AE-FatimaNeural",
    "hamdan": "ar-AE-HamdanNeural",
    "amany": "ar-SY-AmanyNeural",
    "mouna": "ar-MA-MounaNeural",
}

GEMINI_VOICES = {
    "aoede": "Aoede",
    "kore": "Kore",
    "puck": "Puck",
    "charon": "Charon",
    "fenrir": "Fenrir",
    "leda": "Leda",
    "orus": "Orus",
    "zephyr": "Zephyr",
}

MAX_TTS_CHARS = 3000
WHISPER_MODELS: dict[tuple[str, str, str], Any] = {}
WHISPER_LOCK = asyncio.Lock()


def _ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def wav_from_l16(data: bytes, *, rate: int = 24000, channels: int = 1, width: int = 2) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(width)
        handle.setframerate(rate)
        handle.writeframes(data)
    return buffer.getvalue()


def to_mp3(audio: bytes) -> bytes | None:
    """Transcode speech to MP3 for small, Telegram-friendly voice notes."""
    binary = _ffmpeg()
    if not binary:
        return None
    try:
        completed = subprocess.run(
            [binary, "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-vn", "-f", "mp3", "-b:a", "96k", "pipe:1"],
            input=audio,
            capture_output=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0 or len(completed.stdout) < 1024:
        return None
    return completed.stdout


# ---------------------------------------------------------------------------
# Text to speech
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SpeechRequest:
    text: str
    voice: str = "auto"
    rate: str = "+0%"


async def _gemini_tts(provider: str, request: SpeechRequest) -> MediaAsset:
    key = (settings().cloud_api_key or "").strip()
    if not key:
        raise MediaProviderError(provider, "مفتاح Gemini غير مضبوط")
    model = getattr(settings(), "media_gemini_tts_model", "gemini-3.8-flash-tts")
    voice = GEMINI_VOICES.get(request.voice.lower(), "Aoede")
    payload = {
        "contents": [{"parts": [{"text": request.text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
        },
    }
    async with http_client("tts") as client:
        response = await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json=payload,
            timeout=httpx.Timeout(180.0, connect=20.0),
        )
    if response.status_code == 429:
        raise MediaProviderError(provider, "الحصة الصوتية غير متاحة الآن", quota_exhausted=True)
    if response.is_error:
        raise MediaProviderError(provider, f"HTTP {response.status_code}: {response.text[:200]}")
    data = response.json()
    candidates = data.get("candidates") or []
    for candidate in candidates:
        for part in candidate.get("content", {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                raw = base64.b64decode(inline["data"], validate=True)
                if raw[:4] != b"RIFF":
                    raw = wav_from_l16(raw)
                mp3 = to_mp3(raw)
                if mp3:
                    return MediaAsset(mp3, "audio/mpeg", ".mp3", provider, model, {"voice": voice})
                return MediaAsset(raw, "audio/wav", ".wav", provider, model, {"voice": voice})
    raise MediaProviderError(provider, "لم يرجع Gemini أي صوت")


async def _edge_tts(provider: str, request: SpeechRequest) -> MediaAsset:
    try:
        import edge_tts
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise MediaProviderError(provider, "حزمة edge-tts غير مثبتة") from exc
    if request.voice.lower() in {"piper", "piper-kareem", "local"}:
        raise MediaProviderError(provider, "تم اختيار صوت Piper المحلي بدل الصوت السحابي")
    voice = EDGE_VOICES.get(request.voice.lower(), EDGE_VOICES["salma"])
    try:
        communicate = edge_tts.Communicate(text=request.text, voice=voice, rate=request.rate)
        chunks = bytearray()
        async for event in communicate.stream():
            if event.get("type") == "audio":
                chunks.extend(event["data"])
    except Exception as exc:  # edge-tts raises its own error types
        raise MediaProviderError(provider, f"فشل توليد الصوت ({type(exc).__name__})", retryable=True) from exc
    body = bytes(chunks)
    if len(body) < 512:
        raise MediaProviderError(provider, "ناتج صوتي فارغ", retryable=True)
    suffix, mime = detect_audio(body)
    return MediaAsset(body, mime, suffix, provider, voice, {"rate": request.rate})


async def _piper(provider: str, request: SpeechRequest) -> MediaAsset:
    model = getattr(settings(), "media_piper_model", "") or ""
    if not model or not Path(model).is_file():
        raise MediaProviderError(provider, "ملف صوت Piper المحلي غير مضبوط")

    def _run() -> bytes:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
            output_path = Path(handle.name)
        try:
            completed = subprocess.run(
                [sys.executable, "-m", "piper", "-m", model, "-f", str(output_path)],
                input=request.text.encode("utf-8"),
                capture_output=True,
                timeout=180,
                check=False,
            )
            if completed.returncode != 0 or not output_path.is_file():
                detail = (completed.stderr or completed.stdout).decode("utf-8", errors="replace")[-250:]
                raise MediaProviderError(provider, f"فشل Piper المحلي: {detail}", retryable=True)
            return output_path.read_bytes()
        finally:
            output_path.unlink(missing_ok=True)

    body = await asyncio.to_thread(_run)
    if len(body) < 512:
        raise MediaProviderError(provider, "ناتج Piper الصوتي فارغ", retryable=True)
    mp3 = to_mp3(body)
    if mp3:
        return MediaAsset(mp3, "audio/mpeg", ".mp3", provider, Path(model).stem, {"local": True})
    suffix, mime = detect_audio(body)
    return MediaAsset(body, mime, suffix, provider, Path(model).stem, {"local": True})


TTS_PROVIDERS = {
    "gemini_tts": _gemini_tts,
    "edge_tts": _edge_tts,
    "piper": _piper,
}


async def synthesize_speech(text: str, voice: str = "auto", rate: str = "+0%") -> MediaAsset:
    cleaned = " ".join(text.split())
    if not cleaned:
        raise ValueError("النص المطلوب نطقه فارغ.")
    if len(cleaned) > MAX_TTS_CHARS:
        raise ValueError(f"النص أطول من {MAX_TTS_CHARS} حرف؛ قسّمه على مقاطع.")
    request = SpeechRequest(cleaned, voice, rate)

    async def call(provider: str) -> MediaAsset:
        handler = TTS_PROVIDERS.get(provider)
        if handler is None:
            raise MediaProviderError(provider, "مزود صوت غير معروف")
        return await handler(provider, request)

    return await run_chain("tts", call)


# ---------------------------------------------------------------------------
# Speech to text
# ---------------------------------------------------------------------------

def _whisper_model() -> tuple[str, str, str]:
    model = getattr(settings(), "media_whisper_model", "small") or "small"
    device = getattr(settings(), "media_whisper_device", "cpu") or "cpu"
    compute = "int8" if device == "cpu" else "float16"
    return model, device, compute


def _load_whisper() -> Any:
    from faster_whisper import WhisperModel

    model_name, device, compute = _whisper_model()
    key = (model_name, device, compute)
    cached = WHISPER_MODELS.get(key)
    if cached is not None:
        return cached
    directory = getattr(settings(), "media_whisper_dir", "/home/basil/BIXOHEROAI/models/whisper")
    loaded = WhisperModel(model_name, device=device, compute_type=compute, download_root=directory)
    WHISPER_MODELS[key] = loaded
    return loaded


async def _local_whisper(provider: str, audio: bytes, language: str | None) -> Transcript:
    """Normalize browser recordings before decoding, then retry without VAD.

    Browser Opus recordings can be extremely quiet. Whisper's VAD may discard
    those recordings as silence even though speech is present. ffmpeg's dynamic
    normalization makes the level consistent; the raw recording remains the
    fallback when ffmpeg is unavailable or cannot decode the container.
    """
    with tempfile.NamedTemporaryFile(suffix=".audio", delete=False) as handle:
        handle.write(audio)
        raw_name = handle.name
    wav_handle = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    wav_name = wav_handle.name
    wav_handle.close()
    input_name = raw_name
    ffmpeg = _ffmpeg()
    if ffmpeg:
        try:
            converted = subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", raw_name,
                 "-vn", "-ac", "1", "-ar", "16000", "-af",
                 "highpass=f=70,lowpass=f=7600,dynaudnorm=f=150:g=15:p=0.95",
                 "-c:a", "pcm_s16le", wav_name],
                capture_output=True, timeout=45, check=False,
            )
            if converted.returncode == 0 and Path(wav_name).is_file() and Path(wav_name).stat().st_size > 2048:
                input_name = wav_name
        except (OSError, subprocess.SubprocessError):
            pass

    try:
        def _run() -> tuple[str, str, float | None]:
            model = _load_whisper()
            detected = language or ""
            duration = None
            # First pass keeps VAD for clean segmentation. If it suppresses a
            # quiet utterance, a second pass decodes the normalized audio raw.
            for use_vad in (True, False):
                segments, info = model.transcribe(
                    input_name,
                    language=language or "ar",
                    beam_size=5,
                    best_of=5,
                    vad_filter=use_vad,
                    vad_parameters={
                        "threshold": 0.35,
                        "min_speech_duration_ms": 180,
                        "min_silence_duration_ms": 500,
                        "speech_pad_ms": 350,
                    } if use_vad else None,
                    initial_prompt=(
                        "تحدث المتكلم باللهجة المصرية العامية. اكتب الكلام كما قيل بالمصري، "
                        "ولا تحوله إلى العربية الفصحى. كلمات شائعة: عايز، عاوز، إزاي، ليه، "
                        "مش، مفيش، كده، دلوقتي، النهارده، بقى، هنعمل، هتعمل، تمام. "
                        "احتفظ بأسماء المنتجات والتقنيات الإنجليزية مثل BIXO وAPI وPython وReact."
                    ),
                    condition_on_previous_text=False,
                    no_speech_threshold=0.60,
                    compression_ratio_threshold=2.4,
                    log_prob_threshold=-1.0,
                )
                text = " ".join(segment.text.strip() for segment in segments).strip()
                duration = getattr(info, "duration", duration)
                detected = getattr(info, "language", detected) or detected
                if text:
                    return text, detected, duration
            return "", detected, duration

        async with WHISPER_LOCK:
            text, detected, duration = await asyncio.to_thread(_run)
    finally:
        Path(raw_name).unlink(missing_ok=True)
        Path(wav_name).unlink(missing_ok=True)
    if not text:
        raise MediaProviderError(provider, "لم يتم التعرف على كلام واضح؛ قد يكون التسجيل صامتًا أو مستوى الميكروفون منخفضًا", retryable=True)
    model_name, _, _ = _whisper_model()
    return Transcript(text, detected, provider, f"faster-whisper {model_name}", duration)


async def _gemini_transcribe(provider: str, audio: bytes, language: str | None) -> Transcript:
    key = (settings().cloud_api_key or "").strip()
    if not key:
        raise MediaProviderError(provider, "مفتاح Gemini غير مضبوط")
    model = getattr(settings(), "media_gemini_stt_model", "gemini-3.5-transcribe")
    mime = "audio/wav" if audio[:4] == b"RIFF" else "audio/ogg" if audio[:4] == b"OggS" else "audio/mpeg"
    instruction = f"Transcribe the speech verbatim in language {language}." if language else "Transcribe the speech verbatim. Return only the transcript."
    payload = {
        "contents": [
            {
                "parts": [
                    {"inline_data": {"mime_type": mime, "data": base64.b64encode(audio).decode("ascii")}},
                    {"text": instruction},
                ]
            }
        ]
    }
    async with http_client("stt") as client:
        response = await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json=payload,
            timeout=httpx.Timeout(300.0, connect=20.0),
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
        raise MediaProviderError(provider, "لم يرجع Gemini نصًا", retryable=True)
    return Transcript(text, language or "auto", provider, model)


async def _groq_whisper(provider: str, audio: bytes, language: str | None) -> Transcript:
    key = (settings().groq_api_key or "").strip()
    if not key:
        raise MediaProviderError(provider, "مفتاح Groq غير مضبوط")
    model = getattr(settings(), "media_groq_stt_model", "whisper-large-v3-turbo")
    files = {"file": ("audio.ogg", audio, "audio/ogg")}
    data = {"model": model, "response_format": "json"}
    if language:
        data["language"] = language
    async with http_client("stt") as client:
        response = await client.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {key}"},
            files=files,
            data=data,
        )
    if response.status_code == 429:
        raise MediaProviderError(provider, "الحصة غير متاحة", quota_exhausted=True)
    if response.is_error:
        raise MediaProviderError(provider, f"HTTP {response.status_code}: {response.text[:200]}")
    text = (response.json().get("text") or "").strip()
    if not text:
        raise MediaProviderError(provider, "نص فارغ من Groq", retryable=True)
    return Transcript(text, language or "auto", provider, model)


STT_PROVIDERS = {
    "local_whisper": _local_whisper,
    "gemini_transcribe": _gemini_transcribe,
    "groq_whisper": _groq_whisper,
}


async def transcribe_audio(audio: bytes, language: str | None = None) -> Transcript:
    if not audio:
        raise ValueError("الملف الصوتي فارغ.")
    if language:
        language = language.strip().lower()[:5] or None

    async def call(provider: str) -> Transcript:
        handler = STT_PROVIDERS.get(provider)
        if handler is None:
            raise MediaProviderError(provider, "مزود تفريغ صوت غير معروف")
        return await handler(provider, audio, language)

    return await run_chain("stt", call)
