from apps.sira import report
from apps.sira.config import SiraSettings


def test_claim_notification_is_one_claim_with_three_independent_choices(monkeypatch):
    captured = {}

    def fake_post(url, payload, **kwargs):
        captured["url"] = url
        captured["payload"] = payload
        return {"ok": True}

    monkeypatch.setattr(report, "_post_json", fake_post)
    settings = SiraSettings(review_telegram_bot_token="test-token", review_telegram_chat_id="123")
    report.send_claim_review_telegram(
        settings, 42, "ادعاء مستقل للمراجعة",
        [{"publisher": "المصدر الأول", "title": "عنوان الخبر", "url": "https://example.com/a"},
         {"publisher": "المصدر الثاني", "title": "تأكيد مستقل", "url": "https://example.org/b"}],
    )
    payload = captured["payload"]
    assert payload["chat_id"] == 123
    assert "ادعاء مستقل للمراجعة" in payload["text"]
    assert "https://example.com/a" in payload["text"]
    assert "https://example.org/b" in payload["text"]
    buttons = [row[0] for row in payload["reply_markup"]["inline_keyboard"]]
    assert [b["callback_data"] for b in buttons] == [
        "sira:42:confirmed", "sira:42:unverified", "sira:42:plausible"
    ]
