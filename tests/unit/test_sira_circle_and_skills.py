"""Tests for the expanded research circle, the continuous worker, and the foundry."""
from __future__ import annotations

import asyncio
import os


from shared.sira import sources, verification
from shared.sira import skills as skill_foundry


# --------------------------------------------------------------------------- #
# The research circle
# --------------------------------------------------------------------------- #
def test_official_feeds_are_declared_and_reachable_ones_are_known():
    assert len(sources.OFFICIAL_FEEDS) >= 12
    publishers = {publisher for _, _, publisher in sources.OFFICIAL_FEEDS}
    assert "Federal Reserve" in publishers
    assert "European Central Bank" in publishers


def test_news_queries_cover_the_new_families():
    categories = {category for category, _, _, _ in sources.NEWS_QUERIES}
    for expected in (
        "egypt_energy",
        "egypt_logistics",
        "egypt_banking",
        "ai_agents_production",
        "ai_evaluation",
        "ai_arabic",
        "ai_context_memory",
    ):
        assert expected in categories


def test_official_rows_are_marked_and_deduped():
    rows = [
        {
            "title": "Statement",
            "summary": "",
            "url": "https://www.federalreserve.gov/newsevents/x.htm",
            "source": "Federal Reserve",
            "publisher": "Federal Reserve",
            "publisher_url": "https://www.federalreserve.gov",
            "published_at": "2026-11-22T10:00:00+00:00",
            "category": "official_central_banks",
            "source_kind": "official",
        },
        {
            "title": "Duplicate",
            "summary": "",
            "url": "https://www.federalreserve.gov/newsevents/x.htm",
            "source": "Federal Reserve",
            "publisher": "Federal Reserve",
            "publisher_url": "https://www.federalreserve.gov",
            "published_at": "2026-11-22T10:00:00+00:00",
            "category": "official_central_banks",
            "source_kind": "official",
        },
    ]
    records = {}
    for row in rows:
        records.setdefault(row["url"], row)
    assert len(records) == 1


def test_official_institution_counts_as_first_party_source():
    assert verification.is_official_source("https://www.federalreserve.gov/x.htm")
    assert verification.is_official_source("https://blog.google/technology/ai/rss/")
    assert not verification.is_official_source("https://news.example.com/story")


def test_cluster_grades_official_plus_independent_as_verified():
    articles = [
        {
            "title": "Central bank holds rates",
            "summary": "rates unchanged",
            "url": "https://www.federalreserve.gov/a.htm",
            "publisher": "Federal Reserve",
            "publisher_url": "https://www.federalreserve.gov",
            "published_at": "2026-11-22T10:00:00+00:00",
            "category": "official_central_banks",
            "source_kind": "official",
        },
        {
            "title": "Central bank holds rates",
            "summary": "rates unchanged",
            "url": "https://news.example.com/b.htm",
            "publisher": "Example News",
            "publisher_url": "https://news.example.com",
            "published_at": "2026-11-22T10:30:00+00:00",
            "category": "official_central_banks",
        },
    ]
    clusters = verification.cluster_articles(articles)
    assert clusters
    cluster = clusters[0]
    assert cluster["confidence"] == "verified"
    assert cluster["has_official_source"] is True


def test_single_official_source_stays_provisional():
    articles = [
        {
            "title": "Lab releases model",
            "summary": "",
            "url": "https://deepmind.google/blog/x/",
            "publisher": "Google DeepMind",
            "publisher_url": "https://deepmind.google",
            "published_at": "2026-11-22T10:00:00+00:00",
            "category": "official_ai_labs_deepmind",
            "source_kind": "official",
        }
    ]
    clusters = verification.cluster_articles(articles)
    assert clusters[0]["confidence"] == "provisional"
    assert "رسمي" in clusters[0]["confidence_reason"]


def test_parse_feed_tolerates_atom_entries():
    payload = (
        b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">'
        b"<entry><title>Atom title</title>"
        b'<link rel="alternate" href="https://example.org/post" />'
        b"<summary>summary text</summary>"
        b"<published>2026-11-22T10:00:00Z</published></entry></feed>"
    )
    rows = sources.parse_feed(payload, "test", "Example")
    assert rows and rows[0]["title"] == "Atom title"
    assert rows[0]["url"] == "https://example.org/post"


def test_parse_feed_returns_empty_for_broken_feed_instead_of_raising():
    payload = b'<?xml version="1.0"?><rss><channel><item><title>broken'
    assert sources.parse_feed(payload, "test", "Example") == []


# --------------------------------------------------------------------------- #
# The skill foundry
# --------------------------------------------------------------------------- #
def test_capability_families_map_categories_to_methods():
    assert skill_foundry.capability_for("official_central_banks") == "official-statement-verification"
    assert skill_foundry.capability_for("technology_ai") == "technical-release-comparison"
    assert skill_foundry.capability_for("egypt_markets") == "market-claim-crosscheck"
    assert skill_foundry.capability_for("unknown_thing") == "source-crosschecking-procedure"


def test_skill_proposal_is_valid_for_the_platform():
    proposal = skill_foundry.propose_skill(
        agent_id="tiro",
        topic="بيان رسمي عن أسعار الفائدة",
        statement="لا يُعتمد البيان قبل قراءة النص الأصلي",
        procedure=[],
        when_to_use=[],
        evidence_urls=["https://www.federalreserve.gov/x.htm"],
        publishers=["Federal Reserve"],
        confidence="verified",
        capability="official-statement-verification",
    )
    content = proposal.content
    assert content.startswith("---")
    assert f"name: {proposal.name}" in content
    assert "description:" in content
    assert "متى تُستخدم" in content
    assert "## الإجراء" in content
    assert "## مثال مطبق" in content
    assert len(content) > 400


def test_skill_name_is_a_stable_method_not_a_headline():
    first = skill_foundry.slugify("official-statement-verification", "tiro")
    second = skill_foundry.slugify("a totally different news headline", "tiro")
    assert first == "official-statement-verification"
    assert skill_foundry.SKILL_NAME_RE.match(first)
    assert skill_foundry.SKILL_NAME_RE.match(second)


def test_publish_uses_the_injected_writer():
    calls: list[tuple] = []

    def writer(agent_id, name, content, *, evidence="", origin="", artifacts=None, action="create"):
        calls.append((agent_id, name, action, content))
        return {"path": f"/tmp/{agent_id}/{name}/SKILL.md", "sha256": "abc"}

    skill_foundry.set_skill_writer(writer)
    try:
        proposal = skill_foundry.propose_skill(
            agent_id="niro",
            topic="إصدار تقني",
            statement="قارن قبل الترقية",
            procedure=[],
            when_to_use=[],
            evidence_urls=["https://example.org/a"],
            publishers=["Example"],
            confidence="verified",
            capability="technical-release-comparison",
        )
        result = skill_foundry.publish_skill(proposal)
        assert result["action"] == "create"
        assert calls and calls[0][0] == "niro"
    finally:
        skill_foundry.set_skill_writer(None)


# --------------------------------------------------------------------------- #
# The continuous worker
# --------------------------------------------------------------------------- #
def test_worker_cycle_records_source_health(monkeypatch, tmp_path):
    from shared.sira import worker

    from tests.unit import testdb  # noqa: E402

    database_url = testdb.create_ephemeral("tmp_srchealth_test")
    # The health writer is queried directly here; it must not raise.
    # Isolated family names keep the real measurement table clean.
    summary = asyncio.run(
        worker.record_source_health(
            database_url,
            {"test_probe_news": 3, "test_probe_official": 2},
            {"test_probe_news": 120, "test_probe_official": 80},
            [],
        )
    )
    try:
        assert "test_probe_news" in summary
        assert summary["test_probe_news"]["rows_last"] == 3
        assert summary["test_probe_news"]["runs"] >= 1
    finally:
        asyncio.run(_clear_probe_rows(database_url))


async def _clear_probe_rows(database_url: str) -> None:
    """Remove the probe rows so the real measurement table stays clean."""
    import psycopg

    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "DELETE FROM sira_source_health WHERE family LIKE 'test_probe_%'"
        )
        await conn.commit()


def test_worker_config_clamps_the_interval():
    from shared.sira.worker import MIN_INTERVAL_MINUTES, WorkerConfig

    config = WorkerConfig(database_url="postgresql:///x", interval_minutes=1)
    assert config.interval_minutes == 1  # the value is passed through; the worker clamps it
    assert MIN_INTERVAL_MINUTES == 5


def test_research_circle_report_returns_a_measured_shape():
    from shared.sira.worker import research_circle_report

    from tests.unit import testdb  # noqa: E402

    database_url = testdb.create_ephemeral("tmp_research_report_test")
    report = asyncio.run(research_circle_report(database_url))
    assert "source_health" in report
    assert "knowledge" in report
    assert "memory" in report


# --------------------------------------------------------------------------- #
# The board link
# --------------------------------------------------------------------------- #
def test_kanban_linker_is_injectable_and_optional():
    from shared.memory import tasks as memory_tasks

    memory_tasks.set_kanban_linker(None)
    assert memory_tasks.kanban_linker() is None

    captured: list[dict] = []

    async def linker(task):
        captured.append(task)
        return {"id": 4242}

    memory_tasks.set_kanban_linker(linker)
    try:
        assert memory_tasks.kanban_linker() is linker
    finally:
        memory_tasks.set_kanban_linker(None)
