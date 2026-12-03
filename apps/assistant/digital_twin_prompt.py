"""Scheduled Telegram prompts and weekly owner review for the Digital Twin."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from apps.assistant import digital_twin

CAIRO = ZoneInfo("Africa/Cairo")
STATE_FILE = Path(os.getenv("TELEGRAM_STATE_FILE", str(Path.home() / ".local/state/bixoheroai-telegram/state.json")))


def load_state() -> dict:
    try:
        value = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {"offset": 0, "thread_id": "telegram-private-digital-twin"}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = STATE_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    temp.chmod(0o600)
    temp.replace(STATE_FILE)
    STATE_FILE.chmod(0o600)


async def send(text: str, dry_run: bool = False) -> None:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = int(os.environ["TELEGRAM_ALLOWED_USER_ID"])
    if dry_run:
        print(text)
        return
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0)) as client:
        response = await client.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
        )
        response.raise_for_status()
        if not response.json().get("ok"):
            raise RuntimeError("Telegram rejected Digital Twin message")


async def question_run(dry_run: bool = False, force: bool = False) -> None:
    state = load_state()
    session = state.get("digital_twin_interview")
    if not isinstance(session, dict):
        session = digital_twin.new_session()
        session["started_at"] = datetime.now(CAIRO).isoformat()
        state["digital_twin_interview"] = session
    if not session.get("active", True):
        print("Digital Twin interview paused; no question sent.")
        return
    index = int(session.get("index", 0))
    if index >= len(digital_twin.QUESTIONS):
        if not session.get("completion_notified"):
            await send("اكتملت مقابلة تأسيس Digital Twin. استخدم /twin review لمراجعة ملفك أو صحح أي معلومة من خلال مقابلة جديدة.", dry_run)
            session["completion_notified"] = True
            save_state(state)
        return
    if session.get("last_sent_index") == index and not force:
        print(f"Question {index + 1} already sent; waiting for the owner's answer.")
        return
    await send(digital_twin.question_text(index), dry_run)
    if not dry_run:
        session["last_sent_index"] = index
        session["last_sent_date"] = datetime.now(CAIRO).date().isoformat()
        save_state(state)


async def review_run(dry_run: bool = False) -> None:
    state = load_state()
    session = state.get("digital_twin_interview") or {}
    answers = session.get("answers") or {}
    if not answers:
        print("No Digital Twin answers yet; weekly review skipped.")
        return
    now = datetime.now(CAIRO)
    week = now.strftime("%G-W%V")
    if session.get("last_review_week") == week and not dry_run:
        print("Weekly Digital Twin review already sent.")
        return
    lines = ["مراجعة أسبوعية لملفك الرقمي — BASILLIO", f"الإجابات المؤكدة: {len(answers)}/{len(digital_twin.QUESTIONS)}"]
    for item in digital_twin.QUESTIONS:
        answer = answers.get(item["key"])
        if answer:
            lines.append(f"\n• {item['title']}: {answer[:240]}")
    lines.append("\nراجع المعلومات وصحح أي تغيير من خلال /twin review أو استكمل الأسئلة بـ /twin resume.")
    await send("\n".join(lines)[:3800], dry_run)
    if not dry_run:
        session["last_review_week"] = week
        state["digital_twin_interview"] = session
        save_state(state)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("question", "review"), required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if args.mode == "question":
        await question_run(args.dry_run, args.force)
    else:
        await review_run(args.dry_run)


if __name__ == "__main__":
    asyncio.run(main())
