"""Unit tests for the self-learning engine (no network, no orchestrator)."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import self_learning


ROOT = Path(__file__).parents[2]


@pytest.fixture
def isolated_state(tmp_path, monkeypatch):
    monkeypatch.setattr(self_learning, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(self_learning, "STATE_FILE", tmp_path / "state" / "state.jsonl")
    monkeypatch.setattr(self_learning, "LAST_RUN_FILE", tmp_path / "state" / "last_run.json")
    monkeypatch.setattr(self_learning, "ORCHESTRATOR_URL", "http://127.0.0.1:1")
    monkeypatch.setattr(self_learning, "OWNER_TOKEN", "test-token")
    from app import learning_tools

    monkeypatch.setattr(learning_tools, "QUEUE_FILE", tmp_path / "queue.jsonl")
    return tmp_path


def test_queue_items_take_priority_over_curriculum(isolated_state):
    from app import learning_tools

    learning_tools.append_learning_item("sales", "بناء عرض بيع")
    topics = self_learning.load_topics(ROOT / "apps/learning/topics.json")
    candidates = self_learning.build_candidates(topics, set())
    assert candidates[0]["kind"] == "queue"
    assert candidates[0]["topic"] == "sales"
    assert candidates[1]["kind"] == "wiki"


def test_load_topics_only_accepts_known_topic_keys(tmp_path):
    topics = self_learning.load_topics(ROOT / "apps/learning/topics.json")
    assert {t["key"] for t in topics} == set(self_learning.ALLOWED_TOPICS)


def test_candidates_skip_processed_urls(isolated_state):
    topics = self_learning.load_topics(ROOT / "apps/learning/topics.json")
    first = self_learning.build_candidates(topics, set())
    assert first and all(c["kind"] == "wiki" for c in first)
    processed = {c["url"] for c in first[:2]}
    second = self_learning.build_candidates(topics, processed)
    urls = {c["url"] for c in second if c["kind"] == "wiki"}
    assert not (processed & urls)


def test_state_key_is_stable_and_short():
    assert self_learning.state_key("https://ar.wikipedia.org/x") == self_learning.state_key("https://ar.wikipedia.org/x")
    assert len(self_learning.state_key("x")) == 24


def test_ingest_item_dry_run_does_not_call_the_orchestrator(isolated_state):
    client = MagicMock()
    ok = self_learning.ingest_item(
        client,
        {"kind": "wiki", "topic": "ai", "topic_label": "الذكاء الاصطناعي", "url": "https://x", "note": ""},
        {"title": "الذكاء الاصطناعي", "extract": "محتوى", "content_urls": {"desktop": {"page": "https://x"}}},
        dry_run=True,
    )
    assert ok is True
    client.post.assert_not_called()


def test_ingest_item_posts_with_metadata_and_owner_token(isolated_state):
    client = MagicMock()
    response = MagicMock()
    response.raise_for_status = lambda: None
    client.post.return_value = response
    ok = self_learning.ingest_item(
        client,
        {"kind": "wiki", "topic": "ai", "topic_label": "الذكاء الاصطناعي", "url": "https://x", "note": ""},
        {"title": "الذكاء الاصطناعي", "extract": "محتوى", "content_urls": {"desktop": {"page": "https://x"}}},
        dry_run=False,
    )
    assert ok is True
    assert client.post.call_count == 2
    _, ingest_kwargs = client.post.call_args_list[0]
    _, progress_kwargs = client.post.call_args_list[1]
    assert ingest_kwargs["headers"]["X-BIXOHEROAI-Owner-Token"] == "test-token"
    body = ingest_kwargs["json"]
    assert body["metadata"]["license"] == "CC BY-SA 3.0"
    assert body["metadata"]["confidence"] == "provisional"
    assert "المصدر:" in body["content"]
    assert body["source"] == "https://x"
    progress = progress_kwargs["json"]
    assert progress["memory_type"] == "learning"
    assert progress["metadata"]["status"] == "indexed"
    assert progress["metadata"]["learning_stage"] == "knowledge_searchable"


def test_ingest_skips_empty_extract(isolated_state):
    client = MagicMock()
    ok = self_learning.ingest_item(
        client,
        {"kind": "wiki", "topic": "ai", "topic_label": "", "url": "", "note": ""},
        {"title": "t", "extract": "", "content_urls": {}},
        dry_run=False,
    )
    assert ok is False
    client.post.assert_not_called()


def test_fetch_wiki_summary_handles_errors_gracefully():
    import httpx

    with httpx.Client() as real_client:
        with patch.object(real_client, "get", side_effect=httpx.ConnectError("down")):
            assert self_learning.fetch_wiki_summary(real_client, "https://ar.wikipedia.org/api/rest_v1/page/summary/%D8%AA%D8%B3%D8%AA") is None


def test_run_records_state_and_does_not_touch_queue_for_wiki_items(isolated_state):
    fake_payload = {
        "title": "الذكاء الاصطناعي",
        "extract": "تعريف موجز",
        "type": "standard",
        "content_urls": {"desktop": {"page": "https://ar.wikipedia.org/wiki/الذكاء_الاصطناعي"}},
    }
    with patch.object(self_learning, "fetch_wiki_summary", return_value=fake_payload), \
         patch.object(self_learning, "load_topics", return_value=[
             {"key": "ai", "label": "الذكاء الاصطناعي", "articles": [{"lang": "ar", "title": "الذكاء الاصطناعي"}]}
         ]), \
         patch.object(self_learning, "ingest_item", return_value=True):
        results = self_learning.run(limit=1, dry_run=False)
    assert results["ingested"] == 1
    assert results["attempted"] == 1
    state_lines = (isolated_state / "state" / "state.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(state_lines) == 1
    assert json.loads(state_lines[0])["url"].startswith("https://ar.wikipedia.org")


def test_disambiguation_pages_are_skipped(isolated_state):
    with patch.object(self_learning, "fetch_wiki_summary", return_value={"type": "disambiguation", "title": "t", "extract": ""}), \
         patch.object(self_learning, "load_topics", return_value=[
             {"key": "ai", "label": "الذكاء الاصطناعي", "articles": [{"lang": "ar", "title": "غامض"}]}
         ]):
        results = self_learning.run(limit=1, dry_run=False)
    assert results["ingested"] == 0
    assert results["failed"] == 1


def test_candidates_skip_processed_canonical_wikipedia_urls(isolated_state):
    topics = [{
        "key": "marketing",
        "label": "التسويق",
        "articles": [{"lang": "ar", "title": "تسويق"}],
    }]
    canonical = "https://ar.wikipedia.org/wiki/%D8%AA%D8%B3%D9%88%D9%8A%D9%82"
    candidates = self_learning.build_candidates(topics, {self_learning.normalize_source_url(canonical)})
    assert candidates == []


def test_dry_run_does_not_mark_wikipedia_items_as_ingested(isolated_state):
    fake_payload = {
        "title": "مقال جديد",
        "extract": "محتوى تجريبي",
        "type": "standard",
        "content_urls": {"desktop": {"page": "https://ar.wikipedia.org/wiki/مقال_جديد"}},
    }
    with patch.object(self_learning, "fetch_wiki_summary", return_value=fake_payload), \
         patch.object(self_learning, "load_topics", return_value=[
             {"key": "ai", "label": "الذكاء الاصطناعي", "articles": [{"lang": "ar", "title": "مقال جديد"}]}
         ]), \
         patch.object(self_learning, "collect_sira_knowledge", return_value={"status": "skipped"}):
        result = self_learning.run(limit=1, dry_run=True)
    assert result["would_ingest"] == 1
    assert result["ingested"] == 0
    assert not self_learning.STATE_FILE.exists() or not self_learning.STATE_FILE.read_text(encoding="utf-8").strip()
