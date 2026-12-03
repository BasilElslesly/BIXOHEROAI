# ميزة Model Execution Trace — تتبع تنفيذ النماذج (2026-12-01)

**قرار المالك:** تنفيذ تتبع النماذج الفعلية لكل طلب. **التاريخ:** 2026-12-01 · **مبدأ:** أقل تغيير ممكن، بلا جدول جديد، بلا migration مدمّر، بلا تغيير ترتيب المزودين، بلا مساس بمفاتيح API.

## مصدر الحقيقة (المطلوب قبل التنفيذ)
- **الفعلي لا الافتراضي:** الاسم الحقيقي يُلتقط عند نقطة التنفيذ نفسها — كل محاولة في حلقة السلسلة (`agents.py` → `factory.run/run_niro`) تسجّل `provider_name` (المزود) و`agent.model.model_name` (الموديل) بعد نجاح الاستدعاء أو فشله.
- **run_id الموحد:** `basillio_runtime._RUN_ID` (ربط `bind_run_id(request_id)` الموجود في مسار `/v1/basillio/run`) — `record_usage` أصبح يقرأه ويكتبه في `bixo_run_usage.run_id` بدل uuid عشوائي، فيرتبط مباشرة بـ`basillio_delegations.run_id`.
- **غير المعروف:** لا اختلاق إطلاقًا — الموديل الغائب يُسجل فارغًا ويُعرض `unknown` مع السبب (`no_usage_rows` / `no_traced_runs`).

## التغييرات (7 ملفات)

| الملف | التغيير |
|---|---|
| `run_ledger.py` | `ensure_usage_schema`: ALTER ADD COLUMN IF NOT EXISTS `model`, `outcome` + فهرس `run_id` (توسيع آمن). `record_usage(..., model, outcome)`: يربط run_id من السياق. جديد: `record_provider_attempt` (صفوف فشل مزود صفر tokens)، `model_name_of`، `latest_run_id`، `model_trace_summary` (الملخص الكامل للطلب) |
| `agents.py` | `run()` و`run_niro()`: تسجيل `model=…` الفعلي في `record_usage` + `record_provider_attempt` عند فشل مزود (تحويل موثق) + `AgentOutput.model` |
| `schemas.py` | `AgentOutput.model: str = ""` و`BasillioRunResponse.model_trace: dict | None` — اختيارية، لا تكسر العملاء (تحقق: افتراضات محفوظة) |
| `delegation_ledger.py` | `ensure_schema`: ALTER ADD `model` (آمن). `transition(..., model="")`: يكتب موديل التفويض الفعلي عند COMPLETED/BLOCKED |
| `basillio_runtime.py` | جديد `_primary_provider(factory, agent, domain)` (مزود أولي قبل التنفيذ) — يمرَّر لـ`_reliable(provider_hint=…)` → **إصلاح `provider=""`** في مهلة `run_with_deadline` |
| `delegation_reliability.py` | `provider_timeout_for`: مطابقة تامة أولًا ثم تعرّف محلي (`ollama:` / model_provider=ollama) ⇒ **محلي 300ث فعليًا، سحابي 120ث** — المنطق مضمن (لا استيراد) لأن استيراد agents يخلق دورة يرصدها اختبار المعمارية |
| `main.py` | `GET /v1/basillio/model-trace/{run_id\|latest}` (للمالك فقط) + `model_trace` اختياري في رد `/v1/basillio/run` |
| `telegram_bot.py` | أمر `/model` (+`/موديل`) يعرض ملخص آخر طلب: موديل BASILLIO، موديلات المفوضين، صائغ الرد النهائي، الاستدعاءات والتحويلات، tokens والتكلفة (known فقط) |

## القواعد الصادقة في العرض
- الاستهلاك والتكلفة من **الصفوف الناجحة فقط**؛ صفوف الفشل صفرية ولا تُحسب.
- التكلفة "fully_known" فقط إذا كل الصفوف الناجحة لها معدل مسجل — وإلا "غير معروفة جزئيًا ولم يُفترض مجانًا".
- "صائغ الرد النهائي" = آخر نداء ناجح في الترتيب الزمني للطلب (موثقة في الكود).

## الاختبارات — 7/7 (`tests/unit/test_model_trace.py`، قاعدة معزولة)
1. نموذج واحد: provider+model الفعليان + ملخص صحيح.
2. تفويض متعدد الوكلاء: run_id موحد بين usage وdelegations، صائغ الرد النهائي صحيح.
3. fallback: صف فشل (gemini→ollama) بدون تكلفة/tokens، `provider_switches=1`.
4. فشل قبل تحديد المزود: كل شيء unknown بلا اختلاق، `fully_known=False`.
5. خارج دورة BASILLIO: السلوك القديم محفوظ (uuid عشوائي).
6. التوسع الآمن: إعادة ensure تحفظ الصفوف والأعمدة.
7. تلميح المزود الأولي: ollama/openrouter/فارغ/خطأ.

**الدليل الإضافي:** `provider_timeout_for("ollama:qwen3.5:9b")=300ث`, `("gemini")=120ث`, `("")=120ث` (فعليًا منفَّذ واظهر) · المجموعة الكاملة: **1389 ناجحًا / 0 فشل** (شاملة 7 الاختبارات الجديدة + اختبار المعمارية للحلقات).

## قاعدة الإنتاج
- التوسع مطبَّق: `model`/`outcome` في bixo_run_usage + `model` في basillio_delegations (ADD COLUMN IF NOT EXISTS؛ 640+13 صفًا قائمًا سليمًا).
- **التفعيل يحتاج restart للخدمتين** (agent-orchestrator + bixoheroai-telegram) — قرار منفصل للمالك (لا restart تلقائي).
- التراجع: `ALTER TABLE … DROP COLUMN model/outcome` (بلا فقد بيانات سابقة) + البوابات الجديدة لا تغير أي سلوك تنفيذ.

## مراجعة VIRA المستقلة (2026-12-01)
**APPROVED — صالحة للتفعيل التشغيلي.** تحققت فعليًا: حماية نقطة الـtrace بالمالك (main.py:992-995)، بوت /model لا يكشف التوكن، لا أسرار في صفوف التتبع، لا اختلاق بيانات، تعريف المحلي 300ث مطابق تنفيذيًا، ربط run_id سليم بلا دورات استيراد، التوسع آمن (651+15 صفًا سليمًا على الإنتاج قراءةً)، توافق العملاء (الـ10 مستدعي AgentOutput keyword-based)، الاختبارات 16+24 ناجحة بتشغيلها.
- ملاحظة حميدة موثقة: `provider_timeout_for('ollama')=300` بمطابقة تامة (سلوك قديم في القاموس) بينما `is_local_provider('ollama')=False` — غير مؤثر لأن التسميات `ollama:model`.
- ملاحظة نطاق (خارج الميزة): شجرة العمل فيها diff قديم غير مرفوع في `model_router.py` (مرشح Gemini للمحادثة، حذف groq/cloudflare) — تغيير منفصل سابق لا تغطيه هذه المراجعة.

## حدود موثقة
- تلميح المهلة = المزود الأولي للسلسلة (المعروف قبل التنفيذ)؛ المحاولة الفعلية بعد fallback تُسجل من مسار التنفيذ نفسه — هذا أصح ما يمكن معرفته قبل التنفيذ.
- `record_provider_attempt` **لا يخزّن الخطأ إطلاقًا** (يستقبل error للاستدعاء المتوافق لكن الـINSERT يحفظ صفًا صفريًا بلا نص خطأ) — أقل بيانات ممكنة، بلا أسرار (تصحيح وفق مراجعة VIRA 2026-12-01: الوثيقة السابقة كانت أوسع من الكود).
- فريق التطوير (development_team) يمر عبر `factory.run` داخليًا فيُسجل تلقائيًا؛ محاولاته الداخلية الإضافية (مراجعة/تنفيذ) تأتي بصفوفها الطبيعية.
