import importlib.util
import sys
from pathlib import Path

_APP_DIR = Path(__file__).parents[2] / "apps" / "news-intelligence"
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

_spec = importlib.util.spec_from_file_location("morning_report", _APP_DIR / "morning_report.py")
morning_report = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(morning_report)


def test_impact_channel_maps_energy_keywords():
    article = {"title": "Oil prices jump after OPEC decision", "summary": ""}
    assert morning_report.impact_channel(article) == "الطاقة والوقود المستورد"


def test_impact_channel_arabic_keyword():
    article = {"title": "ارتفاع أسعار القمح عالميًا", "summary": ""}
    assert morning_report.impact_channel(article) == "الغذاء والسلع المستوردة"


def test_impact_channel_returns_none_without_keywords():
    article = {"title": "Unrelated sports headline", "summary": ""}
    assert morning_report.impact_channel(article) is None


def test_format_article_adds_impact_for_global_category():
    article = {
        "title": "Fed raises rates",
        "source": "Reuters",
        "published_at": "2026-11-18",
        "category": "global_impact_egypt",
        "summary": "",
        "url": "https://example.com",
    }
    line = morning_report.format_article(article)
    assert "قناة تأثير محتمل على مصر" in line
    assert "استنتاج تقريبي" in line


def test_format_article_plain_for_local_category():
    article = {"title": "خبر محلي", "source": "أخبار", "category": "egypt_economy"}
    assert "قناة تأثير" not in morning_report.format_article(article)


def test_summary_prompt_requires_confidence_label():
    prompt = morning_report.build_local_summary_prompt(
        [{"title": "ت", "summary": "س", "category": "egypt_economy"}]
    )
    assert "ورد في عنوان منشور – لم يتم التحقق" in prompt
    assert "استنتاج أولي – يحتاج تحقق" in prompt


def test_build_report_contains_services_and_summary_sections():
    report = morning_report.build_report(
        weather=None,
        articles=[],
        summary="نقطة تجريبية",
        model="test",
        source_errors=[],
        service_rows=[("منسق BIXO (8034)", "سليم (ok)"), ("بوت BIXO", "active")],
    )
    assert "موجز DIVA الصباحي" in report
    assert "6) ملخص وتحليل محلي" in report
    assert "قناة مراجعة BIXO" in report
    assert "نقطة تجريبية" in report


def test_format_services_section_flags_failures():
    lines = morning_report.format_services_section([("منسق BIXO (8034)", "غير متاح (URLError)")])
    assert any("بحاجة لمراجعة" in line for line in lines)
