"""DIVA media capability layer.

Public surface used by the DIVA agent tools and the media ingest endpoint.
Free and open-source backends are preferred; every call is routed through an
ordered, quota-guarded provider chain (see :mod:`app.media.base`).
"""
from app.media.base import (
    MediaAsset,
    MediaCapabilityError,
    MediaProviderError,
    Transcript,
    usage_snapshot,
)
from app.media.image import generate_image
from app.media.speech import synthesize_speech, transcribe_audio
from app.media.video import generate_video
from app.media.vision import describe_image, describe_video

__all__ = [
    "MediaAsset",
    "MediaCapabilityError",
    "MediaProviderError",
    "Transcript",
    "describe_image",
    "describe_video",
    "generate_image",
    "generate_video",
    "synthesize_speech",
    "transcribe_audio",
    "usage_snapshot",
]
