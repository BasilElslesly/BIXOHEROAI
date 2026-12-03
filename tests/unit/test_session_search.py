"""Tests for the session search capability adapted from the Hermes agent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from shared.session_search import engine, index


@pytest.fixture()
def sample_log(tmp_path: Path) -> Path:
    """A small transcript shaped like the assistant session logs."""
    path = tmp_path / "session-alpha.jsonl"
    rows = [
        {
            "type": "session",
            "id": "alpha",
            "timestamp": "2026-11-20T10:00:00.000Z",
            "cwd": "/home/basil/BIXOHEROAI",
        },
        {
            "type": "message",
            "id": "m1",
            "timestamp": "2026-11-20T10:00:01.000Z",
            "message": {"role": "user", "content": [{"type": "text", "text": "عايز ملخص عن الفاتورة الإلكترونية"}]},
        },
        {
            "type": "message",
            "id": "m2",
            "timestamp": "2026-11-20T10:00:05.000Z",
            "message": {"role": "assistant", "content": [{"type": "text", "text": "نسبة الضريبة 14% حسب القانون 149 لسنة 2026"}]},
        },
        {
            "type": "message",
            "id": "m3",
            "timestamp": "2026-11-20T10:01:00.000Z",
            "message": {"role": "user", "content": [{"type": "text", "text": "تمام، اكمل الفاتورة الإلكترونية"}]},
        },
    ]
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    return path


@pytest.fixture()
def indexed(tmp_path: Path, sample_log: Path):
    index_path = tmp_path / "index.sqlite"
    stats = index.refresh_index(index_path, log_roots=[sample_log.parent], memory_rows=None)
    return index_path, stats


class TestNormalizationAndRedaction:
    def test_arabic_letters_survive_normalization(self):
        # A too-broad diacritic range once stripped the Arabic letters entirely.
        normalized = index.normalize_text("الفاتورة الإلكترونية")
        assert "فاتوره" in normalized
        assert "الكترونيه" in normalized
        assert normalized.strip() != ""

    def test_article_prefix_is_dropped(self):
        assert index.normalize_text("الضريبة") == index.normalize_text("ضريبة")

    def test_secret_shapes_are_masked(self):
        masked = index.redact_secrets("bot token = 123456789:AAbbCCddEEffGGhhIIjjKKllMMnnOOppQQrrSS")
        assert "123456789" not in masked
        assert "***" in masked

    def test_normal_long_hex_is_masked(self):
        masked = index.redact_secrets("id " + "a" * 48)
        assert "a" * 48 not in masked


class TestIndexing:
    def test_index_counts_messages(self, indexed):
        index_path, stats = indexed
        assert stats["files_indexed"] == 1
        assert stats["sessions"] == 1

    def test_second_refresh_skips_unchanged_file(self, indexed, sample_log):
        index_path, _ = indexed
        stats = index.refresh_index(index_path, log_roots=[sample_log.parent], memory_rows=None)
        assert stats["files_skipped"] == 1
        assert stats["files_indexed"] == 0


class TestSearchShapes:
    def test_discovery_finds_arabic_session(self, indexed):
        index_path, _ = indexed
        payload = engine.search_sessions(
            "الفاتورة الإلكترونية",
            index_path=index_path,
            log_roots=[],
            refresh=False,
            include_memory=False,
        )
        assert payload["shape"] == "discover"
        assert payload["success"] is True
        assert payload["total_matched_sessions"] >= 1
        top = payload["results"][0]
        assert top["session_id"] == "alpha"
        assert top["anchor"]["role"] in {"user", "assistant"}
        assert top["session"]["messages"]

    def test_discovery_ranks_the_relevant_message_first(self, indexed):
        index_path, _ = indexed
        payload = engine.search_sessions(
            "نسبة الضريبة",
            index_path=index_path,
            log_roots=[],
            refresh=False,
            include_memory=False,
        )
        anchor = payload["results"][0]["anchor"]
        assert "14%" in anchor["content"]

    def test_read_shape_returns_head_and_tail(self, indexed):
        index_path, _ = indexed
        payload = engine.search_sessions(
            session_id="alpha",
            index_path=index_path,
            log_roots=[],
            refresh=False,
            include_memory=False,
        )
        assert payload["shape"] == "read"
        assert payload["total_messages"] == 3
        assert len(payload["results"]) == 3

    def test_scroll_shape_returns_window(self, indexed):
        index_path, _ = indexed
        payload = engine.search_sessions(
            session_id="alpha",
            around_message_id=1,
            window=1,
            index_path=index_path,
            log_roots=[],
            refresh=False,
            include_memory=False,
        )
        assert payload["shape"] == "scroll"
        indexes = [row["msg_index"] for row in payload["results"]]
        assert indexes == [0, 1, 2]

    def test_browse_shape_lists_sessions(self, indexed):
        index_path, _ = indexed
        payload = engine.search_sessions(
            index_path=index_path,
            log_roots=[],
            refresh=False,
            include_memory=False,
        )
        assert payload["shape"] == "browse"
        assert payload["results"][0]["session_id"] == "alpha"

    def test_unknown_session_is_reported_not_raised(self, indexed):
        index_path, _ = indexed
        payload = engine.search_sessions(
            session_id="does-not-exist",
            index_path=index_path,
            log_roots=[],
            refresh=False,
            include_memory=False,
        )
        assert payload["success"] is False
        assert "unknown session_id" in payload["error"]

    def test_excluded_sessions_are_skipped(self, indexed):
        index_path, _ = indexed
        payload = engine.search_sessions(
            "الفاتورة",
            exclude_session_ids=["alpha"],
            index_path=index_path,
            log_roots=[],
            refresh=False,
            include_memory=False,
        )
        assert all(row["session_id"] != "alpha" for row in payload["results"])


class TestRelativeBounds:
    def test_relative_window_is_parsed(self):
        import time

        bound = engine._parse_bound("7d", time.time())
        assert bound is not None
        assert bound < time.time()

    def test_iso_bound_is_parsed(self):
        bound = engine._parse_bound("2026-01-01", 0)
        assert bound is not None and bound > 0

    def test_bad_bound_is_ignored(self):
        assert engine._parse_bound("not-a-date", 0) is None


class TestOrchestratorTool:
    def test_tool_returns_json_payload(self, indexed, monkeypatch):
        from app.session_search import search_bixo_sessions
        import asyncio

        index_path, _ = indexed
        monkeypatch.setattr(
            "app.session_search.search_sessions",
            lambda **kwargs: engine.search_sessions(
                "الفاتورة",
                index_path=index_path,
                log_roots=[],
                refresh=False,
                include_memory=False,
            ),
        )
        raw = asyncio.run(search_bixo_sessions(query="الفاتورة"))
        payload = json.loads(raw)
        assert payload["success"] is True
        assert payload["results"]
