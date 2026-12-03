"""Claim-review notifications for SIRA.

The sender lives in ``shared`` because both the app layer and the shared RAG
engine need it, and the layer rule forbids ``shared -> apps`` and
``core -> apps`` imports. The bot credentials are resolved from the owner's
runtime settings; nothing is stored in the repository.
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from shared.sira.settings import load_settings

REVIEW_PROFILES = (
    "~/.config/bixoheroai/telegram.env",
    "~/.config/bixoheroai/diva-telegram.env",
)


def _post_json(url: str, payload: dict[str, Any], *, timeout: int = 120) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def review_channel() -> tuple[str, str]:
    """Resolve the bot token and chat id used for claim review cards."""
    settings = load_settings(REVIEW_PROFILES)
    return settings.review_telegram_bot_token, settings.review_telegram_chat_id


def send_claim_review(
    bot_token: str,
    chat_id: str,
    claim_id: int,
    statement: str,
    sources: list[dict[str, str]],
    *,
    recheck_note: str = "",
    timeout: int = 45,
) -> None:
    """Send one independently actionable claim to the owner's review bot."""
    if not bot_token or not chat_id:
        raise RuntimeError("SIRA claim review Telegram credentials are missing")
    lines = [f"معلومة للمراجعة رقم #{claim_id}", statement[:900]]
    if recheck_note:
        lines.extend(["", "مراجعة دورية:", recheck_note[:500]])
    lines.extend(["", "المصادر:"])
    for index, source in enumerate(sources[:6], start=1):
        title = str(source.get("title") or source.get("publisher") or f"مصدر {index}")[:180]
        url = str(source.get("url") or "")
        publisher = str(source.get("publisher") or "")[:100]
        lines.append(f"{index}. {publisher}: {title}")
        if url:
            lines.append(url[:700])
    if not sources:
        lines.append("لم يتوفر رابط مصدر مباشر صالح؛ لا تعتمد المعلومة قبل توفيره.")
    keyboard = {"inline_keyboard": [
        [{"text": "تم التأكيد / تحقق", "callback_data": f"sira:{claim_id}:confirmed"}],
        [{"text": "غير مؤكدة / غير محققة", "callback_data": f"sira:{claim_id}:unverified"}],
        [{"text": "محتمل", "callback_data": f"sira:{claim_id}:plausible"}],
    ]}
    result = _post_json(
        f"https://api.telegram.org/bot{bot_token}/sendMessage",
        {"chat_id": int(chat_id), "text": "\n".join(lines)[:3900],
         "disable_web_page_preview": True, "reply_markup": keyboard},
        timeout=timeout,
    )
    if not result.get("ok"):
        raise RuntimeError("Telegram rejected the individual claim review message")
