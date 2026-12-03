"""عرض حي لمسار المجلس: SIRA ← TIRO ← FINO.

السيناريو: جلسة مجلس نقاش واحدة على موضوع اقتصادي، تُبنى بحجج حقيقية
موجهة (لا توليد تلقائي)، ثم:]
1. تُحسب درجة التوافق والخلاف.
2. يُرسل الموجز إلى FINO حي عبر واجهة الخدمة الداخلية.
3. تُقرأ حزمة قرار FINO للتأكد من دخول الموجز والموقف في القرار.

الاستخدام:
    FINO_BASE_URL=http://127.0.0.1:8001 FINO_INTERNAL_TOKEN=... python scripts/council_demo.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx

# محرك المجلس يعيش في orchestrator، وحزمة app.mالर्तplicate التame مع FINO،
# لذلك يُحمّل بالملف مباشرة بدل الاستيراد كحزمة.
COUNCIL_MODULE_PATH = (
    Path(__file__).resolve().parents[4] / "core" / "agent-orchestrator" / "app" / "investment_council.py"
)


def _load_council_module():
    import importlib.util

    spec = importlib.util.spec_from_file_location("investment_council", COUNCIL_MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("تعذر تحميل محرك المجلس")
    module = importlib.util.module_from_spec(spec)
    import sys as _sys

    _sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


council = _load_council_module()
build_brief = council.build_brief
challenge_claim = council.challenge_claim
get_session = council.get_session
open_session = council.open_session
submit_claim = council.submit_claim

TOPIC = "أثر ارتفاع تكلفة الطاقة العالمية على التضخم والبورصة المصرية"


def run() -> int:
    session_id = open_session(TOPIC)["session_id"]
    print(f"جلسة المجلس: {session_id}")

    sira_claim = submit_claim(
        session_id,
        "sira",
        "support",
        "ارتفاعأسعار الطاقة العالمية يزيد فاتورة استيراد مصر ويضغط على التضخم العام "
        "ومرفع تكلفة الاستيراد والخدمات اللوجستية داخل السوق المحلي.",
        evidence_url="https://example.invalid/sira/energy",
        evidence_source="تقرير طاقة اقتصادي",
        evidence_date="2026-11-20",
        confidence=0.8,
    )
    submit_claim(
        session_id,
        "tiro",
        "oppose",
        "سوق بورصة مصر يعكس عدد من العوامل المحلية مثل أسعار الفائدة وحجم السيولة "
        "ولا يتابع ارتباطا ثابتا مع مسار أسعار الطاقة.",
        evidence_url="https://example.invalid/tiro/market",
        evidence_source="قراءة سوق يومية",
        evidence_date="2026-11-20",
        confidence=0.65,
    )
    challenge_claim(
        session_id,
        "tiro",
        sira_claim["id"],
        "الدليل يوضح اتجاه الطلب ولا يثبت حساسية البورصة المصرية لهذا المتغير تحديدا.",
    )
    submit_claim(
        session_id,
        "sira",
        "neutral",
        "الأثر المتوقع متغير ويتبع مسار أسعار النفط والطلب العالمي وليس قاعدة ثابتة.",
        evidence_source="تقرير ماكرو اقتصادي",
        evidence_date="2026-11-21",
        confidence=0.55,
        round_no=2,
    )

    brief = build_brief(get_session(session_id))
    print("\n=== موجز المجلس ===")
    print(json.dumps(brief, ensure_ascii=False, indent=2)[:2000])

    base_url = (os.getenv("FINO_BASE_URL") or "http://127.0.0.1:8001").rstrip("/")
    token = (os.getenv("FINO_INTERNAL_TOKEN") or "").strip()
    if not token:
        print("\n[SKIP ] لم يُضبط FINO_INTERNAL_TOKEN — تخطي النشر (سلوك رفض افتراضي).")
        return 0

    response = httpx.post(
        f"{base_url}/api/v1/advisory/internal/council-briefs",
        json=brief,
        headers={"X-FINO-Internal-Token": token},
        timeout=20.0,
    )
    print(f"\n[HTTP ] نشر الموجز إلى FINO: {response.status_code}")
    if response.status_code >= 400:
        print(response.text[:500])
        return 1
    stored = response.json()
    print(f"[OK  ] الموجز مخزن في FINO بمعرف {stored.get('id')} وحالة {stored.get('status')}")
    print(f"[OK  ] درجة التوافق المحسوبة: {stored.get('agreement_score')}")

    username = (os.getenv("FINO_USERNAME") or "admin").strip()
    password = (os.getenv("FINO_PASSWORD") or "").strip()
    if not password:
        print("\n[SKIP ] لم يُضبط FINO_PASSWORD — تخطي قراءة حزمة القرار.")
        print("\nتم بنجاح.")
        return 0
    login = httpx.post(
        f"{base_url}/api/v1/auth/login",
        json={"username": username, "password": password},
        timeout=20.0,
    )
    if login.status_code >= 400:
        print(f"[FAIL ] تسجيل الدخول رجع {login.status_code}")
        return 1
    access = login.json()["access_token"]
    pack = httpx.get(
        f"{base_url}/api/v1/advisory/decision-pack",
        headers={"Authorization": f"Bearer {access}"},
        timeout=20.0,
    )
    print(f"[HTTP ] قراءة حزمة القرار من FINO: {pack.status_code}")
    if pack.status_code == 200:
        body = pack.json()
        briefs = body.get("council_briefs", [])
        print(f"[OK  ] عدد الموجزات داخل حزمة القرار: {len(briefs)}")
        if briefs:
            print(f"[OK  ] أحدث موجز: {briefs[0]['topic']} — الحالة {briefs[0]['status']}")
        print(f"[OK  ] موقف سلسلة الأثر على البورصة: {body['macro_chain']['positions']['egx']['label']}")
        print(f"[OK  ] توصية الحزمة: {body['recommendation']['action']}")
    print("\nتم بنجاح.")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
