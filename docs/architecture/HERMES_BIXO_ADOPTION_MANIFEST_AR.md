# خريطة تبنّي Hermes داخل BIXO Hero AI

**آخر مراجعة:** 21 نوفمبر 2026  
**مستودع المرجع المحلي:** `vendor/hermes-agent`  
**المراجعة المحلية:** commit `0284ce17d9bf` (commit محلي غير موسوم tag في الفحص)  
**الهدف:** نقل القدرات المفيدة من Hermes إلى BIXO كآليات متوافقة مع هويته، لا تركيب منصة ثانية بجواره.

---

## 1. النتيجة التنفيذية

Hermes Agent مشروع وكيل عام واسع. جرد شجرة النسخة المحلية أظهر نحو **27,249 ملفًا** (منها **12,765 ملف Python**) بحجم ملفات إجمالي يقارب 256.5 MB قبل احتساب اختلافات مساحة Git والبيانات. مكوّناته تشمل `agent/`, `tools/`, `plugins/`, `gateway/`, `skills/`, `optional-skills/`, `persistence/`, `hermes_cli/`, `tui_gateway/`, `apps/desktop/`, `web/`, `cron/`, `acp_adapter/`, `evals/` واختبارات وموقع توثيق.

BIXO مختلف في الغرض: منصة شخصية متعددة الوكلاء، بهوية مركزية وتوزيع أدوار، وذاكرة PostgreSQL/pgvector، وLangGraph checkpointer، وPydantic AI runtime، وMCP وواجهة Telegram/Web. بالتالي النسخ الحرفي لكل ملفات Hermes إلى Runtime BIXO ليس دمجًا؛ بل سيخلق نواة ثانية، مخزن حالة ثانيًا، دورة موافقات ثانية، Gateway ثانيًا وتعارضًا في الهوية والصلاحيات.

**قرار الدمج:** نستخدم Hermes كمصدر هندسي مرجعي، وننقل كل قدرة مفيدة عبر طبقات BIXO القائمة: capability أو tool أو skill أو MCP adapter أو plugin داخلي محدود. القدرات المتكررة تُعاد الاستفادة من تنفيذ BIXO الحالي، والقدرات غير المتوافقة أو التي تتطلب صلاحيات جديدة تُستبعد أو تؤجل مع سبب واضح.

## 2. جرد Hermes الذي تمت مراجعته

| المكوّن | عدد الملفات في الشجرة المحلية | مجال المسؤولية |
|---|---:|---|
| `agent/` | 478 | دورة حياة الوكيل، الرسائل، الأدوات، الضغط، حدود التكرار |
| `tools/` | 405 | أدوات النواة ومساندات التشغيل والأمان |
| `plugins/` | 553 | توصيل وظائف اختيارية عبر واجهات plugins |
| `gateway/` | 414 | منصات المراسلة والتوجيه والبث |
| `skills/` | 304 | مهارات مدمجة قابلة للاكتشاف |
| `optional-skills/` | 819 | مهارات اختيارية ومجتمعية |
| `persistence/` | 169 | تخزين المحادثات والحالة |
| `hermes_cli/` | 897 | CLI والأوامر وإدارة الجلسات والإعدادات |
| `tui_gateway/` | 131 | واجهة TUI وتكامل JSON-RPC |
| `cron/` | 63 | الجدولة والمهام الدورية |
| `acp_adapter/` | 22 | تكامل محررات عبر ACP |
| `evals/` | 343 | تقييمات واختبارات أداء وسلوك |
| `apps/` | 5,116 | تطبيقات سطح المكتب وواجهات مرتبطة |
| `plugin-catalog/` | 2,516 | كتالوج إضافات |

الأعداد مقاسة من الملفات الموجودة في الشجرة المحلية، وقد تتداخل أدوار بعض الملفات. لا تعني الأعداد أن كل Plugin أو Skill موثوق أو مناسب للتشغيل على Fedora.

## 3. خريطة التوافق مع BIXO

| قدرة Hermes | ما يقابلها في BIXO | قرار التبنّي |
|---|---|---|
| Agent loop / model tool calls | `app/agents.py`, Pydantic AI, `app/graph.py` | **موجود بالفعل**؛ لا ننشئ loop ثانية. ننقل فقط ضوابط محددة مثل UsageLimits. |
| Tool registry / toolsets | `agent_registry.py`, `DOMAIN_TOOLSET_ALLOWLIST`, MCP toolsets | **موجود بالفعل**؛ الحفاظ على allowlist لكل تخصص وإضافة الأدوات من خلال التسجيل القائم. |
| Content fencing / redaction / truncation | `app/content_guard.py` و`ContentGuardCapability` | **مدمج مسبقًا** على وكلاء المنسق؛ لا ننسخ منظومة Hermes الثانية. |
| Run/iteration budget | `app/iteration_budget.py` | **مدمج في هذه الجولة** باستخدام Pydantic AI `UsageLimits`. |
| File staleness guard | `app/project_workspace.py` | **مدمج في هذه الجولة** مع SHA-256 ومقارنة نسخة الملف وقفل تعاوني. |
| Secure coding guidance | `app/vira_security.py` | **مدمج جزئيًا** بقواعد Python وJS/TS إضافية في VIRA. |
| Skills | `vendor/hermes-agent/skills` مع `app/skill_registry.py` | **تكامل قائم**: 40 مهارة Hermes موجودة ومفعّلة على Fedora. أسماء Apple الأربعة غير موجودة حاليًا في vendor وممنوعة بالـmanifest. |
| Local and learned skills | `skills/skills_catalog.json`, `skill_learning.py` | **تكامل قائم**: 6 محلية و6 متعلّمة؛ التفعيل يخضع للمالك والتخصص والتوافق. |
| Semantic memory | `shared/sira/rag.py`, `app/memory.py`, PostgreSQL/pgvector | **إعادة استخدام BIXO**؛ لا نستبدلها بـSQLite persistence الخاص بـHermes. |
| Conversation recall | `shared/session_search/` و`app/session_search.py` | **موجود بالفعل**؛ بحث مفهرس في محادثات BIXO، مستقل عن ذاكرة المعرفة. |
| Durable task state / checkpointer | LangGraph + PostgreSQL | **إعادة استخدام BIXO**؛ لا ننقل persistence كاملة ولا ننشئ قاعدة جلسات ثانية. |
| Subagents / delegation | BASILLIO + `agent_registry.py` + SIRA task pipeline | **موجود جزئيًا**؛ تطوير task-control plane يمر بمهمة مستقلة، ولا نستنسخ Hermes delegation runtime. |
| Approval daemon | `must_require_approval`, LangGraph interrupt، موافقات Telegram | **نحتفظ ببوابة BIXO**؛ لا ننقل محلل shell approval الخاص بـHermes لأن BIXO يستخدم أدوات typed وargv allowlist. |
| MCP | `mcp_servers.json`, domain allowlists | **موجود بالفعل**؛ المطلوب تحسين lazy loading/health وليس تشغيل MCP runtime آخر. |
| Web research / browser | `fetch_tools.py`, `web_research` MCP | **موجود جزئيًا**؛ لا نمنح Hermes browser/login capabilities بشكل عام. كل مصدر وأداة تخضع لحدود BIXO. |
| Messaging gateway | Telegram private bot وWeb chat | **نحتفظ ببوابات BIXO**؛ لا ننسخ 25+ adapters أو Telegram gateway آخر. |
| CLI / TUI / Desktop / Dashboard | BIXO Web/Telegram وأدوات التحكم المعتمدة | **لا تنقل كحزم كاملة**؛ لا حاجة لواجهة تشغيل ثانية أو مستخدم ثانٍ أو إعدادات Hermes مستقلة. |
| Cron / scheduler | `services/scheduler`, `apps/automation` | **موجودة جزئيًا**؛ لا نشغل Hermes cron جنبًا إلى جنب قبل توحيد task ownership والجدولة. |
| ACP | غير أساسي حاليًا في تجربة المالك | **مؤجل** حتى تظهر حاجة صريحة لمحرر/IDE وتُحدد حدود الهوية. |
| Tool-output budgets/context compression | `content_guard`, Pydantic AI history, LangGraph state | **G5 مؤجل**؛ يحتاج دمجًا مع تاريخ المحادثة والـcheckpointer واختبارات عدم فقد السياق. |
| MCP lazy loading/health | BIXO MCP loader | **G8 مؤجل**؛ يحتاج اختبارات startup/degraded/reconnect لكل خادم. |
| Session retention | PostgreSQL + ملفات أرشيف المحادثات | **G9 مؤجل** لعدم وجود سياسة احتفاظ يحددها المالك. |
| Token/cost accounting | provider routing وtrajectory evaluation | **G10 مؤجل** لحين ضبط الأسعار ومصادر بيانات التكلفة لكل مزود. |
| ESTOP | موافقات BIXO/خدمات systemd | **G11 مؤجل** ويحتاج قرارًا دقيقًا عن المهام الجارية مقابل الجديدة. |
| Explicit refusal state | LangGraph/AgentOutput | **G12 مؤجل** حتى يتوحد الرفض عبر الوكلاء والقنوات والـtask pipeline. |

## 4. مهارات Hermes والتوافق مع Fedora

- عدد مهارات Hermes المفهرسة: **44**.
- المهارات النشطة المتوافقة مع Fedora: **40**.
- المهارات المحجوبة: `apple-notes`, `apple-reminders`, `findmy`, `imessage`، لأنها تعتمد على منظومة Apple ولا تصلح لمضيف Fedora الحالي.
- مهارات BIXO المحلية: **6**.
- مهارات التعلم/الخبرة: **6**.
- إجمالي المهارات المسجلة في الكتالوج: **56**، مع مراعاة أن مهارة تحليل Thndr كانت تنتظر Investment MCP وقت الفحص، لذلك عدد المهارات المسجلة لا يساوي عدد القدرات النشطة فعليًا.
- الملكية والتوزيع في `skills/skills_catalog.json`، وتوافق النظام في `skills/host_compatibility.json`؛ لا نكرر ملفات المهارات ولا نسمح للمهارة أن تتجاوز تخصص أو صلاحيات وكيلها.
- سجلات `origin=experience` لا تثبت أن المهارة جُمعت من الإنترنت. يجب الاحتفاظ بمصدر/منشأ كل مهارة وعدم نسبتها إلى SIRA أو مصدر ويب بلا دليل.

## 5. ما تم تنفيذه في 21 نوفمبر 2026

### 5.1 G6 — ميزانية تشغيل الوكيل

ملف `core/agent-orchestrator/app/iteration_budget.py` يحدد سقفًا صريحًا لعدد ردود النموذج واستدعاءات الأدوات لكل تشغيل، باستخدام `pydantic_ai.UsageLimits` الأصلي. الإعدادات قابلة للتغيير ضمن حدود عليا مقيدة. عند استنفاد الحد، يعاد رد يوضح توقف التشغيل ولا يجرب مزودًا آخر بميزانية جديدة.

### 5.2 G7 — منع الكتابة فوق ملف قديم

`read_project_file` يعيد بصمة SHA-256. أدوات الكتابة والتعديل والإلحاق والحذف والنقل تتطلب نفس البصمة للملفات الموجودة. `patch_project_file` يطلب خريطة بصمات للملفات المستهدفة القائمة. أقفال `flock` تنسق الكتابات التي تستخدم أدوات BIXO نفسها؛ لا تمنع محررًا خارجيًا يتجاهل الأقفال، لذلك تظل اختبارات التكامل المتعدد العمليات مطلوبة.

### 5.3 G13 — تقوية ماسح VIRA

أضيفت قواعد Static مختارة لشفرة Python وJavaScript/TypeScript في ماسح VIRA. الماسح لا يشغّل المحتوى ولا ينفذ PoC ولا يثبت اعتماديات. القواعد Regex/Static وقد تتطلب تحققًا بشريًا لتقليل false positives والـfalse negatives؛ هي ليست شهادة خلو من الثغرات.

### 5.4 الاختبارات

آخر مجموعة مستهدفة في هذه الجولة: **53 اختبارًا ناجحًا** شملت `iteration_budget`, `project_workspace`, `workspace_tools`, `vira_hermes_patterns`, `niro`, `niro_agent`. `compileall` و`git diff --check` نجحا. لم تُشغّل مجموعة Hermes CI كاملة أو مجموعة BIXO الكاملة في هذه الجولة.

النسخ الاحتياطية للتغييرات الثلاثة:
- `backups/code/hermes-iteration-budget-20261121-132402`
- `backups/code/hermes-file-state-20261121-132554`
- `backups/code/hermes-vira-patterns-20261121-132820`

## 6. التراخيص وسلسلة التوريد

لا ننقل Plugin أو Skill أو أداة من Hermes قبل معرفة الترخيص والاعتماديات ومصدرها وسلوكها والملفات التنفيذية التي تستدعيها. ملف قواعد الأمن في Hermes يتضمن تنبيهًا إلى أن بعض الأنماط منقولة من `anthropics/claude-plugins-official` تحت Apache-2.0؛ عند إعادة توزيع adaptations يجب الاحتفاظ بالإسناد وإشعار الترخيص المناسبين. وجود ملفات في `vendor/` لا يجعلها آمنة للتشغيل تلقائيًا.

المهارات المجتمعية وMCPs الخارجية تُعامل ككود غير موثوق حتى مراجعتها. لا تنزيل أوزان نماذج، ولا تثبيت Plugins، ولا تشغيل scripts من الإنترنت تلقائيًا.

## 7. مراحل الاستكمال

1. G5: تصميم ضغط تاريخ الأداة/السياق فوق Pydantic AI وLangGraph، ثم اختبارات على جلسات عربية طويلة مع قياس فقد المعلومات.
2. G8: تحميل MCP تدريجي مع health state لكل خادم، والقدرة على degradation/reconnect دون إسقاط orchestrator.
3. G10: سجل token/cost per run ومزود/نموذج، مع مصادر أسعار موثقة ووسم واضح للتكلفة غير المتاحة.
4. G9: اقتراح سياسة احتفاظ واسترجاع/حذف وأرشفة قبل أي حذف دوري للبيانات.
5. G11: إيقاف استقبال أعمال جديدة مع ترك الجاري ينتهي أو إلغائه وفق سياسة يوافق عليها المالك.
6. G12: نتيجة رفض موحدة تسري على الوكيل والمنسق وTelegram/Web والمهام المؤجلة.
7. توسيع G13: قواعد إضافية بمصادر موثقة، AST-based checks، اختبار false positives/negatives، ثم مراجعة VIRA مستقلة.
8. اختبار تكامل شامل: صلاحيات كل وكيل، عدم تسرب DIVA، عدم تجاوز allowlists، عدم إعادة ضبط الميزانية بالـfallback، واستعادة الجلسات بعد restart.

## 8. تعريف الانتهاء

لا تُعلن عملية «دمج Hermes بالكامل» مكتملة لمجرد نسخ الأدوات أو فهرسة المهارات. يكتمل التبنّي عندما يكون لكل قدرة في جرد Hermes قرار موثق (موجودة بالفعل / منقولة / متكيفة / غير متوافقة / مستبعدة / مؤجلة)، ومسار BIXO واحد واضح لتشغيلها، وملكية أداة وصلاحية واختبار قبول ومصدر/ترخيص عند الحاجة. تبقى هوية BIXO وبيانات المالك ومخازنه وبوابة موافقاته هي المصدر الوحيد للحقيقة.


## تحديث توحيد BASILLIO Runtime — 2026-11-21

- نقطة الدخول `/v1/basillio/run` تدخل BASILLIO دائمًا على `communications` كـsupervisor بدل تنفيذ وكيل متخصص مباشرة.
- BASILLIO لديه `delegate_to_specialist` و`list_specialists` ويستطيع تفويض BIXO وNIRO وVIRA وSIRA وDIVA وWAVICA وFINO وTIRO، بحد أقصى 5 عمليات تفويض في الدورة، وميزانية إخراج لا تقل عن 1024 token.
- التفويض يمر بفحص ESTOP وبفحص الموافقات قبل تشغيل الوكيل؛ المهام التي تتطلب موافقة لا تُنفذ.
- ESTOP محفوظ في `~/.local/state/bixoheroai/estop.json` ويمنع التشغيلات والتفويضات الجديدة، ويرسل إلغاءً لطلبات Agent HTTP النشطة عبر BASILLIO/BIXO/DIVA/NIRO. لا يضمن قتل subprocess منفصل ولا يوقف n8n/FlowPlan خارج المنسق.
- كل الوكلاء يستخدمون سياسة رفض موحدة على مستوى التعليمات؛ ليست بديلًا عن حدود النظام والصلاحيات.
- ضغط السياق يحافظ على الطلب الحالي ويحدّ السياق المسترجع، وContentGuard يقص مخرجات الأدوات مع ميزانية إجمالية 48,000 حرف لتاريخ نتائج الأدوات لكل تشغيل. BIXO لا يحمل سجل Hermes الخام بين الطلبات؛ استرجاع الجلسات يمر عبر ذاكرة BIXO.
- MCP toolsets مربوطة بتخصصات محددة واتصالاتها lazy عند تشغيل الوكيل؛ `/v1/mcp/health` يفحص جاهزية الملف التنفيذي والمجلد وحالة الاتصال، وليس ضمان نجاح كل استدعاء.
- `bixo_run_usage` يسجل tokens واستدعاءات الأدوات، ويصنف المحلي/free كصفر API cost، ويترك الأسعار غير المعروفة NULL.
- سياسة الاحتفاظ: 365 يومًا كهدف للجلسات وusage/trajectories مع archive-first، والحذف الآلي معطل حتى مراجعة مخطط checkpoint وموافقة المالك. Basil Memories والـcheckpoints لا تُحذف تلقائيًا.
- أسماء Apple الأربعة أضيفت صراحة إلى `skills/host_compatibility.json`. لم توجد ملفات `SKILL.md` فعلية بهذه الأسماء في نسخة vendor الحالية؛ لذلك لم نحذف ملفات غير موجودة، وسيمنع الفهرس تفعيلها مستقبلًا.
