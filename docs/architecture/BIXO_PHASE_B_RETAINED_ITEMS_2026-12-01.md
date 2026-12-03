# العناصر المحتفَظ بها — المرحلة B (2026-12-01)

## 1) ملفات .bak ×5 — UNKNOWN
`model_router.py.pre-free-router.bak`, `agents.py.pre-free-router.bak`, `model_router.py.pre-nemotron-free.bak`, `config.py.before-cloud-chain-*.bak`, `model_router.py.before-cloud-chain-*.bak`
**السبب:** محتواها التاريخي غير مثبت في git (خارج آخر 50 commit) وقاعدتك تشترط إثبات وجوده في مصدر معتمد قبل الحذف.
**الخطر:** فوضى مسارات فقط (غير قابلة للاستيراد). **التوصية:** نقلها إلى `/home/basil/bixo_backups/` بقرار مستقبل بعد مراجعتك.

## 2) trajectory_compression.py (386 سطرًا) + اختباره (269)
**السبب:** B7 — ممنوع الحذف بقرارك؛ ميزة مصممة بضمانات أمنية بنيوية (حفظ الموافقات حرفيًا، منع إعادة التنفيذ).
**المخاطر المتبقية:** غير موصولة بالإنتاج؛ اختبارها معلّق بسبب "ملف وكيل موازٍ" (ذاكرة 2026-11-24). **التوصية:** حل سبب التعليق (عزل اختبار) في مرحلة C ثم قرار توصيل مستقل.

## 3) الدوال الـ30 المحتفَظ بها (من الـ34)
تصنيفات: KEEP_SECURITY_OR_RECOVERY: `backfill_missing_embeddings`, `reset_registry`, `is_injection_attempt`, `require_diva_session`, `_current_version` · KEEP_PUBLIC_API/حاكمية: `capability_catalog`, `list_capability_claims`, `items_for_owner`, `owner_of`, `role_summary`, `delegable_agents`, `current_run_id`, `delegation_records`, `detail_from_state`, `record_execution_attempt`, `uses_cloud_model` · FINO (مجال مالي/استرداد): `create_journal_safe`, `post_draft`, `journal_totals`, `expiring_briefs`, `next_review_window`, `to_fino_payload`, `revalue_average`, `touch_moves`, `percent_of` · تشغيل/تقارير: `weather_section`, `profile_from_env`, `safe_op_id`, `_denied_message`*(حُذفت في النهاية)*، `role_summary`.
**المخاطر:** معظمها بلا مراجع حالية — قد تكون ميتة فعلًا أو واجهات مستقبلية؛ مراجعة يدوية لاحقة عند تفعيل المراحل.

## 4) واردات محتفَظ بها (17) — أسباب
- noqa re-exports: `sira/config.py` (shared.sira.settings), `graph.py` (approval_policy terms), `agents.py` (domain_classifier terms — تجنب دورة استيراد يرصدها اختبار المعمارية), `test_flowplan_bridge` (import surface), `test_basillio_plan_auth` (monkeypatch-string target).
- fallback داخل try/except: `telegram_bot.py` (تشغيل مباشر مقابل استيراد حزمة).
- ملفات `__init__` وalembic env (إطارات).
- ملفا وكيل المصادقة (web_chat, test_web_chat_auth) — استثناء كامل.

## 5) apps/trading المتبقي
`main.py` (لوحة قديمة موثقة)، `server.py` (echo 18010)، `main.py.save`، وبيانات التشغيل (trading.db، mt5/Experts، static/templates، logs).
**القرار المطلوب لاحقًا:** هل يبقى الهيكل كمرجع أم يُنقل بالكامل خارج الشجرة؟ (خارج نطاق B).

## 6) غموض متبقٍ صادق
- استرجاع ملفي وكيل المصادقة من snapshot (22:03:43) لحظة إلغاء حادثة B5: أي تعديل لهم بين 22:03:43 و22:17 كان سيفقد — **الوكيل أعاد تطبيق عمله بنفسه عند 22:19** (تحقق: الميزة موجودة كاملة + اختباراته الخمسة نجحت في التشغيل النهائي)، فلا فقد فعلي، لكنه يُسجل بصراحة.
