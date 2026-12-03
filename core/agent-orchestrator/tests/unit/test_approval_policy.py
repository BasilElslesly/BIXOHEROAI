import pytest

from app.graph import must_require_approval


@pytest.mark.parametrize(
    "message,domain,assistant,expected",
    [
        # DIVA has no external-action tools: self-delivery must not block creative work.
        ("اعملي صورة وابعت الملف", "content_design", "diva", False),
        ("اقرأي الصورة دي ووصفيها", "content_design", "diva", False),
        # External channels and recipients still require owner approval.
        ("انشر الصورة على فيسبوك", "content_design", "diva", True),
        ("ابعت ايميل للعميل", "content_design", "diva", True),
        ("ابعت رسالة واتساب", "content_design", "diva", True),
        # Owner (BIXO) keeps the original gate.
        ("ابعت الملف", "content_design", "bixo", True),
        ("delete this file", "general", "bixo", True),
        ("simulate a paper trade buy on Binance", "trading", "bixo", False),
        ("trading analysis only", "trading", "bixo", False),
        ("send order to broker", "trading", "bixo", True),
        ("place a live order after paper trading", "trading", "bixo", True),
    ],
)
def test_approval_policy(message, domain, assistant, expected):
    assert must_require_approval(message, domain, assistant) is expected
