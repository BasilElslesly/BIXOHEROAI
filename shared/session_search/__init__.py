"""Session search over BIXO's own conversation stores.

Capability adapted from the Hermes agent (NousResearch/hermes-agent,
`tools/session_search_tool.py`, MIT) and rebuilt on BIXO-owned data with
BIXO boundaries. Hermes keeps its own SQLite session store; BIXO has no such
store, so this module indexes the conversation history that actually exists
here:

1. the local assistant session logs (JSONL transcripts of past chats),
2. the orchestrator conversation memories (`bixo_memories`, `memory_type=conversation`).

The four Hermes shapes are preserved because they are what makes the tool
predictable:

- DISCOVERY  ``query``                     -> ranked matching sessions
- SCROLL     ``session_id`` + anchor      -> window of messages around the anchor
- READ       ``session_id``                -> head/tail of one session
- BROWSE     no arguments                  -> recent sessions

No LLM call happens anywhere here: every hit is a real stored message.
"""
from __future__ import annotations

from .engine import (
    SearchLimits,
    browse_sessions,
    discover_sessions,
    read_session,
    scroll_session,
    search_sessions,
)

__all__ = [
    "SearchLimits",
    "browse_sessions",
    "discover_sessions",
    "read_session",
    "scroll_session",
    "search_sessions",
]
