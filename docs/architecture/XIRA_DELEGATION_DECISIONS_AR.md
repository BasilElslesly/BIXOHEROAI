# قرارات تفويض XIRA — كل بند ووجهته وموافقته أو رفضه

**التاريخ:** 2026-11-21
**القرار:** باسل (المالك)
**السجل الحاكم:** `core/agent-orchestrator/config/xira_registry.json` — الحقل `decision` في كل بند يحمله XIRA
**خريطة الملكية المتوافقة:** `skills/skills_catalog.json`
**الكود:** `core/agent-orchestrator/app/xira_registry.py` (`decision_of` / `items_without_decision` / `summary.by_verdict`)
**الاختبارات:** `tests/unit/test_xira_registry.py::TestOwnerDecisions`

## القاعدة المطبَّقة

- XIRA **حاضن مؤقت لا مالك**: يحفظ البند، ويُسجَّل قرار المالك في وجهته، لكن **لا ينتقل البند** حتى يُدمج فعليًا، ثم يُستَوطَن عبر `settle_xira_item` (Basil Memories، قابل للتدقيق).
- لذلك: `decision.verdict` = موافقة/رفض، و`decision.target_owner` = الوكيل المفَوَّض إليه عند الموافقة. أما `status` فيظل `held` حتى الدمج الحقيقي، فلا يُدَّعى دمج لم يحدث.
- الرفض **بسبب مكتوب**، لا بإسقاط صامت؛ والنص الأصلي للمهارة يبقى في `vendor/hermes-agent` مرجعًا تاريخيًا.
- كل موافقة تحمل بوابة إن كان البند يمسّ فعلًا خارجيًا أو غير قابل للعكس: الموافقة على **القدرة** ليست موافقة على **التنفيذ**.

## القرارات — 26 بندًا (19 موافقة، 7 رفض)

| # | البند | النوع | ما يفعله | القرار | الوجهة | شرط/بوابة |
|---|---|---|---|---|---|---|
| 1 | `evm` | مهارة | عميل EVM للقراءة فقط: محافظ، رموز، غاز عبر 8 شبكات | ✅ موافقة | **TIRO** | قراءة فقط؛ لا توقيع معاملات |
| 2 | `hyperliquid` | مهارة | بيانات سوق Hyperliquid وسجل الحساب ومراجعة الصفقات | ✅ موافقة | **TIRO** | التنفيذ الحقيقي خلف بوابة الموافقة |
| 3 | `solana` | مهارة | استعلام محافظ ورموز ومعاملات وNFT على Solana بالدولار | ✅ موافقة | **TIRO** | قراءة فقط |
| 4 | `one-three-one-rule` | مهارة | موجز قرار 1-3-1: مشكلة، ثلاثة خيارات، اختيار واحد | ✅ موافقة | **BASILLIO** | لا فعل خارجي |
| 5 | `adversarial-ux-test` | مهارة | تمثيل مستخدم عدائي لاستخراج نقاط ألم في تجربة الاستخدام | ✅ موافقة | **BIXO** | QA؛ DIVA تصلح التصميم عند الحاجة |
| 6 | `agentmail` | مهارة | صندوق بريد للوكيل عبر AgentMail CLI | ✅ موافقة | **BASILLIO** | الإرسال بموافقة؛ المفاتيح في مخزن الأسرار |
| 7 | `minecraft-modpack-server` | مهارة | استضافة سيرفر Minecraft معدَّل (CurseForge/Modrinth) | ❌ رفض | — | خارج نطاق المنتج |
| 8 | `pokemon-player` | مهارة | لعب Pokémon عبر محاكي بلا واجهة وقراءة الذاكرة | ❌ رفض | — | خارج نطاق المنتج |
| 9 | `fitness-nutrition` | مهارة | تخطيط تمارين وسعرات ومؤشرات جسم عبر wger/USDA | ✅ موافقة | **BASILLIO** | حياة المالك؛ لا فعل خارجي |
| 10 | `neuroskill-bci` | مهارة | قراءة حالة إدراكية/مزاجية حيّة من NeuroSkill BCI | ❌ رفض | — | بيانات حيوية حساسة + جهاز؛ يُراجع بطلب مالك صريح |
| 11 | `stripe-link-cli` | مهارة | مدفوعات بالبطاقات عبر Stripe Link مع موافقات | ❌ رفض | — | فعل مالي غير قابل للعكس بلا قرار مالك |
| 12 | `stripe-projects` | مهارة | تجهيز خدمات SaaS ومزامنة بيانات الاعتماد | ❌ رفض | — | إنشاء أسرار وفواتير بلا قرار مالك |
| 13 | `openhue` | مهارة | تحكم بإضاءة Philips Hue: مشاهد، غرف، مجموعات | ✅ موافقة | **BASILLIO** | بيئة المالك؛ قابل للعكس |
| 14 | `reddit-reading` | مهارة | قراءة Reddit: مجتمعات، بحث، خيوط، مستخدمون | ✅ موافقة | **WAVICA** | قراءة فقط |
| 15 | `email-inbox-triage` | مهارة | فرز البريد: أولوية الخيوط وصياغة ردود آمنة | ✅ موافقة | **BASILLIO** | الإرسال بموافقة صريحة |
| 16 | `himalaya` | مهارة | عميل IMAP/SMTP من الطرفية | ✅ موافقة | **BASILLIO** | وسيط محلي؛ الاعتمادات خارج المستودع |
| 17 | `xurl` | مهارة | X/Twitter عبر xurl CLI: بحث، نشر، DM، وسائط | ✅ موافقة | **WAVICA** | النشر والـDM خلف بوابة الموافقة |
| 18 | `blocked-page-recovery` | مهارة | استرجاع صفحة فاشلة: 403/429، جدار دفع، WAF | ✅ موافقة | **SIRA** | يخدم جمع المصادر والتحقق |
| 19 | `config_backends` | إضافة | سجل موصلات يذكر حالة كل خدمة بأسماء المتغيرات | ✅ موافقة | **BIXO** | **دُمج فعلًا** في `app/connectors.py` |
| 20 | `cron_providers` | إضافة | مزوّدو جدولة (chronos) للمهام الدورية | ✅ موافقة | **NIRO** | NIRO يجدول وBIXO ينفّذ |
| 21 | `dashboard_auth` | إضافة | مصادقة لوحة التحكم: جلسات، رموز، مستضاف ذاتيًا | ✅ موافقة | **VIRA** | تُفرَض في الخادم؛ BIXO ينفّذ |
| 22 | `disk-cleanup` | إضافة | تتبع وتنظيف ملفات مؤقتة لاختبارات وجلسات | ❌ رفض | — | خارج نطاق المنتج؛ التنظيف مسؤولية الجلسة |
| 23 | `google_meet` | إضافة | حضور Meet، تفريغ نصي، والنطق داخل المكالمة | ✅ موافقة | **BASILLIO** | اعتماد Workspace؛ الانضمام فعل خارجي بموافقة |
| 24 | `hermes-achievements` | إضافة | شارات وإنجازات للوحة Hermes | ❌ رفض | — | زخرفة لا تخدم وكيلًا ولا قرارًا |
| 25 | `platforms` | إضافة | 26 منصة مراسلة (Discord، Slack، Signal، …) | ✅ موافقة | **BASILLIO** | فتح منصة محددة بقرار مالك + مراجعة هجوم من VIRA |
| 26 | `teams_pipeline` | إضافة | خط أنابيب اجتماعات Teams عبر Microsoft Graph | ✅ موافقة | **BASILLIO** | تسجيل تطبيق Entra؛ الانضمام بموافقة |

## التوزيع الناتج على الوكلاء

| الوكيل | عدد البنود | البنود |
|---|---|---|
| **BASILLIO** | 9 | one-three-one-rule, agentmail, fitness-nutrition, openhue, email-inbox-triage, himalaya, google_meet, platforms, teams_pipeline |
| **TIRO** | 3 | evm, hyperliquid, solana |
| **BIXO** | 2 | adversarial-ux-test, config_backends |
| **WAVICA** | 2 | reddit-reading, xurl |
| **SIRA** | 1 | blocked-page-recovery |
| **NIRO** | 1 | cron_providers |
| **VIRA** | 1 | dashboard_auth |
| **XIRA (رفض)** | 7 | minecraft-modpack-server, pokemon-player, neuroskill-bci, stripe-link-cli, stripe-projects, disk-cleanup, hermes-achievements |

**المجموع:** 9 + 3 + 2 + 2 + 1 + 1 + 1 + 7 = 26 بندًا؛ منها 19 موافقة و7 رفض.

## ما لم يُقرَّر بعد (مفتوح للمالك)

- `plugin:platforms` موافَق عليها كقدرة، لكن **أي منصة تُفتح أولًا** قرار مالك لم يُتخذ.
- `plugin:google_meet` و`plugin:teams_pipeline` موافَق عليهما، والمانع **اعتمادات خارجية** (Workspace / Entra) لا كود.
- `skill:neuroskill-bci` مرفوض الآن بسبب حساسية البيانات والجهاز؛ يُعاد فتحه فقط بطلب مالك صريح.
- `skill:stripe-*` مرفوضان؛ أي مسار مالي مستقبلي يحتاج ADR مستقلًا بحدود مبلغ وموافقة محددة قابلة للتدقيق.

## الحالة التقنية

- الاختبارات: `tests/unit/test_xira_registry.py` + `test_skill_registry.py` + `test_agent_registry.py` + `test_hermes_unification.py` = **53 ناجحًا، صفر فاشل** (2026-11-21).
- `summary()` يعيد الآن `by_verdict` (approve/reject/undecided) و`undecided_count`؛ `items_without_decision()` يجب أن يبقى فارغًا لهذا السجل.
- لم يُغيَّر `status` لأي بند: البنود المرفوضة تبقى `held` (محفوظة تاريخيًا)، والموافَق عليها تبقى `held` حتى الدمج الفعلي ثم الاستيطان.
