"""Backwards-compatible re-export of the SIRA settings.

The implementation moved to ``shared/sira/settings.py`` so the shared RAG
engine can read the owner's runtime configuration without importing the app
layer (the layer boundary rule forbids ``shared -> apps``).
"""

from shared.sira.settings import (  # noqa: F401
    DEFAULT_DATABASE_URL,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_OLLAMA_URL,
    SiraSettings,
    _read_env_file,
    load_settings,
)

__all__ = [
    "DEFAULT_DATABASE_URL",
    "DEFAULT_GEMINI_MODEL",
    "DEFAULT_OLLAMA_URL",
    "SiraSettings",
    "load_settings",
]
