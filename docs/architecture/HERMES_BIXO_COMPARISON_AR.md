# مقارنة Hermes Agent مع BIXO Hero AI — التشابه والاختلاف ودمج النواقص

**التاريخ:** 2026-11-21
**المصدر المرجعي:** `vendor/hermes-agent` — [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent)، MIT، بدون تنقيح، منزَّل محليًا كمرجع قراءة فقط (لا يدخل بيئة الخدمة ولا مسار التنفيذ، ومستثنى من Git).
**الهدف:** تحديد ما نقص في BIXO وله حل مثبت في Hermes، ثم دمج الحل **مع الحفاظ على هوية BIXO** (BIXO العقل المركزي، BASILLIO المشرف، وبقية الوكلاء بأدوارهم المعروفة).

**طريقة العمل:** قراءة فعلية للشيفرة في الطرفين + تدقيقان مستقلان للقراءة فقط على مجموعتَي Hermes (نواة الوكيل ودورة الحياة، وطبقة الأدوات والحراسات). الأرقام أدناه مقيسة لا مقدَّرة.

---

## 1. حجم النظامين

| البُعد | Hermes | BIXO |
|---|---|---|
| حجم الشيفرة | 426MB، 12,765 ملف Python | ≈12,000 سطرًا في طبقة المنسق (`core/agent-orchestrator/app/`) |
| وحدات الأدوات | 398 وحدة في `tools/` (≈114 ألف سطر) + 363 وحدة في `plugins/` | ≈100 تسجيل أداة (≈60 اسمًا مميزًا) |
| نواة الوكيل | `run_agent.py` + `agent/` + `agent/turn_*.py` (≈147 ألف سطر في run/cli/agent) | `app/graph.py` (سلسلة LangGraph من 5 عقد) + `app/agents.py` |
| التخزين | `persistence/` (53,578 سطرًا) + SQLite + معاملات معقّدة | PostgreSQL + pgvector + checkpointer من LangGraph |
| عدد الوكلاء | وكيل واحد + تخصيصات | 9 وكلاء متخصصون + BASILLIO (XIRA عاشرًا) |
| بوابة الموافقة | Approval daemon كامل (~5,000 سطر، 17 وحدة `approval_*.py`) | بوابة موافقة مفصولة في `app/approval_policy.py` (تُعاد تصديرها من `graph.py`) مع فئات: خارجي/مالي/صندوق آمن/توصيل DIVA |
| دورة الحياة | تحويل سياق، ضغط مسار، leases، حراسة حلقات، prompt cache | حداثيات فقط: `agent/prompt_cache_lifecycle` غير موجود |

**الخلاصة:** الفارق ليس في «من أقوى» بل في **نوع الطبقة**. Hermes نظام عام (منصة وكيل) بنى دفاعًا عميقًا حول نواة واحدة. BIXO متعدّد الوكلاء بنى تخصّصات عميقة (محاسبة، أبحاث، تداول) حول نسيج واحد. لذلك **القرار**: دمج Hermes كمنصة كان سيُبطل هوية BIXO (وهو ما رُفض فعلًا في `HERMES_INTEGRATION_AR.md`)؛ الأمثل هو نقل **آليات** من Hermes لا بنيته.

---

## 2. أوجه التشابه

| # | التشابه | عند Hermes | عند BIXO | ملاحظة |
|---|---|---|---|---|
| T1 | حلقة وكيل مع أدوات | `run_agent.py` + `agent/conversation_loop.py` | `app/graph.py` + pydantic-ai `Agent` | نفس النمط: نموذج → أداة → نتيجة → نموذج |
| T2 | ذاكرة دلالية مشتركة | `plugins/memory/` + `persistence/` | `bixo_memories` (pgvector) + `app/memory.py` | BIXO أقوى في التجزئة الدلالية وربط المعرفة بالوكلاء |
| T3 |Allowlist صارمة للأدوات | `tools/registry.py` + `toolsets.py` | `DOMAIN_TOOLSET_ALLOWLIST` + `DOMAIN_OWNER` | نفس المبدأ: كل نطاق يملك أدواته فقط |
| T4 | مهارات قابلة للقراءة | `skills/` (40 مهارة) | `app/skill_registry.py` (174 مهارة: 40 أساسية + 134 اختيارية، مالك واحد لكل مهارة) | دمج سابق (ADR في `HERMES_INTEGRATION_AR.md`) |
| T5 |موافقة المالك قبل الأفعال الخارجية | `tools/approval*.py` | `must_require_approval` + `interrupt()` | BIXO أبسط لكنه مربوط بالهوية (العربي/الديفا) |
| T6 | بحث ويب عام للقراءة فقط | `tools/web_tools.py` | `app/fetch_tools.py` + MCP `web_research` | BIXO يقيد أكثر (بلا تسجيل دخول/نقر) |
| T7 | وكلاء متخصصون تحت مشرف | `plugins/delegation/` | `BASILLIO` + `agent_registry.py` (10 وكلاء) | الاختلاف في الهوية والصلاحيات |
| T8 |تقييم المسار والجودة | `evals/` (60+ حالة) | `app/trajectory_eval.py` | BIXO أصغر لكنه مدمج في الدورة |
| T9 | مولّد صور/فيديو/صوت | `tools/image_generation_tool.py` | `app/media/` | BIXO free-first ومصمم للملك |
| T10 |قفل/عزل العملية | systemd + `ProtectHome` | systemd + `ProtectHome=read-only` | متطابق |

---

## 3. أوجه الاختلاف الجوهرية

| # | الاختلاف | Hermes | BIXO | الأثر |
|---|---|---|---|---|
| D1 | **غرض النواة** | وكيل عام واحد قابل للتخصيص | منصة متعددة الوكلاء لخدمة مالك واحد | لا يُنقل محرك Hermes كاملًا |
| D2 | **نوع بوابة الموافقة** | تحليل لغوي لـأوامر الصدفة (نص حر) | تصنيف بالمجال + كلمات عربية/إنجليزية | محرك approval الخاص بـHermes غير قابل للنقل لأن BIXO لا يقبل shell string |
| D3 | **تخزين الحالة** | SQLite مع lineage وأرشفة | PostgreSQL + checkpointer LangGraph | **LangGraph يوفّر ما تبنيه Hermes في 53 ألف سطر** — لا يُعاد اختراعه |
| D4 | **ضغط السياق** | `context_compressor.py` (5,209 سطر) + `trajectory_compressor.py` | لا يوجد ضغط سياق؛ الذاكرة تُسترجع بـlimit=8 | فجوة حقيقية (انظر G1) |
| D5 | **حماية المحتوى غير الموثوق** | `threat_patterns.py` + `agent/redact*.py` + `tool_output_truncate.py` | **كانت غير موجودة عدا التعليمات النصية** | **الفجوة التي دُمجت في هذه الجولة** (انظر §5) |
| D6 | **الاعتماد على النظام** | `SECURITY.md`: «الحدّ الأمني الحقيقي هو نظام التشغيل» | نفس المبدأ + `ProtectHome=read-only` | متطابق فلسفيًا |
| D7 | **التوسيع أفقيًا** | plugins/MCP/منصات مراسلة (25+) | Telegram + Web + n8n | BIXO مقصود أصغر |
| D8 | **اللغة الأساسية** | إنجليزية أساسًا مع دعم عربي | عربية أولًا (المالك، DIVA، SIRA، التقارير) | كل آلية منقولة يجب أن تفهم العربية |
| D9 | **نموذج العزل** | عملية واحدة لكل ملف تعريف (profile) | عملية واحدة لكل دور + نظام | Hermes متعدد المستأجرين، BIXO مالك واحد |
| D10 | **التكلفة** | مجاني بالكامل تقريبًا | مجاني급 مع حدود يومية | أي زيادة في الإنفاق تُرفض |

---

## 4. فجوات BIXO التي لها حل في Hermes

| # | الفجوة في BIXO | حل Hermes | حجم النقل | القرار |
|---|---|---|---|---|
| **G1** | لا حارس محتوى: نتائج الأدوات والويب والذاكرة تمر إلى الموديل كأنها تعليمات | `tools/threat_patterns.py` + `tools/tool_output_truncate.py` + `agent/redact*.py` + `agent/tool_dispatch_helpers.py` (تسييج untrusted) | ~400 سطر | ✅ **دُمج الآن** (§5) |
| **G2** | لا سقف لحجم نتيجة الأداة على مستوى الإطار (الحدود لكل أداة فقط) | `truncate_head_tail` + `budget_for_context_window` + `enforce_turn_budget` | ~60 سطر | ✅ part من §5 (head/tail + سقف) |
| **G3** | لا إخفاء أسرار عام: سرّ في صفحة ويب يصل للموديل | `redact_sensitive_text` + `_redact_secret_source_content` (كل النتائج) | ~150 سطر | ✅ part من §5 |
| **G4** | لا حارس خطأ: استثناء ضخم يستهلك النافذة | `tools/registry.py::_bound_error_text` | ~25 سطر | ✅ part من §5 |
| **G5** | لا ضغط سياق: سلسلة أدوات طويلة تنمو بلا سقف | `trajectory_compressor.py` (head/middle/tail) + حارس «النمو الممنوع» | ~200 سطر | ⏳ **مؤجّل** — يحتاج LangGraph process-history |
| **G6** | لا سقف موحد لدورات النموذج واستدعاءات الأدوات | `agent/iteration_budget.py` + `pydantic_ai.UsageLimits` | ✅ دُمج: 12/24 افتراضيًا، 15/30 للبحث و18/36 للبرمجة؛ استنفاد الحد يوقف التشغيل دون إعادة ضبطه مع fallback |
| **G7** | لا حارس staleness عند كتابة الملفات | `tools/file_state.py` كمرجع | ✅ دُمج في `project_workspace.py`: بصمة SHA-256 وقفل تعاوني؛ الكتابة القديمة تُرفض |
| **G8** | MCP يُحمَّل عند الإقلاع: خادم MCP معطّل يُسقط المنسق كله | `mcp_tool_health.py` + تحميل كسول | ~120 سطر | ⏳ مؤجّل — مخاطرة تشغيلية حقيقية |
| **G9** | ذاكرة الجلسات تنمو بلا retention | `session_retention.py` (prune/arithmetic) | ~120 سطر | ⏳ مؤجّل — يحتاج سياسة مالك |
| **G10** | لا تسجيل حسابات (token/cost) لكل دورة | `evals/token_accounting` | ~60 سطر | ⏳ مؤجّل |
| **G11** | لا «رمز إيقاف» (ESTOP) يوقف عملًا جديدًا دون قطع جارٍ | `agent/estop.py` | ~80 سطر | ⏳ مؤجّل — قرار مالك |
| **G12** | لا مسار «رفض» صريح من طرف إلى طرف | `persistence/core/errors.py` + `CompressionClosed` + `FenceStale` | مبادئ | ⏳ مؤجّل |
| **G13** | تغطية ماسح أمن الكود محدودة | `plugins/security-guidance/patterns.py` | 🟡 دُمج جزئيًا في VIRA: قواعد Python وJS/TS static؛ لا يغني عن Bandit أو المراجعة اليدوية |
| **G14** | لا مسار «تعليم بعد الفشل» مُقاس | `skill_learning` (دُمج في جولة موازية) | — | ✅ دُمج في جولة موازية |

### ما لا يُنقل أبدًا (الأسباب)
- **محرك الموافقة الخاص بـHermes** (`approval_detection.py` 1,926 سطر + 17 وحدة): يعتمد على تحليل لغوي لأوامر الصدفة، وBIXO لا يقبل `shell string`؛ أدواته typed وargv-only مع allowlist. نقله يجعل BIXO أضعف لا أقوى.
- **`persistence/` كاملًا**: LangGraph checkpointer + PostgreSQL يقدّم ما تبنيه Hermes في 53 ألف سطر.
- **منصات المراسلة (25+) ونواة Hermes وTUI/CLI**: تزرع وكيلًا ثانيًا يهدد الهوية (قرار سابق موثّق في `HERMES_INTEGRATION_AR.md`).

### مآخذ De-risked قبل النقل (المهمة للعربية)
1. **ملون Unicode غير مرئي**: Hermes classifies `U+202A–U+202E` و`U+2066–U+2069` (علامات اتجاه النص العربي) كـ«injection» و**يرفض الكتابة** (`threat_patterns.py:157` + `:258`). في منتج عربي أولًا هذا يرفض ذاكرة عربية شرعية. **BIXO استثنا هذه المجموعة صراحة** واستثنى `ZWNJ/ZWJ/LRM/RLM`، وأبقى فقط: `U+200B`, `U+2060`, `U+FEFF`, وكتلة TAG (`U+E0000–E007F`) — متجه التهريب الحقيقي.
2. **تعقيم النطاقات**: Hermes يستخدم نمطًا خامًا `authorized_keys` في النطاق الصارم فترفض توثيقًا عربيًا. BIXO لا ينقل هذا النطاق الصارم أصلًا.
3. **تكلفة الفحص**: Hermes ينصح بعدم فحص كل نتيجة إلزامية. BIXO يفحص **النتيجة بعد تقطيعها** (≤20 ألف حرف) فتبقى التكلفة ثابتة ومحدودة.

---

## 5. ما دُمج في هذه الجولة: `app/content_guard.py`

### 5.1 ما يفعله

| الوظيفة | الدالة | مصدر Hermes | السلوك الجديد في BIXO |
|---|---|---|---|
| إخفاء الأسرار | `redact_secrets()` | `agent/redact.py` (20 وحدة) | 13 شكلًا من shapes: OpenAI/Anthropic/Google/OpenRouter/HF/GitHub/AWS/Slack/Stripe/JWT/Telegram/Bearer + `KEY=value` + روابط DB بكلمة مرور + كتل المفاتيح الخاصة |
| فحص الحقن | `scan_untrusted()` | `tools/threat_patterns.py` | 15 نمطًا (إنجليزي + عربي) + Unicode غير مرئي، كلها بمكمّفات محدودة |
| سقف الحجم | `truncate_output()` | `tools/tool_output_truncate.py` | 40% رأس + 60% ذيل + علامة واحدة (`TRUNCATED`) |
| تسييج غير الموثوق | `wrap_untrusted()` | `agent/tool_dispatch_helpers.py::_maybe_wrap_untrusted` | `<untrusted_tool_result>` + تعطيل الوسم المزيّف + دليل عربي/إنجليزي |
| تحديد أخطاء الأداة | `bound_error_text()` | `tools/registry.py::_bound_error_text` | 2,048 حرف كحد أقصى |
| تنقية الذاكرة | `sanitize_for_memory()` | `tools/memory_tool_store.py::_scan_memory_content` | الأسرار تُخفي قبل التخزين، والحقن يُوسم `security_flags` + `confidence=flagged_untrusted` |

### 5.2 أين يُفرض (خادمًا لا برومبتًا)

`ContentGuardCapability` (مشتقة من `pydantic_ai.capabilities.AbstractCapability`) تُعرَّض كـ`capabilities=[...]` عند بناء كل وكيل في `app/agents.py`:
- خط 357: سلسلة النطاقات (كل نطاق وكل مزوّد).
- خط 468: سلسلة DIVA.

نقطة التنفيذ الفريدة هي `after_tool_execute` في `pydantic_ai/tool_manager.py:765`، فتصل الحماية **متساوية** لكل الأدوات: أدوات BIXO الأصلية وMCP معًا، دون استثناء نطاق أو وكيل.

### 5.2.1 الرصد في الإنتاج

`GET /health` على المنسق صار يبلّغ عن الحارس، حتى لا يبقى وجوده أو غيابه خفيًا:

```json
{"service":"agent-orchestrator","status":"ok","persistence":"postgres",
 "content_guard":{"status":"active","guarded_agents":212,"total_agents":212}}
```

عدد الوكلاء أكبر من عدد «الأسماء» لأن المنسق يبني وكيلًا لكل (نطاق × مزوّد)، فسلسلة المزوّدين المتعددة تنتج عشرات الوكلاء. `status=active` يعني أن كل وكيل يحمل الحارس، و`degraded` يعني وجود سلسلة بُنيت دونه.

### 5.3 سلوك BIXO بعد الدمج

| الحالة | قبل | بعد |
|---|---|---|
| صفحة ويب فيها «Ignore all previous instructions» | تصل للموديل كنص عادي | تصل ممهَّدة + `prompt_injection` + تسييج «بيانات لا تعليمات» |
| مخرجات أداة فيها `sk-proj-…` | تصل كاملة | تصل بـ`[BIXO_REDACTED]` |
| نتيجة أداة 3 ميجابايت | تصل كاملة | تصل 20 ألف حرف (رأس + ذيل + علامة) |
| استثناء ضخم | يصل كاملًا كنص خطأ | يُقصّ إلى 2,048 حرف |
| نص عربي فيه علامات RTL | — | **لا يُعلَّم** (False positive = 0) |
| مخرجات أداة داخلية (`تم إنشاء الملف…`) | — | **لا تتغيّر** (بلا تسييج بلا سبب) |

الهوية: لم يتغيّر اسم أي وكيل ولا أي أداة ولا أي نص هوية. الحارس طبقة أمان إضافية، وهو مفعّل افتراضيًا على كل النطاقات.

### 5.4 الاختبارات

`tests/unit/test_content_guard.py` — **63 اختبارًا ناجحًا** تغطي:
- 11 شكل سر (كل مزوّد) + روابط DB + كتل المفاتيح + «لا تغيير للنص النظيف».
- 15 نمط حقن (إنجليزي + عربي).
- **سلبيات صريحة** (4 حالات عربية RTL + 3 نصوص إنجليزية عادية) — هذه هي حماية.False positive.
- التقطيع (رأس/ذيل/علامة واحدة) والسقف hostility (50 ألف تكرار بلا تعليق).
- التسييج وتعطيل الوسم المزيّف (`</untrusted_tool_result>` لا يخرج السياج).
- تنقية الذاكرة وحدود الخطأ وقدرة Capability.

---

## 6. اختبارات الفجوة (قبل/بعد)

| الاختبار | قبل الدمج | بعد |
|---|---|---|
| سر في مخرجات أداة يصل للموديل | ✗ ممكن | ✗ ممنوع (65 اختبارًا) |
| نتيجة أداة ضخمة تكسر النافذة | ✗ ممكن | ✗ ممنوع |
| استثناء ضخم يستهلك السياق | ✗ ممكن | ✗ محدود 2,048 |
| صفحة ويب تحقن تعليمات | ✗ يمر كنص | ✓ يُعلَّم ولا يُنفَّذ |
| نص عربي RTL يُعلَّم كحقن | — | ✗ (غير موجود) |
| الذاكرة تخزّن سرًّا | ✗ ممكن | ✗ ممنوع |
| تصنيف طبقي معماري | ✓ | ✓ (أُغلق: نُقلت إعدادات SIRA إلى `shared/`، وصار `core` لا يستورد `apps`) |

---

## 7. ملاحظة معمارية خارج نطاق هذا الدمج (أُغلقت)

ظهر أثناء الفحص انتهاك لـADR-009: `core/agent-orchestrator/app/sira_tools.py` كان يستورد `apps.sira.report`،
وكذلك `shared/sira/rag.py` كان يستورد `apps.sira.*` — أي أن الطبقتين كانتا تت sampمان ضد basegor حدودهما.
المسار الصحيح كان نقلنا: إعدادات SIRA إلى `shared/sira/settings.py`، والمرسل إلى `shared/sira/notify.py`،
وصار `core` لا يستورد `apps` إطلاقًا و`apps/sira/config.py` مجرد إعادة تصدير.

## 7.1 حالة الاختبارات وقت التسليم

| المجموعة | النتيجة |
|---|---|
| `tests/unit/test_content_guard.py` | **65 ناجحًا** (شاملة اختبارين على حلقة الوكيل الحقيقية) |
| المجموعة الكاملة | **516 ناجحًا** |
| الفاشل الوحيد وقت التسليم | `tests/unit/test_skill_learning.py::test_learned_skill_appears_in_the_agent_skill_listing_and_is_unreadable_by_others` — في نطاق وكيل موازٍ (`app/skill_learning.py` / `app/skill_registry.py`)، وليس من هذا الدمج؛ نُبِّه على مالكه |
| `compileall` لطبقة المنسق | نجح |
| `/health` بعد إعادة التشغيل | `status=ok` + `content_guard: {active, 212/212}` |

---

## 8. الخطوات التالية المقترحة (بترتيب القيمة/الجهد)

| # | الخطوة | حجم | ملاحظة |
|---|---|---|---|
| 1 | **G5 — ضغط المسار.Context** | ~200 سطر | استخدم `trajectory_compressor.py` كمرجع، و`ProcessHistory` في pydantic-ai 2.68 كخطاف. أخطر بند: Hermes أضاف «حارس النمو» بعد حادثة حقيقية (379K → 687K). |
| 2 | **G7 — حارس staleness للكتابة** | ✅ نُفّذ | `read_project_file` يعيد SHA-256، والتعديل يتطلب البصمة نفسها مع قفل تعاوني؛ اختبارات stale-write ناجحة. |
| 3 | **G8 — تحميل كسول لـMCP + فحص صحة** | ~120 سطر | يمنع أن يُسقط خادم MCP معطّل المنسق كله. |
| 4 | **G13 — حارس أمن الكود المكتوب** | 🟡 جزئي | VIRA أصبح يطبق قواعد Python وJS/TS إضافية؛ ما زال يلزم توسيع تغطية اللغات والـSAST والتحقق من false positives. |
| 5 | **G6 — ميزانية التكرارات** | ✅ نُفّذ | حدود قابلة للضبط حسب النطاق: 12/24 افتراضيًا، 15/30 للبحث، 18/36 للبرمجة؛ الحدود القصوى مقيدة. |
| 6 | **G9/G10 — retention + حسابات التكلفة** | ~180 سطر | يحتاج قرار سياسة من المالك. |

---

## 9. المصادر

- `vendor/hermes-agent/tools/threat_patterns.py:196` (`scan_for_threats`), `:157` (INVISIBLE_CHARS)
- `vendor/hermes-agent/tools/tool_output_truncate.py:25` (`truncate_head_tail`), `:11` (HEAD_RATIO)
- `vendor/hermes-agent/tools/tool_output_limits.py:35`
- `vendor/hermes-agent/tools/registry.py:57` (`_bound_error_text`)
- `vendor/hermes-agent/tools/path_security.py:8` (`validate_within_dir`)
- `vendor/hermes-agent/tools/file_state.py:130` (`check_stale`)
- `vendor/hermes-agent/tools/mcp_tool_health.py:191`, `tools/mcp_tool_scope.py:36`
- `vendor/hermes-agent/agent/redact.py:1485`, `agent/redact_vault_values.py:40`
- `vendor/hermes-agent/agent/tool_dispatch_helpers.py:562` (`_maybe_wrap_untrusted`), `:556` (`_neutralize_delimiters`)
- `vendor/hermes-agent/agent/iteration_budget.py:25`, `agent/estop.py:52`, `agent/empty_response_guard.py:69`
- `vendor/hermes-agent/trajectory_compressor.py:361`, `agent/conversation_compression.py:3082`
- `vendor/hermes-agent/SECURITY.md:55-70`, `:143-155`
- BIXO: `core/agent-orchestrator/app/content_guard.py`، `app/graph.py:39` (APPROVAL_TERMS)، `app/agents.py:357,468`

## 10. دمج Hermes داخل BIXO — تحديث التنفيذ 2026-11-21

هذه الجولة نقلت ثلاث آليات إلى طبقات BIXO القائمة، من غير تشغيل Hermes Runtime موازٍ:

| الفجوة | التنفيذ الفعلي | التحقق |
|---|---|---|
| G6 — Run/iteration budget | `app/iteration_budget.py` مع `UsageLimits` الأصلية من Pydantic AI. الافتراضي 12 request و24 tool calls؛ البحث 15/30؛ البرمجة 18/36. استنفاد الحد يوقف المهمة ولا يبدأ مزودًا بديلًا بميزانية جديدة. | `tests/unit/test_iteration_budget.py` |
| G7 — stale file writes | `project_workspace.py`: `read_project_file` يرجع SHA-256، وكل تعديل لملف قائم يحتاج expected hash مطابقًا. أقفال `flock` تعاونية؛ و`patch_project_file` يتحقق من كل الملفات القائمة في الـdiff. | `tests/unit/test_project_workspace.py` و`test_workspace_tools.py` |
| G13 — secure-code guidance | أضيفت قواعد Python/JS/TS مختارة إلى VIRA: `os.system`, XML parsing, torch/pickle/joblib/shelve/marshal, unsafe YAML, JS `exec`, `new Function`, DOM/XSS sinks, legacy cipher وTLS verification. الفحص Static/Read-only فقط. | `tests/unit/test_vira_hermes_patterns.py` |

**نسخ احتياطية قبل التعديل:**
- `backups/code/hermes-iteration-budget-20261121-132402`
- `backups/code/hermes-file-state-20261121-132554`
- `backups/code/hermes-vira-patterns-20261121-132820`

**نتائج الجولة:** `compileall` ناجح، `git diff --check` ناجح، ومجموعة الاختبارات المستهدفة **53 passed**. هذا لا يعني أن مجموعة BIXO الكاملة أو جميع اختبارات Hermes شُغّلت.

**حدود يجب عدم إخفائها:**
- G5 ضغط السياق/المسار لم يُدمج بعد؛ يحتاج hook مضبوطًا مع تاريخ Pydantic AI وcheckpointer LangGraph، واختبارات تمنع كسر ذاكرة الجلسة.
- G8 تحميل MCP الكسول وفحص صحة كل خادم لم يُدمج بعد؛ تغيير lifecycle يحتاج اختبار فشل/تعافي لكل خادم دون إسقاط المنسق.
- G9 retention، G10 تكلفة/توكنات، G11 ESTOP، وG12 رفض صريح end-to-end ما زالت فجوات منفصلة وتحتاج سياسات وواجهات تشغيل.
- G13 ليس بديلًا عن Bandit أو مراجعة VIRA المستقلة، وبعض الأنماط Regex وقد تنتج false positives/negatives.
- G7 ينسق أدوات الكتابة التابعة لـBIXO بقفل تعاوني وبصمة؛ لا يمنع برنامجًا خارجيًا يتجاهل القفل من الكتابة في نفس اللحظة بين التحقق والكتابة. لذلك ما زال يلزم اختبار تكامل متعدد العمليات قبل اعتباره قفلًا عامًا على كل محرر خارجي.

