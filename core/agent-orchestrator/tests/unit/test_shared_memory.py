import pytest

from app.config import Settings
from app.graph import load_memory


@pytest.mark.asyncio
async def test_all_owner_agents_read_the_single_basil_memory_namespace(monkeypatch):
    captured = []

    async def fake_search(settings, user_id, query, limit, memory_types):
        captured.append((user_id, memory_types))
        return []

    monkeypatch.setattr("app.graph.search_memories", fake_search)
    for agent in ("basillio", "bixo", "diva", "niro", "tiro", "sira", "wavica"):
        await load_memory(Settings(), "basil", f"shared context for {agent}", assistant=agent)

    assert [item[0] for item in captured] == ["basil"] * 7
    for _user_id, memory_types in captured:
        assert "conversation" in memory_types
        assert "learning" in memory_types
        assert "knowledge" in memory_types


@pytest.mark.asyncio
async def test_secondary_diva_account_is_isolated_from_owner_memory(monkeypatch):
    captured = []

    async def fake_search(settings, user_id, query, limit, memory_types):
        captured.append((user_id, memory_types))
        return []

    monkeypatch.setattr("app.graph.search_memories", fake_search)
    await load_memory(Settings(), "diva:0123456789abcdef0123456789abcdef", "content brief", assistant="diva")

    assert len(captured) == 1
    assert captured[0][0].startswith("diva:")
    assert "conversation" in captured[0][1]
    assert "learning" in captured[0][1]


@pytest.mark.asyncio
async def test_owner_side_diva_persona_reads_the_shared_owner_memory(monkeypatch):
    captured = []

    async def fake_search(settings, user_id, query, limit, memory_types):
        captured.append(user_id)
        return []

    monkeypatch.setattr("app.graph.search_memories", fake_search)
    await load_memory(Settings(), "basil", "owner content brief", assistant="diva")
    assert captured == ["basil"]


@pytest.mark.asyncio
async def test_every_completed_turn_is_persisted_with_model_and_agent_provenance(monkeypatch):
    import app.graph as graph_module

    captured = {}

    async def fake_save(settings, user_id, memory_type, title, content, metadata):
        captured.update(
            user_id=user_id, memory_type=memory_type, title=title,
            content=content, metadata=metadata,
        )
        return 777

    monkeypatch.setattr(graph_module, "save_memory", fake_save)
    memory_id = await graph_module.persist_memory_background(
        Settings(), "basil", "trading", "bixo", "short user prompt", "short answer",
        provider="deepseek:deepseek-chat", agent_id="tiro", thread_id="thread-123",
    )

    assert memory_id == 777
    assert captured["user_id"] == "basil"
    assert captured["memory_type"] == "conversation"
    assert captured["metadata"]["model_provider"] == "deepseek:deepseek-chat"
    assert captured["metadata"]["runtime"] == "cloud"
    assert captured["metadata"]["source_agent"] == "tiro"
    assert captured["metadata"]["thread_id"] == "thread-123"


@pytest.mark.asyncio
async def test_embedding_batch_uses_one_ollama_request(monkeypatch):
    import app.memory as memory_module

    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"embeddings": [[0.1] * 1024, [0.2] * 1024]}

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, json):
            captured["url"] = url
            captured["payload"] = json
            return FakeResponse()

    monkeypatch.setattr(memory_module.httpx, "AsyncClient", lambda **kwargs: FakeClient())
    vectors = await memory_module.embed_texts(Settings(), ["first text", "second text"])

    assert len(vectors) == 2
    assert all(len(vector) == 1024 for vector in vectors)
    assert captured["payload"]["model"] == "qwen3-embedding:0.6b"
    assert captured["payload"]["input"] == ["first text", "second text"]
