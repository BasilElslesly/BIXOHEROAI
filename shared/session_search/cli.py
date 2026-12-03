"""Command line access to the session search.

    python -m shared.session_search.cli "بحث"
    python -m shared.session_search.cli --browse
    python -m shared.session_search.cli --session <id> --around 12
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from .engine import search_sessions

DEFAULT_DATABASE_URL = os.getenv(
    "BIXOHEROAI_DATABASE_URL", "postgresql:///bixoheroai_orchestrator?user=basil"
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Search past BIXO conversations")
    parser.add_argument("query", nargs="?", default="", help="discovery query")
    parser.add_argument("--browse", action="store_true", help="list recent sessions")
    parser.add_argument("--session", default="", help="session id to read")
    parser.add_argument("--around", type=int, default=None, help="message index to scroll around")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--sort", default="", choices=["", "newest", "oldest"])
    parser.add_argument("--detail", default="adaptive", choices=["adaptive", "full"])
    parser.add_argument("--after", default="")
    parser.add_argument("--before", default="")
    parser.add_argument("--no-memory", action="store_true")
    parser.add_argument("--no-refresh", action="store_true")
    parser.add_argument("--index-path", default="")
    args = parser.parse_args(argv)

    kwargs = {
        "session_id": args.session or None,
        "around_message_id": args.around,
        "limit": args.limit,
        "sort": args.sort or None,
        "detail": args.detail,
        "after": args.after or None,
        "before": args.before or None,
        "include_memory": not args.no_memory,
        "refresh": not args.no_refresh,
        "database_url": None if args.no_memory else DEFAULT_DATABASE_URL,
    }
    if args.index_path:
        kwargs["index_path"] = args.index_path
    if args.browse:
        kwargs["query"] = ""
    else:
        kwargs["query"] = args.query

    payload = search_sessions(**kwargs)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload.get("success") else 1


if __name__ == "__main__":
    sys.exit(main())
