# تدقيق التكرار والكود الميت — BIXO Hero AI (2026-12-01)

**المنهج:** AST clone detection (تسوية أسماء/قيم ثم SHA1 للجسم) + فحص مراجع كل دالة top-level على كامل النص. كل مرشح حذف تحقق يدويًا. الصفر حذف في هذه المرحلة.

## 1) نتائج التكرار

فُحصت 3,676 دالة (>4 عبارات). النتيجة:

| الفئة | العدد | التقييم |
|---|---:|---|
| مجموعات "منطق متطابق معامليًا" | 17 | معظمها **أنماط إطار لا تكرارًا حقيقيًا** |
| تكرار ملفات كاملة | 0 | — |
| حلقات استيراد | 0 | — |

### تفصيل مجموعات التشابه (بعد التحقق اليدوي)

- `register_*_tools(agent)` متشابهة (self_development / flowplan_bridge / computer_control / device_filesystem / tiro / fino_accounting / investment_council): **نمط تسجيل pydantic-ai الموحد — إبقاء** (التسوية أعمت أسماء الأدوات المختلفة).
- `ensure_schema()/ensure_event_schema()` (delegation_ledger + delegation_verification): **نمط إنشاء جداول متطابق — إبقاء** (جداول مختلفة).
- نقاط CRUD في FINO (create_account/create_product/create_period، update_*, close/reopen_period): تشابه هيكلي FastAPI — **فرصة دمج جزئي منخفضة الأولوية** (Phase C، بعد تثبيت عدم كسر العقود).
- دوال اختبار متشابهة (fixtures sandbox، أزواج تأكيد): طبيعية في الاختبارات — إبقاء.

**الخلاصة: لا يوجد تكرار منطقي ضار مثبت يستحق دمجًا فوريًا. أكبر فرصة حقيقية: توحيد أنماط CRUD في FINO وضغط boilerplate التسجيل — مكسب تقديري صغير (<800 سطر) ومخاطر وسيطة.**

## 2) الكود الميت والمرشحات (مثبتة)

### مرشحات DEAD/TEST_ONLY عالية الثقة (مؤكدة يدويًا)

| الملف | الدليل | التصنيف | القرار المقترح |
|---|---|---|---|
| `app/skill_publisher.py` | صفر مراجع في كل المشروع | DEAD | حذف بعد موافقة (Phase B) |
| `app/trajectory_compression.py` (321 سطرًا) | يستورده اختباره المستثنى من التشغيل فقط | TEST_ONLY/DEAD في الإنتاج | قرار مالك (احتفاظ بمنطق الضغط المستقبلي؟) |
| `app/arabic_words.py`, `app/text_utils.py` | اختبارات فقط (test_arabic_words, test_text_utils) | TEST_ONLY | التحقق هل موصولة عبر السلاسل النصية قبل الحذف |
| `apps/trading/*` (17 ملفًا فارغًا + 2 هيكل) | صفر بايت؛ الخدمة tino-telegram **inactive**؛ TIRO الحقيقي في core | OBSOLETE skeleton | حذف الهيكل بعد موافقة |
| `core/api-gateway/`, `core/security/` | مجلدات فارغة منذ 2025-07 | DEAD dirs | حذف (Phase B) |
| 5 ملفات `.bak` في `app/` | نسخ احتياطية قديمة (pre-free-router, before-cloud-chain) | OBSOLETE | نقلها لـ`/home/basil/bixo_backups/` |

### قائمة المراجعة اليدوية (34 دالة top-level لا يشير إليها أي ملف)

تشمل: `current_run_id`, `delegation_records` (basillio_runtime), `uses_cloud_model`, `delegable_agents`, `owner_of`, `role_summary`, `is_injection_attempt`, `capability_catalog`, `record_execution_attempt`, `_groq_candidates/_cloudflare_candidates` (model_router), `backfill_missing_embeddings`, `reset_registry`, دوال FINO (posting/inventory/advisory), إلخ.

**تصنيفها: UNKNOWN حتى تحقق يدوي** — احتمالات: واجهات استرجاع/صيانة نادرة (احتفاظ إلزامي حسب سياسة §10.4)، أو استدعاء ديناميكي، أو ميت فعلًا. كل واحدة ستُفرد في الـdiff المقترح للمرحلة B.

## 3) الواردات غير المستخدمة

~**292 عبارة استيراد غير مستخدمة** (تقدير AST قبل التحقق)؛ أعلى الملفات: main.py (6)، report.py (4)، project_workspace/privileged_access/delegation_ledger/telegram_bot (3 لكل منها). تنظيفها آمن بعد إزالة الالتباس (استيرادات side-effect أو `__all__`).

## 4) خلاصة حجم التنظيف المتوقع

| النوع | حجم تقديري | ثقة |
|---|---:|---|
| ملفات مهجورة (trading هيكل + skill_publisher + trajectory_compression + .bak) | ~1,300 سطر | عالية |
| واردات غير مستخدمة | ~300 سطر | متوسطة (تحقق فردي) |
| دوال ميتة بعد تحقق يدوي | 0–600 سطر | متوسطة |
| دمج CRUD/boilerplate (اختياري) | 0–800 سطر | منخفضة الأولوية |
| **إجمالي واقعي متوقع** | **~1,600–3,000 سطر (2–4%)** | — |

**رسالة صادقة: الكودباس ليس مليئًا بالمكرر والمهجور — التراكم الحقيقي موجود في ملفات قليلة (backup/.bak/هياكل فارغة) وليس في آلاف الأسطر.**
