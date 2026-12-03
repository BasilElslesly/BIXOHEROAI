"""Unit tests for the BIXO learning queue and self-learning engine core."""

import json

import pytest

from app import learning_tools


@pytest.fixture
def queue_file(tmp_path, monkeypatch):
    queue = tmp_path / "queue.jsonl"
    monkeypatch.setattr(learning_tools, "QUEUE_FILE", queue)
    monkeypatch.setattr(learning_tools, "queue_file_path", lambda: queue)
    return queue


def test_topic_normalization_accepts_arabic_and_english_aliases(queue_file):
    assert learning_tools.normalize_topic("تعلم الالة") == "machine_learning"
    assert learning_tools.normalize_topic("الذكاء الاصطناعي") == "ai"
    assert learning_tools.normalize_topic("Trading") == "trading"
    assert learning_tools.normalize_topic("sales") == "sales"
    with pytest.raises(ValueError):
        learning_tools.normalize_topic("طبخ")


def test_append_creates_pending_item_and_readback(queue_file):
    result = learning_tools.append_learning_item("تسويق", "فهم قمع التحويل")
    assert "التسويق" in result
    items = learning_tools.read_pending_items()
    assert len(items) == 1
    assert items[0]["topic"] == "marketing"
    assert items[0]["status"] == "pending"
    assert "قمع" in items[0]["note"]


def test_mark_items_processed_persists_state(queue_file):
    learning_tools.append_learning_item("ai", "مفهوم الوكلاء")
    items = learning_tools.read_pending_items()
    key = json.dumps(
        {"requested_at": items[0]["requested_at"], "topic": items[0]["topic"], "note": items[0]["note"]},
        sort_keys=True,
    )
    kept = learning_tools.mark_items_processed({key})
    assert learning_tools.read_pending_items() == []
    assert kept == 1
    final = [json.loads(line) for line in queue_file.read_text(encoding="utf-8").splitlines()]
    assert final[0]["status"] == "processed"


def test_queue_note_length_is_bounded(queue_file):
    learning_tools.append_learning_item("ai", "x" * 5000)
    items = learning_tools.read_pending_items()
    assert len(items[0]["note"]) <= 500


def test_learning_topics_config_is_complete():
    topics = json.loads(
        (__import__("pathlib").Path(__file__).parents[2] / "apps/learning/topics.json").read_text(encoding="utf-8")
    )
    keys = {t["key"] for t in topics["topics"]}
    assert keys == set(learning_tools.ALLOWED_TOPICS)
    for topic in topics["topics"]:
        assert topic["articles"], f"topic {topic['key']} has no articles"
        for article in topic["articles"]:
            assert article["lang"] in {"ar", "en"}
            assert article["title"].strip()


@pytest.mark.asyncio
async def test_learning_queue_is_written_to_shared_memory_once(monkeypatch, queue_file):
    from app.config import Settings

    captured = []

    async def fake_save(settings, user_id, memory_type, title, content, metadata):
        captured.append((user_id, memory_type, content, metadata))
        return 901

    class FakeAgent:
        def tool_plain(self, **kwargs):
            def register(fn):
                self.learning_tool = fn
                return fn
            return register

    monkeypatch.setattr(learning_tools, "save_memory", fake_save)
    agent = FakeAgent()
    learning_tools.register_learning_tools(agent, Settings())

    first = await agent.learning_tool("ai", "دراسة ذاكرة الوكلاء")
    second = await agent.learning_tool("ai", "دراسة ذاكرة الوكلاء")

    assert "أضفت" in first
    assert "موجود بالفعل" in second
    assert len(learning_tools.read_pending_items()) == 1
    assert len(captured) == 2
    assert all(row[0] == "basil" and row[1] == "learning" for row in captured)
    assert captured[0][3]["source_id"] == captured[1][3]["source_id"]


def test_initial_learning_curriculum_routes_to_specialist_agents():
    assert learning_tools.TOPIC_AGENT_MAP == {
        "ai": "sira", "machine_learning": "sira", "programming": "bixo",
        "automation": "bixo", "marketing": "niro", "sales": "niro",
        "accounting": "fino", "trading": "tiro",
    }
    assert "accounting" in learning_tools.ALLOWED_TOPICS
    assert learning_tools.TOPIC_LEARNING_OBJECTIVES["accounting"]
