# قرارات تنظيف المرحلة B — 2026-12-01 (كل قرار بدليله)

## ملفات حُذفت (18)
| العنصر | الدليل | القرار |
|---|---|---|
| `core/api-gateway/`, `core/security/` | فارغان بالمطلق (0 عنصرًا بالمخفي)، لا مراجع وظيفية | حذف (rmdir) |
| 17 ملف `.py` صفريًا في apps/trading | 0 بايت، صفر مستوردات بمسار الوحدة، الخدمة tino inactive، TIRO الفعلي في core/app/tiro.py | حذف مع backup |

## ملفات حُذفت واردات منها (24 ملفًا / ~35 سطرًا)
قائمة كاملة بالأدلة في backup `b5_final/` + git diff. أمثلة الأدلة: `delegation_ledger`: `datetime` مستورد والطوابع الزمنية عبر SQL (`NOT NULL DEFAULT`)؛ `tool_call_log`: `Any` مستورد والواجهة `dict[str,str]`؛ `model_router`: `re` بلا استخدام؛ اختبارات: `pytest/json/os/hashlib/time/pathlib` بصفر استخدامات (تم التحقق من عدم وجود fixtures ديكورية).

## دوال حُذفت (4) — كلها private بصفر مراجع
| الدالة | الملف | الدليل |
|---|---|---|
| `_groq_candidates` | model_router.py | `build_model_candidates` يستدعي مرشحين آخرين فقط؛ فروع ميتة لمزودين غير موصولين |
| `_cloudflare_candidates` | model_router.py | نفس الدليل |
| `_denied_message` | process_control.py | رسالة مرفوض بديلة غير مستدعاة (المسار الفعلي يستخدم آلية أخرى) |
| `_section_one_deterministic` | sira/report.py | مُنسِّق قسم لم يعد في مسار التقرير |

## إبقاء صريح (بأسباب)
1. **ملفات .bak ×5** → UNKNOWN (محتوى تاريخي غير مثبت التكرار في مصدر معتمد).
2. **skill_publisher.py** → KEEP_DYNAMIC_ENTRYPOINT (خدمة systemd نشطة).
3. **trajectory_compression.py + اختباره** → قرار مالك مؤجل (B7).
4. **apps/trading/app/main.py + server.py** → غير صفريين وبإشارة توثيقية؛ القرار المعماري لاحقًا.
5. **بيانات التشغيل** (trading.db, mt5/, static/, logs) → محمية.
6. **30 دالة** → KEEP_* بتصنيفات §B6 (استرداد/أمن/API/مالية/حاكمية) — القائمة في تقرير المحتفَظ به.
7. **17 واردة** → noqa/re-export/fallback/monkeypatch/ملفات وكيل المصادقة.
8. **تقارير المرحلة A** → لم تُستبدل؛ ملاحظة تصحيح واحدة أُضيفت في تقرير الاعتماديات (skill_publisher = خدمة نشطة، وليست DEAD).
