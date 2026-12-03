# سجل الدين الفني — BIXO Hero AI (2026-12-01)

**كل بند: مسار + دليل + تصنيف + خطورة. لا بند بلا دليل فعلي.**

## فجوات تشغيلية (من التدقيق الميداني 2026-12-01)

| # | البند | الدليل | الخطورة | التصنيف |
|---|---|---|---|---|
| D1 | سجل الامتيازات `data/security/privileged_audit.jsonl` غير موجود رغم ADR-036 | `ls data/security/` = ملف scan فقط | **عالية (أمنية)** | NOT IMPLEMENTED |
| D2 | مهلة المزود المحلي 120ث بدل 300ث (`provider=""` في basillio_runtime:176) | كود + `/health` بيئة ollama | عالية موثوقية | NOT IMPLEMENTED |
| D3 | إلغاء المهلة لا يقتل العمليات الابنة (subprocess.run/Popen/create_subprocess_exec بلا cleanup) | delegation_reliability.py + نقاط الإنشاء | عالية | NOT IMPLEMENTED |
| D4 | كشف المركب **غير موصول بالإنتاج** — `taskplan_composite_enabled` موجود بلا نقطة استدعاء لـcomposite_detector | grep: صفر استيراد في الإنتاج | عالية (وظيفة واعدة معطلة ضمنيًا) | NOT IMPLEMENTED (تكامل) |
| D5 | عزل قواعد الاختبار: أسماء ثابتة `bixo_planner_test`/`bixo_acr_test` بلا قفل/uuid | test_basillio_planner.py:45 | متوسطة | PARTIAL |
| D6 | قانون إغلاق الخطط والتحقق الحي: البوابات False والخدمة تشغّل كودًا أقدم من المرحلتين 3/4 | systemctl ActiveEnter 22:30 | معلوماتية (قرار مالك) | DEFERRED (موافقة) |
| D7 | `main.py` عند الإقلاع يطبق Migrations تلقائيًا (ensure_basillio_plan_schema) | main.py:83-89 | متوسطة (لخطة التفعيل) | PARTIAL |
| D8 | استثناء اختبارين من خط الأساس (workspace_indexer: نقص openpyxl، trajectory_compression: تداخل وكلاء) | أمر التشغيل المعتمد | منخفضة | PARTIAL |

## دين فني بالكود

| # | البند | الدليل | الخطورة |
|---|---|---|---|
| T1 | 5 ملفات .bak + هياكل apps/trading الفارغة + مجلدا core الفارغان | الجرد | منخفضة (فوضى مسارات) |
| T2 | ~292 استيراد غير مستخدم | AST pass | منخفضة |
| T3 | 34 دالة top-level بلا مرجع (قائمة مراجعة يدوية) | deadfunc pass | متوسطة |
| T4 | نسبة تعليقات 2% فقط (1,509/72K) | الجرد | منخفضة (صيانة) |
| T5 | أسماء ملفات تراكمية (model_router.py.bak-provider-order وغيرها بجانب الأصل) | ls | منخفضة |
| T6 | SyntaxWarning escape sequences في عدة ملفات (سيكسر Python مستقبلًا) | تحذيرات AST أثناء الجرد | متوسطة (مؤجلة تلقائيًا) |

## ما ليس دينًا (تقييم عادل)

- صفر حلقات استيراد على مستوى الوحدات.
- لا تكرار منطقي ضار (17 مجموعة كلها أنماط إطار).
- بنية الطبقات متسقة: app/ (123 ملفًا) هي القلب الوحيد؛ FINO/assistant/sira معزولة بأدوار واضحة.
- تغطية الاختبار قوية: 1,377 اختبارًا يغطي السلوك الحرج (نسبة كود إنتاج:اختبار ≈ 50K:22K = سليم).
