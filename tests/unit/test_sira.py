"""اختبارات وحدة SIRA: التحقق المتقاطع، التحليل، صياغة التقرير، والمعرفة."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apps.sira import analysis, knowledge, report, verification  # noqa: E402
from shared.sira import health  # noqa: E402


def _article(
    title: str,
    publisher: str,
    url: str,
    category: str = "egypt_economy",
    published: str = "2026-11-18T08:00:00+00:00",
    summary: str = "",
    publisher_url: str = "",
) -> dict:
    return {
        "title": title,
        "summary": summary,
        "url": url,
        "source": publisher,
        "publisher_url": publisher_url or f"https://{publisher.split()[0].lower()}.example/",
        "published_at": published,
        "category": category,
    }


def test_sira_uses_diva_for_daily_and_bixo_for_verification(monkeypatch):
    """الموجز اليومي على DIVA وتقرير التحقق/التعلم على BIXO."""
    from apps.sira.config import load_settings

    monkeypatch.setenv("DIVA_TELEGRAM_BOT_TOKEN", "diva-token")
    monkeypatch.setenv("DIVA_OWNER_TELEGRAM_ID", "111")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bixo-token")
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_ID", "222")

    settings = load_settings(())
    assert settings.telegram_bot_token == "diva-token"
    assert settings.telegram_chat_id == "111"
    assert settings.review_telegram_bot_token == "bixo-token"
    assert settings.review_telegram_chat_id == "222"


def test_sira_daily_does_not_fall_back_to_bixo(monkeypatch):
    """غياب DIVA يمنع إرسال الموجز اليومي؛ لا يخلط القناتين."""
    from apps.sira.config import load_settings

    monkeypatch.delenv("SIRA_TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("DIVA_TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bixo-token")
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_ID", "222")

    settings = load_settings(())
    assert settings.telegram_bot_token == ""
    assert settings.telegram_chat_id == ""
    assert settings.review_telegram_bot_token == "bixo-token"
    assert settings.review_telegram_chat_id == "222"


def test_sira_verification_report_uses_bixo_bot(monkeypatch):
    from apps.sira import report
    from apps.sira.config import SiraSettings

    calls = []
    monkeypatch.setattr(report, "_post_json", lambda url, payload, **kwargs: calls.append((url, payload)) or {"ok": True})
    settings = SiraSettings(
        telegram_bot_token="diva-token",
        telegram_chat_id="111",
        review_telegram_bot_token="bixo-token",
        review_telegram_chat_id="222",
    )
    report.send_review_telegram(settings, "تقرير تحقق")
    assert len(calls) == 1
    assert "bixo-token" in calls[0][0]
    assert calls[0][1]["chat_id"] == 222


class TestVerification:
    def test_same_event_from_two_publishers_is_verified(self):
        clusters = verification.cluster_articles([
            _article(
                "Egypt central bank keeps interest rates at 21.25% amid cooling inflation",
                "Reuters",
                "https://reuters.com/a",
            ),
            _article(
                "Egypt central bank keeps interest rates at 21.25 percent as inflation cools",
                "Ahram Online",
                "https://english.ahram.org.eg/b",
            ),
        ])
        assert len(clusters) == 1
        assert clusters[0]["confidence"] == "verified"
        assert len(clusters[0]["independent_publishers"]) == 2

    def test_single_source_stays_unreviewed(self):
        clusters = verification.cluster_articles([
            _article("Exclusive plan for new refinery", "Unknown Blog", "https://blog.example/x"),
        ])
        assert clusters[0]["confidence"] == "unreviewed"
        assert "مصدر واحد" in clusters[0]["confidence_reason"]

    def test_primary_source_uses_publisher_url_not_google_news_redirect(self):
        """المصدر الأساسي يُكتشف من نطاق الناشر لا من رابط إعادة التوجيه."""
        clusters = verification.cluster_articles([
            _article(
                "Egypt central bank keeps interest rates at 21.25% amid cooling inflation",
                "Central Bank of Egypt",
                "https://news.google.com/rss/articles/one",
                publisher_url="https://www.cbe.org.eg",
            ),
            _article(
                "Egypt central bank keeps interest rates at 21.25 percent as inflation cools",
                "Reuters",
                "https://news.google.com/rss/articles/two",
                publisher_url="https://www.reuters.com",
            ),
        ])
        assert clusters[0]["has_primary_source"] is True
        # روايتان مختلفتان من ناشرين مستقلين = مصادر متقاطعة.
        assert clusters[0]["confidence"] == "verified"

    def test_single_primary_source_syndicated_is_provisional(self):
        """نشر واحد من مصدر أساسي انتشر بنسخة واحدة فقط = مبدئي لا مؤكد."""
        clusters = verification.cluster_articles([
            _article(
                "CBE keeps policy rate at 21.25 percent",
                "Central Bank of Egypt",
                "https://news.google.com/rss/articles/one",
                publisher_url="https://www.cbe.org.eg",
            ),
            _article(
                "CBE keeps policy rate at 21.25 percent",
                "Egyptian Gazette",
                "https://news.google.com/rss/articles/two",
                publisher_url="https://www.egyptian-gazette.example",
            ),
        ])
        assert clusters[0]["has_primary_source"] is True
        assert clusters[0]["confidence"] == "provisional"

    def test_social_platform_is_not_independent_publisher(self):
        clusters = verification.cluster_articles([
            _article(
                "Egypt announces new port project in Alexandria",
                "Reuters",
                "https://reuters.com/a",
            ),
            _article(
                "Egypt announces new port project in Alexandria today",
                "Facebook",
                "https://facebook.com/page",
                publisher_url="https://www.facebook.com/page",
            ),
        ])
        assert clusters[0]["confidence"] != "verified"

    def test_normalization_drops_stopwords_and_diacritics(self):
        assert verification.normalize_title("صنعتُ في مصر 🇪🇬") == verification.normalize_title("صنعت في مصر")
        assert "of" not in verification.normalize_title("bank of egypt").split()

    def test_is_recent_filters_old_items(self):
        from datetime import UTC, datetime, timedelta

        now = datetime.now(UTC)
        old = _article(
            "Old news",
            "Reuters",
            "https://reuters.com/old",
            published=(now - timedelta(days=3)).isoformat(),
        )
        new = _article("New news", "Reuters", "https://reuters.com/new", published=now.isoformat())
        assert verification.is_recent(old) is False
        assert verification.is_recent(new) is True

    def test_market_consistency_links_numbers_to_market_data(self):
        clusters = verification.cluster_articles([
            _article(
                "Egypt announces 2.3 billion dollar loan tranches",
                "Reuters",
                "https://reuters.com/a",
            ),
        ])
        findings = verification.market_consistency(clusters, {
            "fx": {"usd_egp": 53.7},
            "symbols": {"gold": {"price": 3400.0, "currency": "USD"}},
        })
        assert findings
        assert "53.7" in str(findings)


class TestAnalysis:
    def test_top_entities_counts_repeated_names(self):
        entities = dict(analysis.top_entities([
            "Egypt signs agreement with the Egyptian Central Bank",
            "The Egyptian Central Bank publishes a report",
        ]))
        assert entities.get("egyptian", 0) >= 2
        assert entities.get("bank", 0) >= 2

    def test_prioritize_prefers_egypt_related_clusters(self):
        clusters = [
            {
                "title": "Global football final in Europe",
                "categories": ["global_impact"],
                "articles_count": 3,
                "confidence": "unreviewed",
                "summaries": [],
                "published_at": "2026-11-18T08:00:00+00:00",
            },
            {
                "title": "Egyptian Central Bank raises key interest rate decision",
                "categories": ["egypt_economy"],
                "articles_count": 2,
                "confidence": "verified",
                "summaries": [],
                "published_at": "2026-11-18T07:00:00+00:00",
            },
        ]
        ranked = analysis.prioritize(clusters)
        assert "Egyptian" in ranked[0]["title"]

    def test_compare_with_baseline_flags_unusual_spike(self):
        signals = analysis.compare_with_baseline({"اقتصاد مصر": 10}, {"اقتصاد مصر": 2})
        assert signals
        assert signals[0]["ratio"] >= 2.0

    def test_confidence_distribution_counts_levels(self):
        clusters = [
            {"confidence": "verified", "categories": ["egypt_economy"], "title": "a", "summaries": []},
            {"confidence": "unreviewed", "categories": ["egypt_economy"], "title": "b", "summaries": []},
        ]
        distribution = analysis.confidence_distribution(clusters)
        assert distribution["verified"] == 1
        assert distribution["unreviewed"] == 1


class TestReport:
    def test_render_for_telegram_converts_headers_and_bullets(self):
        rendered = report.render_for_telegram("## 1) عنوان\n- عنصر **مهم**")
        assert "عنصر مهم" in rendered
        assert "##" not in rendered

    def test_validate_report_flags_missing_confidence_labels(self):
        long_text = "نص طويل " * 40
        problems = report.validate_report(long_text)
        assert any("التحقق" in problem for problem in problems)

    def test_validate_report_accepts_well_formed_report(self):
        text = (
            "تقرير SIRA الصباحي\n\n"
            "متقاطع (ناشران مستقلان — ليس إثباتًا رسميًا) خبر مهم عن الاقتصاد المصري\n"
            "ادعاء (مصدر واحد — يحتاج تحقق) ادعاء يحتاج مراجعة\n"
            "مبدئي (مصدر أساسي واحد) معلومة أولية عن السوق\n"
            + "تفاصيل إضافية عن التقرير " * 20
        )
        assert report.validate_report(text) == []

    def test_bixo_review_digest_contains_unverified_claims_and_source_errors(self):
        clusters = [
            {
                "title": "قرار اقتصادي يحتاج تحقق",
                "confidence": "unreviewed",
                "publishers": ["ناشر واحد"],
                "has_primary_source": False,
                "primary_url": "https://example.com/news",
            },
        ]
        digest = report.build_review_digest(clusters, ["egypt_policy: URLError"])
        # the digest header wording changed when the claim cards were added
        assert "مراجعة" in digest
        assert "قرار اقتصادي يحتاج تحقق" in digest
        assert "egypt_policy: URLError" in digest

    def test_build_references_contains_publisher_and_link(self):
        clusters = [
            {
                "title": "عنوان",
                "confidence": "verified",
                "publishers": ["Reuters"],
                "primary_url": "https://news.google.com/rss/articles/abc",
            }
        ]
        references = report.build_references(clusters)
        assert references and "Reuters" in references[0]

    def test_finalize_report_fills_missing_sections(self):
        text = "تقرير SIRA الصباحي —\n\n## 1) أهم ما يستحق انتباهك الآن\n• شيء [1]"
        finalized = report.finalize_report(
            text,
            {"market": {}, "weather": {}, "confidence_distribution": {}},
            [],
            "test-model",
            ["[1] Reuters — https://example.com"],
        )
        assert "مؤشرات وأرقام" in finalized
        assert "حدود هذا التقرير" in finalized

    def test_arabic_date_header_uses_cairo_time(self):
        header = report.arabic_date_header()
        assert "بتوقيت القاهرة" in header
        assert any(day in header for day in ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"))


class TestKnowledgeHelpers:
    def test_knowledge_key_is_stable_and_case_insensitive(self):
        assert knowledge.knowledge_key("Egypt Rate") == knowledge.knowledge_key("  egypt rate ")
        assert knowledge.knowledge_key("a") != knowledge.knowledge_key("b")

    def test_confidence_vocabulary_is_explicit(self):
        assert knowledge.CONFIDENT_VERIFIED == "verified"
        assert knowledge.CONFIDENT_UNREVIEWED == "unreviewed"


@pytest.mark.parametrize("module", [verification, analysis, report, knowledge])
def test_modules_do_not_embed_secrets(module):
    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "sk-" not in source
    assert "AIza" not in source


@pytest.mark.asyncio
async def test_sira_writes_to_canonical_basil_memory(monkeypatch):
    from shared.sira import knowledge as shared_knowledge
    import app.memory as memory_module

    captured = {}

    async def fake_save(settings, user_id, memory_type, title, content, metadata):
        captured.update(user_id=user_id, memory_type=memory_type, title=title, content=content, metadata=metadata)
        return 987

    monkeypatch.setattr(memory_module, "save_memory", fake_save)
    memory_id = await shared_knowledge.store_in_bixo_memory(
        "postgresql://test", title="SIRA finding", content="Verified research",
        source_label="SIRA test", confidence="provisional", source_id="sira:test:1",
    )

    assert memory_id == 987
    assert shared_knowledge.SIRA_USER_ID == "basil"
    assert captured["user_id"] == "basil"
    assert captured["memory_type"] == "knowledge"
    assert captured["metadata"]["source_agent"] == "sira"
    assert captured["metadata"]["governed_by"] == "basillio"


class TestPublisherDomains:
    def test_cluster_exposes_real_publisher_domains(self):
        articles = [
            _article(
                "سعر الدولار يرتفع في مصر",
                "Reuters",
                "https://news.google.com/rss/articles/a",
                published="2026-11-19T08:00:00+00:00",
                publisher_url="https://www.reuters.com/markets/",
            ),
            _article(
                "سعر الدولار يرتفع في مصر والسوق العام",
                "العربية",
                "https://news.google.com/rss/articles/b",
                published="2026-11-19T08:30:00+00:00",
                publisher_url="https://www.alarabiya.net/",
            ),
        ]
        clusters = verification.cluster_articles(articles)
        assert clusters
        domains = clusters[0].get("publisher_domains") or []
        assert "www.reuters.com" in domains
        assert "www.alarabiya.net" in domains

    def test_references_prefer_publisher_domain_over_google_redirect(self):
        clusters = [
            {
                "title": "عنوان",
                "confidence": "verified",
                "publishers": ["Reuters"],
                "primary_url": "https://news.google.com/rss/articles/abc",
                "publisher_domains": ["www.reuters.com"],
            }
        ]
        references = report.build_references(clusters)
        assert references[0].count("www.reuters.com") == 1
        assert "news.google.com" not in references[0].split("\n")[0]


class TestHealthModule:
    def test_format_services_lines_flags_only_real_failures(self):
        rows = [("منسّق الوكلاء (8034)", "سليم (ok)"), ("بوت BIXO", "active"), ("خدمة تقرير SIRA", "inactive")]
        lines = health.format_services_lines(rows)
        joined = "\n".join(lines)
        assert "بوت BIXO: active" in joined
        assert "محتاجة مراجعة" not in joined

    def test_format_services_lines_reports_failed_service(self):
        rows = [("خدمة تقرير SIRA", "failed")]
        joined = "\n".join(health.format_services_lines(rows))
        assert "بحاجة مراجعة" in joined

    def test_health_module_does_not_execute_mutating_commands(self):
        source = Path(health.__file__).read_text(encoding="utf-8")
        for forbidden in ("systemctl --user stop", "systemctl --user restart", "systemctl --user disable", "rm "):
            assert forbidden not in source


class TestSupersedeTrail:
    @pytest.mark.asyncio
    async def test_storing_same_topic_supersedes_old_finding(self, monkeypatch):
        from shared.sira import knowledge as shared_knowledge

        executed: list[str] = []

        class FakeCursor:
            async def execute(self, query, params=None):
                executed.append(query)
                return None

            async def fetchone(self):
                # فحص التكرار (SELECT) لا يجد سطرًا سابقًا؛ الإدراج يعيد 42.
                if executed and executed[-1].lstrip().upper().startswith("SELECT"):
                    return None
                return (42,)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        class FakeConn:
            def cursor(self):
                return FakeCursor()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def commit(self):
                return None

        class FakeAsyncConnection:
            @staticmethod
            async def connect(*args, **kwargs):
                return FakeConn()

        monkeypatch.setattr(shared_knowledge.psycopg, "AsyncConnection", FakeAsyncConnection)
        finding_id = await shared_knowledge.store_finding(
            "postgresql://test",
            statement="Bank central announces new bond",
            domain="egypt_economy",
            confidence="verified",
            evidence=["Reuters"],
            source_urls=["https://example.com"],
            publishers=["Reuters"],
            topic="bank central new bond",
        )
        assert finding_id == 42
        assert any("superseded" in query for query in executed)
        assert any("superseded_by" in query for query in executed)


    async def test_identical_finding_is_not_stored_twice(self, monkeypatch):
        """The same topic with the same wording must not create a second row."""
        from shared.sira import knowledge as shared_knowledge

        executed: list[str] = []

        class FakeCursor:
            async def execute(self, query, params=None):
                executed.append(query)
                return None

            async def fetchone(self):
                # يوجد سطر نشط بنفس الموضوع والنص: لا إدراج جديد.
                return (7,)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        class FakeConn:
            def cursor(self):
                return FakeCursor()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def commit(self):
                return None

        class FakeAsyncConnection:
            @staticmethod
            async def connect(*args, **kwargs):
                return FakeConn()

        monkeypatch.setattr(shared_knowledge.psycopg, "AsyncConnection", FakeAsyncConnection)
        finding_id = await shared_knowledge.store_finding(
            "postgresql://test",
            statement="Bank central announces new bond",
            domain="egypt_economy",
            confidence="verified",
            evidence=["Reuters"],
            source_urls=["https://example.com"],
            publishers=["Reuters"],
            topic="bank central new bond",
        )
        assert finding_id == 7
        assert not any("INSERT INTO sira_findings" in query for query in executed)


class TestReportDeterminism:
    def test_short_confidence_labels_are_normalized(self):
        text = "• [ادعاء (يحتاج تحقق)] خبر\n"
        normalized = report.normalize_labels_and_references(text)
        assert "[ادعاء (مصدر واحد — يحتاج تحقق)]" in normalized

    def test_inline_links_are_removed_from_body(self):
        text = "• خبر — [رابط](https://example.com/a)"
        cleaned = report.normalize_labels_and_references(text)
        assert "https://example.com/a" not in cleaned
        assert "خبر" in cleaned

    def test_grouped_reference_markers_are_split(self):
        text = "• خبر [6, 7] آخر"
        cleaned = report.normalize_labels_and_references(text)
        assert "[6] [7]" in cleaned

    def test_arxiv_items_are_labeled_as_primary_sources(self):
        text = "• [ادعاء (مصدر واحد — يحتاج تحقق)] بحث [https://arxiv.org/abs/2601.00001]"
        cleaned = report.normalize_labels_and_references(text)
        assert "[مبدئي (مصدر أساسي واحد)]" in cleaned

    def test_duplicate_bullets_are_removed(self):
        text = (
            "• [متقاطع] ارتفاع جديد لسعر الدولار في مصر اليوم — [1]\n"
            "• [متقاطع] سعر الدولار في مصر يشهد ارتفاعًا جديدًا اليوم — [1]\n"
            "• [متقاطع] قرار حكومي جديد — [2]\n"
        )
        cleaned = report._clean_bullets(text)
        assert cleaned.count("•") == 2

    def test_long_bullet_is_truncated_at_sentence_boundary(self):
        long_text = "• " + ("جملة طويلة جدًا مهم. " * 30)
        cleaned = report._clean_bullets(long_text)
        assert len(cleaned) < len(long_text)
        assert cleaned.rstrip().endswith("…")

    def test_references_follow_actual_citations(self):
        clusters = [
            {"title": "أ", "confidence": "verified", "publishers": ["A"], "primary_url": "https://a.example"},
            {"title": "ب", "confidence": "verified", "publishers": ["B"], "primary_url": "https://b.example"},
            {"title": "ج", "confidence": "verified", "publishers": ["C"], "primary_url": "https://c.example"},
        ]
        # كل الأقسام موجودة في النص، فلا يملأها التوليد الحتمي مراجع جديدة.
        body = (
            "تقرير SIRA الصباحي\n\n"
            + "\n".join(f"## {title}\n• خبر [2]" for title in report.SECTION_TITLES)
        )
        finalized = report.finalize_report(body, {"market": {}, "weather": {}, "confidence_distribution": {}}, clusters, "m")
        assert "[2]" in finalized
        assert "https://b.example" in finalized
        assert "https://a.example" not in finalized

    def test_thin_section_is_topped_up_deterministically(self):
        clusters = [
            {
                "title": "Microsoft launches an AI cyber defense center",
                "confidence": "verified",
                "publishers": ["Reuters"],
                "categories": ["technology_ai"],
                "articles_count": 2,
                "primary_url": "https://news.google.com/rss/articles/x",
                "summaries": [],
            },
            {
                "title": "Another AI security launch by CloudCo",
                "confidence": "unreviewed",
                "publishers": ["CloudCo"],
                "categories": ["technology_ai"],
                "articles_count": 1,
                "primary_url": "https://news.google.com/rss/articles/y",
                "summaries": [],
            },
        ]
        body = (
            "تقرير SIRA الصباحي\n\n"
            "## 1) أهم ما يستحق انتباهك الآن\n• أمر مهم [1]\n\n"
            "## 5) التكنولوجيا والذكاء الاصطناعي والأبحاث\n• عنصر واحد فقط\n"
        )
        finalized = report.finalize_report(
            body,
            {"market": {}, "weather": {}, "confidence_distribution": {}},
            clusters,
            "m",
        )
        tech_section = finalized.split("5) التكنولوجيا والذكاء الاصطناعي والأبحاث")[1]
        assert tech_section.count("•") >= 2

    def test_services_section_is_appended_from_live_checks(self):
        body = "تقرير SIRA الصباحي\n\n## 1) أهم ما يستحق انتباهك الآن\n• شيء [1]"
        finalized = report.finalize_report(
            body,
            {"market": {}, "weather": {}, "confidence_distribution": {}},
            [],
            "m",
        )
        assert "10) حالة النظام والخدمات" in finalized


class TestLearningProof:
    def test_learning_module_uses_real_queries_not_claims(self):
        from shared.sira import learning as learning_module

        source = Path(learning_module.__file__).read_text(encoding="utf-8")
        assert "sira_findings" in source
        assert "sira_sources" in source
        assert "bixo_memories" in source
        assert "superseded_by" in source

    def test_correction_trail_pairs_old_and_new_versions(self, monkeypatch):
        from shared.sira import learning as learning_module

        class FakeCursor:
            async def execute(self, query, params=None):
                return None

            async def fetchall(self):
                from datetime import UTC, datetime

                now = datetime.now(UTC)
                return [
                    (
                        "topic-key",
                        "النسخة القديمة",
                        now,
                        9,
                        "النسخة الأحدث",
                        now,
                        "verified",
                        ["Reuters"],
                    )
                ]

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        class FakeConn:
            def cursor(self):
                return FakeCursor()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        class FakeAsyncConnection:
            @staticmethod
            async def connect(*args, **kwargs):
                return FakeConn()

        monkeypatch.setattr(learning_module.psycopg, "AsyncConnection", FakeAsyncConnection)
        import asyncio

        trail = asyncio.run(learning_module.correction_trail("postgresql://test"))
        assert trail[0]["previous_statement"] == "النسخة القديمة"
        assert trail[0]["current_statement"] == "النسخة الأحدث"


class TestCarryOver:
    def test_carry_over_matches_previous_knowledge_by_topic_key(self):
        from shared.sira.knowledge import knowledge_key

        title = "Bank of Egypt keeps rates steady"
        remembered = [
            {
                "statement": title,
                "topic_key": knowledge_key(title),
                "observed_at": "2026-11-19T08:00:00+00:00",
                "confidence": "verified",
            }
        ]
        clusters = [{"title": title, "confidence": "verified", "publishers": ["Reuters"]}]
        carry = report.build_carry_over(remembered, clusters)
        assert carry
        assert carry[0]["status"] == "متابعة"

    def test_carry_over_is_empty_without_previous_knowledge(self):
        assert report.build_carry_over([], [{"title": "x", "confidence": "unreviewed"}]) == []


class TestLearningVisibility:
    def test_watch_lines_include_tracked_topics(self):
        analysis = {
            "learning": {
                "items": [
                    {
                        "title": "قرار حكومي جديد",
                        "status": "متابعة",
                        "previous_observed_at": "2026-11-19T08:00:00+00:00",
                    }
                ]
            },
            "market": {},
        }
        lines = report._watch_lines([], analysis)
        assert any("متابعة لما خزّنته SIRA سابقًا" in line for line in lines)

    def test_learning_section_reports_measured_carry_over(self):
        analysis = {
            "market": {},
            "weather": {},
            "confidence_distribution": {},
            "learning": {
                "remembered_total": 25,
                "carried_over": 16,
                "continued": 16,
                "changed": 0,
                "new_topics": 30,
                "items": [],
            },
        }
        body = "تقرير SIRA الصباحي\n\n## 1) أهم ما يستحق انتباهك الآن\n• شيء [1]"
        finalized = report.finalize_report(body, analysis, [], "m")
        assert "11) تعلّم SIRA" in finalized
        assert "16" in finalized
        assert "30" in finalized


class TestArabicNormalizationAndRetrieval:
    """تطبيع النص العربي يضمن أن الاستعلام يجد المعرفة المخزنة مهما اختلف التعريف."""

    def test_normalize_text_removes_definite_article(self):
        from shared.sira.knowledge import normalize_text

        assert normalize_text("الضريبة") == normalize_text("ضريبة")
        assert normalize_text("الفاتورة") == normalize_text("فاتورة")

    def test_normalize_text_unifies_arabic_letter_forms(self):
        from shared.sira.knowledge import normalize_text


    def test_normalize_text_keeps_meaningful_words(self):
        from shared.sira.knowledge import normalize_text

        assert "ال" not in normalize_text("الوفق").split()[0]
        assert normalize_text("IFRS 15") == "ifrs 15"

    def test_retrieval_probe_matches_arabic_summary(self):
        import asyncio

        from shared.sira import learning

        row = {
            "statement": "The general VAT rate in Egypt is 14% starting from fiscal year 2017/2018.",
            "metadata": {"arabic_summary": "نسبة الضريبة العامة 14% منذ 2017", "topic": "egypt_vat_rate"},
            "confidence": "provisional",
            "observed_at": "2026-11-20T00:00:00+00:00",
        }

        class _Loader:
            async def load_findings(self, *args, **kwargs):
                return [row]

        import shared.sira.knowledge as knowledge_mod

        original = knowledge_mod.load_findings
        knowledge_mod.load_findings = _Loader().load_findings
        try:
            result = asyncio.run(learning.retrieval_probe("postgresql:///x", "الضريبة"))
            assert result["hit_count"] == 1
            assert result["hits"][0]["topic"] == "egypt_vat_rate"
        finally:
            knowledge_mod.load_findings = original


class TestRagLearningStack:
    """طبقة التعلّم: تقطيع المستندات، ترتيب نتائج الاسترجاع، ومجموعة التعليم."""

    def test_chunk_text_respects_size_and_keeps_sentences(self):
        from shared.sira.rag import chunk_text

        text = "First sentence here. Second sentence follows. Third one ends the paragraph."
        chunks = chunk_text(text, max_chars=40, overlap=5)
        assert chunks
        assert all(len(chunk) <= 40 for chunk in chunks)
        assert "First sentence here." in chunks[0]

    def test_chunk_text_of_empty_text_is_empty(self):
        from shared.sira.rag import chunk_text

        assert chunk_text("   ") == []

    def test_content_terms_drop_stop_words(self):
        from shared.sira.rag import _content_terms

        terms = _content_terms("What is the best way to learn machine learning faster?")
        assert "learn" in terms
        assert "machine" in terms
        assert "what" not in terms
        assert "the" not in terms

    def test_content_terms_keep_arabic_content_words(self):
        from shared.sira.rag import _content_terms

        terms = _content_terms("ما هي أدوات التعلم الذكي؟")
        assert any("تعلم" in term for term in terms)

    def test_coverage_measures_matched_term_share(self):
        from shared.sira.rag import _coverage

        terms = ["colab", "learning", "browser"]
        assert _coverage(terms, "google colab learning in the browser", "") == 1.0
        assert 0 < _coverage(terms, "google colab only", "") < 1.0
        assert _coverage(terms, "nothing relevant", "") == 0.0

    def test_scope_weight_prefers_core_over_daily_brief(self):
        from shared.sira.rag import SCOPE_WEIGHTS

        assert SCOPE_WEIGHTS["core"] > SCOPE_WEIGHTS["daily_brief"]
        assert SCOPE_WEIGHTS["daily_brief"] > SCOPE_WEIGHTS["reference_tax"]

    def test_question_variants_cover_arabic_and_english(self):
        from shared.sira.corpus import _question_variants

        questions = _question_variants("egypt_vat_rate", "نسبة الضريبة العامة", "The VAT rate is 14%")
        assert len(questions) >= 3
        assert any("؟" in question for question in questions)
        assert any("VAT" in question or "egypt vat rate" in question for question in questions)


class TestDocumentFetchGuards:
    """أداة التعلّم مفتوحة لكل الوكلاء، فلا تُسمح بعناوين داخلية."""

    def test_private_and_local_addresses_are_rejected(self):
        from shared.sira.docfetch import DocumentFetchError, fetch_document

        for url in ("http://127.0.0.1:8034/health", "http://localhost:8000", "file:///etc/passwd"):
            with pytest.raises(DocumentFetchError):
                fetch_document(url)


class TestDeterministicReportSections:
    """when the model does not write a report, the sections are still filled from data."""

    def test_missing_section_is_filled_from_clusters_with_citations(self):
        clusters = [
            {
                "title": "خبر أول",
                "confidence": "verified",
                "publishers": ["A"],
                "primary_url": "https://a.example",
                "categories": ["egypt_economy"],
            }
        ]
        body = "تقرير SIRA الصباحي\n\n## 1) أهم ما يستحق انتباهك الآن\n• خبر [1]"
        finalized = report.finalize_report(
            body, {"market": {}, "weather": {}, "confidence_distribution": {}}, clusters, "m"
        )
        assert "2) مصر: الاقتصاد والأسواق" in finalized
        assert "https://a.example" in finalized

    def test_model_chat_reply_is_not_treated_as_a_report(self):
        assert report._looks_like_report("أنا نموذج لغوي كبير، تم تطويري بواسطة جوجل ديب مايند.") is False
        assert report._looks_like_report("هل لديك سؤال محدد تريد طرحه؟") is False
        body = "\n".join(f"## {title}\n• نقطة [1]" for title in report.SECTION_TITLES)
        assert report._looks_like_report(body) is True


def test_technology_research_collects_huggingface_and_github_metadata(monkeypatch):
    from shared.sira import sources

    def fake_json(url):
        if "api.github.com/search/repositories" in url:
            return {"items": [{"full_name": "owner/agent-demo", "html_url": "https://github.com/owner/agent-demo", "description": "Agent framework", "license": {"spdx_id": "MIT"}, "stargazers_count": 12, "updated_at": "2026-11-20T00:00:00Z"}]}
        repo_type = "spaces" if "/spaces?" in url else "datasets" if "/datasets?" in url else "models"
        return [{"id": f"owner/demo-{repo_type}", "tags": ["license:apache-2.0"], "downloads": 10, "likes": 2, "lastModified": "2026-11-20T00:00:00Z"}]

    monkeypatch.setattr(sources, "_fetch_json", fake_json)
    rows, errors = sources.collect_technology_repositories(limit_per_query=2)
    assert not errors
    assert any(row["source_kind"] == "github" for row in rows)
    assert any(row["source_kind"] == "huggingface" for row in rows)
    assert all(row["license"] != "" for row in rows)
    assert all(row["url"].startswith("https://") for row in rows)


def test_technology_rss_sources_are_official_and_cover_key_domains():
    from shared.sira import sources

    categories = {category for category, _, _ in sources.TECH_RSS_FEEDS}
    assert {"cybersecurity_advisories", "developer_platforms", "containers_devops", "cloud_native", "security_research", "ai_platforms"} <= categories
    assert all(url.startswith("https://") for _, url, _ in sources.TECH_RSS_FEEDS)


def test_technology_sources_cover_requested_engineering_domains():
    from shared.sira import sources

    categories = {category for category, _, _ in sources.TECH_SEARCHES}
    assert {"multi_agent", "rag", "automation", "programming_devops", "cybersecurity_appsec", "databases", "llmops_inference", "ai_research"} <= categories
    research_categories = {category for category, _ in sources.ARXIV_FEEDS}
    assert {"cybersecurity_research", "software_engineering_research", "distributed_systems_research", "robotics_research", "networking_research"} <= research_categories


class TestClaimNotificationPath:
    """The shared RAG layer owns the claim notice; it must not import apps."""

    def test_notify_is_skipped_when_no_review_channel(self, monkeypatch):
        import shared.sira.notify as notify_module
        from shared.sira.rag import _notify_document_claim

        monkeypatch.setattr(notify_module, "review_channel", lambda: ("", ""))
        sent = []
        monkeypatch.setattr(
            notify_module, "send_claim_review", lambda *a, **k: sent.append(a)
        )
        import asyncio

        asyncio.run(
            _notify_document_claim("postgresql:///unused", 1, "stmt", "title", "https://x", "pub")
        )
        assert sent == []

    def test_settings_module_is_shared_and_app_config_reexports_it(self):
        from apps.sira.config import SiraSettings as AppSettings
        from shared.sira.settings import SiraSettings as SharedSettings

        assert AppSettings is SharedSettings
