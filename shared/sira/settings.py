"""SIRA runtime settings, loaded from the environment and the owner's secret files.

This module lives in ``shared`` because two layers need it: the app layer
(``apps.sira``) and the shared RAG engine (``shared.sira``). The app layer
imports it from here through a thin re-export in ``apps/sira/config.py``.

Secrets are read at runtime only; they are never copied into the repository.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_DATABASE_URL = "postgresql:///bixoheroai_orchestrator?user=basil"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"


def _read_env_file(path: str | Path) -> dict[str, str]:
    """يقرأ ملف env بصيغة KEY=VALUE دون تعديله ودون طباعة القيم."""
    values: dict[str, str] = {}
    file_path = Path(path).expanduser()
    if not file_path.is_file():
        return values
    for raw_line in file_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip("\"'")
    return values


@dataclass
class SiraSettings:
    database_url: str = DEFAULT_DATABASE_URL
    gemini_api_key: str = ""
    gemini_model: str = DEFAULT_GEMINI_MODEL
    ollama_url: str = DEFAULT_OLLAMA_URL
    ollama_model: str = "gemma4:e2b-bixo"
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_bot_label: str = "DIVA"
    review_telegram_bot_token: str = ""
    review_telegram_chat_id: str = ""
    max_clusters: int = 12
    verify_top_clusters: int = 3
    min_articles: int = 8
    embedding_timeout_seconds: float = 8.0
    extra: dict[str, str] = field(default_factory=dict)

    @property
    def has_gemini(self) -> bool:
        return bool(self.gemini_api_key)


def load_settings(profiles: tuple[str, ...] = ()) -> SiraSettings:
    """يبني الإعدادات من متغيرات البيئة ثم من ملفات أسرار المالك المحلية.

    ملفات الأسرار تُقرأ في وقت التشغيل فقط، ولا تُنسخ ولا تُطبع ولا تُحفظ
    داخل المستودع. مفتاح نموذج Gemini يأتي من ملف أسرار المالك أو من البيئة.
    """
    env: dict[str, str] = {}
    for profile in profiles:
        env.update(_read_env_file(profile))

    def pick(*names: str, default: str = "") -> str:
        for name in names:
            value = os.getenv(name)
            if value:
                return value
            value = env.get(name)
            if value:
                return value
        return default

    settings = SiraSettings(
        database_url=pick("SIRA_DATABASE_URL", "BIXOHEROAI_DATABASE_URL", default=DEFAULT_DATABASE_URL),
        gemini_api_key=pick("SIRA_GEMINI_API_KEY", "BIXOHEROAI_CLOUD_API_KEY", "GEMINI_API_KEY"),
        gemini_model=pick("SIRA_GEMINI_MODEL", "BIXOHEROAI_CLOUD_MODEL", default=DEFAULT_GEMINI_MODEL),
        ollama_url=pick("SIRA_OLLAMA_URL", "BIXOHEROAI_OLLAMA_URL", default=DEFAULT_OLLAMA_URL),
        ollama_model=pick("SIRA_OLLAMA_MODEL", "BIXOHEROAI_MORNING_MODEL", default="gemma4:e2b-bixo"),
        # DIVA is the owner's daily briefing channel; prefer it even when the
        # legacy BIXO Telegram profile is also available to this process.
        # قناة SIRA اليومية: DIVA فقط (أو بوت SIRA الخاص لاحقًا).
        # لا استخدام لبوت BIXO إطلاقًا بقرار المالك.
        telegram_bot_token=pick("SIRA_TELEGRAM_BOT_TOKEN", "DIVA_TELEGRAM_BOT_TOKEN"),
        telegram_chat_id=pick("SIRA_TELEGRAM_CHAT_ID", "DIVA_OWNER_TELEGRAM_ID"),
        # التقرير اليومي (طقس/أخبار/موجز) يذهب إلى DIVA.
        # تقرير التحقق من المصادر والمعلومات التعليمية يذهب إلى BIXO.
        review_telegram_bot_token=pick("SIRA_REVIEW_TELEGRAM_BOT_TOKEN", "TELEGRAM_BOT_TOKEN"),
        review_telegram_chat_id=pick("SIRA_REVIEW_TELEGRAM_CHAT_ID", "TELEGRAM_ALLOWED_USER_ID"),
    )
    label = pick("SIRA_TELEGRAM_BOT_LABEL")
    if label:
        settings.telegram_bot_label = label
    elif pick("SIRA_TELEGRAM_BOT_TOKEN", "DIVA_TELEGRAM_BOT_TOKEN"):
        settings.telegram_bot_label = "DIVA"
    return settings
