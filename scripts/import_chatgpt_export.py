#!/usr/bin/env python3
"""Prepare and optionally import a ChatGPT data export into BIXO private memory.

Dry-run is the default. Pass --execute to transmit conversation text to the
local BIXO orchestrator. The owner API token must be supplied via env.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import zipfile
from pathlib import Path
from typing import Any

import httpx

DEFAULT_URL = "http://127.0.0.1:8034"


def read_export(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            candidates = [name for name in archive.namelist() if name.endswith("conversations.json")]
            if not candidates:
                raise ValueError("The ZIP archive does not contain conversations.json")
            raw = archive.read(candidates[0])
    else:
        raw = path.read_bytes()
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, list):
        raise ValueError("Expected ChatGPT conversations.json to contain a JSON array")
    return payload


def message_text(message: dict[str, Any]) -> str:
    content = message.get("content") or {}
    parts = content.get("parts")
    if isinstance(parts, list):
        values: list[str] = []
        for part in parts:
            if isinstance(part, str):
                values.append(part)
            elif isinstance(part, dict):
                text = part.get("text")
                if isinstance(text, str):
                    values.append(text)
        return "\n".join(value for value in values if value.strip()).strip()
    text = content.get("text") if isinstance(content, dict) else None
    return text.strip() if isinstance(text, str) else ""


def normalize_conversation(conversation: dict[str, Any]) -> dict[str, Any] | None:
    mapping = conversation.get("mapping") or {}
    collected: list[tuple[float, int, dict[str, str]]] = []
    for order, node in enumerate(mapping.values()):
        message = (node or {}).get("message")
        if not isinstance(message, dict):
            continue
        role = ((message.get("author") or {}).get("role") or "").lower()
        if role not in {"user", "assistant"}:
            continue
        metadata = message.get("metadata") or {}
        if metadata.get("is_visually_hidden_from_conversation"):
            continue
        content = message_text(message)
        if not content:
            continue
        created = message.get("create_time")
        try:
            timestamp = float(created) if created is not None else float(order)
        except (TypeError, ValueError):
            timestamp = float(order)
        segments = [content[i:i + 18000] for i in range(0, len(content), 18000)]
        for segment_index, segment in enumerate(segments):
            segment_timestamp = str(created) if created is not None else ""
            if len(segments) > 1:
                segment_timestamp = f"{segment_timestamp} part {segment_index + 1}/{len(segments)}".strip()
            collected.append((timestamp, order + segment_index / 1000, {
                "role": role,
                "content": segment,
                "timestamp": segment_timestamp,
            }))
    collected.sort(key=lambda item: (item[0], item[1]))
    messages = [item[2] for item in collected]
    if not messages:
        return None
    return {
        "conversation_id": str(conversation.get("id") or conversation.get("conversation_id") or ""),
        "title": str(conversation.get("title") or "ChatGPT conversation")[:255],
        "messages": messages,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path, help="ChatGPT conversations.json or export ZIP")
    parser.add_argument("--execute", action="store_true", help="Actually send text to the local BIXO API")
    parser.add_argument("--url", default=os.getenv("BIXO_ORCHESTRATOR_URL", DEFAULT_URL))
    parser.add_argument("--limit", type=int, default=0, help="Limit number of conversations (0 = all)")
    args = parser.parse_args()

    conversations = read_export(args.export)
    normalized = [item for raw in conversations if (item := normalize_conversation(raw))]
    if args.limit > 0:
        normalized = normalized[:args.limit]
    message_count = sum(len(item["messages"]) for item in normalized)
    print(f"Prepared {len(normalized)} conversations and {message_count} text messages.")
    if not args.execute:
        print("DRY RUN: nothing was sent. Re-run with --execute to import.")
        return 0

    token = os.getenv("BIXOHEROAI_OWNER_API_TOKEN", "")
    if not token:
        print("Missing BIXOHEROAI_OWNER_API_TOKEN environment variable.", file=sys.stderr)
        return 2

    imported = 0
    with httpx.Client(timeout=120.0) as client:
        for conversation in normalized:
            messages = conversation["messages"]
            batches = [messages[i:i + 300] for i in range(0, len(messages), 300)]
            for batch_index, batch in enumerate(batches):
                batch_id = conversation["conversation_id"] or f"untitled-{imported}"
                if len(batches) > 1:
                    batch_id = f"{batch_id}:part:{batch_index}"
                response = client.post(
                    f"{args.url.rstrip('/')}/v1/conversations/import",
                    headers={"X-BIXOHEROAI-Owner-Token": token},
                    json={
                        "conversation_id": batch_id,
                        "title": conversation["title"],
                        "messages": batch,
                    },
                )
                response.raise_for_status()
                result = response.json()
                imported += 1
                print(f"Imported {conversation['title'][:70]} — chunks: {result.get('chunks', 0)}")
    print(f"Completed: {imported} conversation batches sent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
