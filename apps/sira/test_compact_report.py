from apps.sira.cli import compact_daily_report


def test_compact_daily_report_keeps_key_indicators_and_tanta_weather():
    report = """تقرير SIRA الصباحي — الجمعة 20/11/2026
روايات مجمّعة: 10 (متقاطع 2، مبدئي 3، ادعاء 5) | أخبار حديثة: 12 | نموذج الصياغة: model-x
أهم ما يستحق انتباهك الآن
• [متقاطع] خبر مهم [1]
• [ادعاء] خبر آخر [2]
مصر: الاقتصاد والأسواق
• [مبدئي] مؤشر اقتصادي [3]
أخبار عالمية ذات أثر على مصر
• [ادعاء] تطور عالمي [4]
التكنولوجيا والذكاء الاصطناعي
• [متقاطع] تطور تقني [5]
مؤشرات وأرقام (الأسعار والطقس)
• سعر الدولار مقابل الجنيه: 53.8 (آخر تحديث اليوم)
• برنت 89 USD
• الذهب 3575 USD
• طقس القاهرة: 29°م، طنطا: 30°م، الإسكندرية: 26°م، احتمال المطر 0%
ماذا نراقب اليوم
• قرار منتظر
━━━━ المراجع ━━━━
[1] (متقاطع) Reuters — reuters.com
https://reuters.com/story/one
[2] (ادعاء) Publisher — example.com
https://example.com/story/two
[3] (مبدئي) Official — gov.eg
https://gov.eg/story/three
[4] (ادعاء) News — news.com
https://news.com/story/four
[5] (متقاطع) Tech — tech.com
https://tech.com/story/five
"""
    compact = compact_daily_report(report)
    assert "التحقق: 2 متقاطع | 3 مبدئي | 5 ادعاء يحتاج تحقق" in compact
    assert "الطقس في طنطا: 30°م" in compact
    assert "سعر الدولار مقابل الجنيه" in compact
    assert "برنت 89 USD" in compact
    assert "الذهب 3575 USD" in compact
    assert "https://reuters.com/story/one" not in compact
    assert "المصدر:" not in compact
    assert "model-x" not in compact
    assert "https://example.com/story/two" not in compact
    assert "قرار منتظر" in compact


def test_compact_report_warns_when_all_news_are_unreviewed_and_stays_short():
    report = """تقرير SIRA الصباحي — اليوم
روايات مجمّعة: 39 (متقاطع 0، مبدئي 0، ادعاء 39) | أخبار حديثة: 120 | أوراق بحثية: 20
أهم ما يستحق انتباهك الآن
• [ادعاء] خبر أول [1]
• [ادعاء] خبر ثان [2]
مصر: الاقتصاد والأسواق
• [ادعاء] خبر مصر [3]
أخبار عالمية ذات أثر على مصر
• [ادعاء] خبر عالمي [4]
التكنولوجيا والذكاء الاصطناعي
• [ادعاء] خبر تقني [5]
مؤشرات وأرقام (الأسعار والطقس)
• سعر الدولار مقابل الجنيه ≈ 53.8
• طقس طنطا: 30°م، احتمال مطر 0%
ماذا نراقب اليوم
• متابعة القرار
━━━━ المراجع ━━━━
[1] (ادعاء) Publisher — example.com
https://example.com/1
"""
    compact = compact_daily_report(report)
    assert "تعامل معها كإشارات للمتابعة" in compact
    assert "الطقس في طنطا: 30°م" in compact
    assert len(compact) < 2500
    assert "أخبار حديثة: 120" not in compact
