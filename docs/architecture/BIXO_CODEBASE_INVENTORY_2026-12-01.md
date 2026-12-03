# جرد الكودباس الكامل — BIXO Hero AI (2026-12-01)

**المرحلة A (Audit Only) — قراءة فقط. كل رقم أدناه محسوب بفحص فعلي (AST parsing لكل ملف Python)، المصدر: `/tmp/bixo_audit/inventory.json` (سكربت الجرد).**

## الملخص الرقمي

| المؤشر | القيمة | طريقة الحساب |
|---|---:|---|
| ملفات Python (مشروع فعلي) | **348** | walk على core/ apps/ tests/ مع استبعاد venv/vendor/pycache/.bak |
| إجمالي الأسطر | **72,192** | مجموع الأسطر الفعلية |
| أسطر كود (بدون تعليقات/فراغات) | **60,232** | سطر غير فارغ وغير تعليق |
| أسطر الإنتاج | **50,346** | ملفات خارج ملفات الاختبار |
| أسطر الاختبارات | **21,846** | tests/ + ملفات test_* |
| أسطر تعليقات | 1,509 | نسبة تعليق منخفضة (2%) |
| أسطر فراغات | 10,451 | — |
| Functions | **3,676** | ast.FunctionDef + Async |
| Classes | **413** | ast.ClassDef |
| عبارات Import | 2,580 | ast.Import + ImportFrom |
| ملفات Python صفرية الحجم | **17** (كلها apps/trading) + 2 مجلدات core فارغة | find -size 0 |
| ملفات .bak داخل مسارات الإنتاج | **5** | find "*.bak" + "before-*" |

**تصحيح لرقم سابق:** التقرير الميداني السابق قال 54.7K — هذا كان core+apps فقط. الرقم الكلي الحقيقي مع الاختبارات 72.2K، والإنتاج 50.3K.

## التوزيع بالحزم

| الحزمة | ملفات | أسطر | كود | ملاحظة |
|---|---:|---:|---:|---|
| core/agent-orchestrator | 123 | 32,353 | 27,502 | قلب النظام (المنسق + 9 وكلاء + V2 + TaskPlan) |
| tests/unit (+architecture) | 95 | 17,911 | 13,959 | 1,377 اختبار ناجح |
| apps/fino | 62 | 10,685 | 9,055 | خدمة FINO (FastAPI + alembic + tests) |
| apps/assistant | 17 | 6,603 | 5,748 | بوتا BIXO/DIVA + واجهة الويب |
| apps/sira | 12 | 2,624 | 2,281 | أدوات SIRA CLI + حزمة shared/ |
| apps/news-intelligence | 3 | 512 | 444 | تقرير الصباح + MCP |
| apps/learning | 1 | 423 | 376 | التعلم الذاتي |
| apps/web_research | 3 | 387 | 328 | خادم MCP |
| apps/calculator | 3 | 280 | 216 | حاسبة |
| apps/niro | 2 | 178 | 141 | دورة R&D |
| apps/trading | 19 | **112** | 81 | **17 ملفًا فارغًا (0 بايت) — هيكل فقط** |
| apps/media-studio | 2 | 71 | 60 | سكربتا عرض |
| apps/programming | 1 | 38 | 30 | — |
| core/api-gateway, core/security | 0 | 0 | 0 | **مجلدات فارغة منذ يوليو** |

## ملاحظات الجرد الصادقة

1. **لن تتكرر خارج هذا الجرد:** `.venv-kemetone` (13,051 ملفًا داخل apps/media-studio — بيئة معزولة لمشروع Kemetone وليست كود النظام)، `core/agent-orchestrator/venv`.
2. **التراكم المبكر ظاهر:** 5 ملفات .bak داخل `app/` (model_router×2، agents×1، config×1) — غير قابلة للاستيراد لكنها ملوثة للمسار، مرشحة للتنظيف منخفض الخطورة.
3. **ملفات صفرية:** كل apps/trading (عدا main.py وserver.py الهيكلية) فارغة — TIRO الفعلي يعمل من `core/agent-orchestrator/app/tiro.py`. إذن apps/trading = هيكل مهجور لم يُستكمل (DECISION مطلوب).
4. الاختباران المستثنيان من التشغيل الكامل (`test_workspace_indexer.py`, `test_trajectory_compression.py`) جردا كملفات اختبارات لكنهما خارج خط الأساس.
