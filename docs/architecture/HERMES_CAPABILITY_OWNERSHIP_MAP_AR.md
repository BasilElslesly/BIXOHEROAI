# خريطة ملكية قدرات Hermes داخل BIXO Hero AI

**تاريخ المراجعة:** 21 نوفمبر 2026

القاعدة: كل قدرة لها مالك تشغيلي واحد، وقد تتعاون معها وكلاء آخرون دون إنشاء وكيل جديد.

| قدرة Hermes | المالك داخل BIXO | المشاركون | الحالة / القرار |
|---|---|---|---|
| Agent loop / supervisor / task planning | BASILLIO | كل الوكلاء | يجري توحيدها في Runtime BASILLIO؛ نقطة الدخول أصبحت supervisor-first. |
| Provider/model selection and fallback | BASILLIO (runtime policy) | BIXO (coding), NIRO (evaluation) | موجودة في model_router وOpenCode؛ المجاني/المحلي مفضل، والتكلفة غير المؤكدة لا تُحسب صفرًا. |
| Tool registry and tool execution | BIXO | NIRO، VIRA | MCP allowlist حسب التخصص؛ لا ننسخ Registry Hermes. |
| Coding, terminal and project sandboxes | BIXO | VIRA review، NIRO architecture | BIXO مسؤول عن التنفيذ؛ لا نحتاج وكيل terminal منفصل. |
| Security, approvals and refusal | VIRA للأمن؛ BASILLIO للموافقة | BIXO للتنفيذ | VIRA تقيم وتعيد الاختبار، BASILLIO يعتمد، BIXO يصلح. |
| Knowledge research and source quality | SIRA | NIRO review، BASILLIO approval | موجود في SIRA/RAG/learning. |
| Semantic memory and user knowledge | BASILLIO للذاكرة الموحدة؛ SIRA للمعرفة | كل الوكلاء | Basil Memories + pgvector + session search؛ لا نضيف Honcho الآن لتجنب ازدواجية نموذج المستخدم. |
| Skill catalog and skill learning | SIRA (curation) | مالك التخصص، BASILLIO governance | كتالوج واحد، مالك واحد لكل مهارة، ومنع Apple-only على Fedora. |
| Session persistence and recall | BASILLIO (session identity) | SIRA (knowledge curation) | PostgreSQL/LangGraph + session search؛ لا ننقل Hermes SQLite. |
| Context compression and tool-output history | BASILLIO runtime | كل الوكلاء | حدود prompt + ContentGuard؛ ضغط raw message history الطويل غير مطلوب حاليًا لأن كل API call يبدأ run جديدًا. |
| MCP integrations and health | BIXO (integration owner) | NIRO (architecture), VIRA (security) | toolsets lazy حسب التخصص؛ health endpoint ينفذ initialize/list_tools read-only. |
| Scheduling / cron / unattended jobs | NIRO (automation owner) | BASILLIO (approval/coordination), BIXO (implementation) | لا نحتاج وكيل Scheduler مستقل؛ الجدولة خدمة وليست شخصية وكيل. |
| Telegram/Web channel routing | BASILLIO | DIVA للوسائط | القنوات واجهات؛ لا نحتاج نسخ Hermes Gateway متعدد المنصات الآن. |
| Voice, image, video and audio | DIVA | WAVICA (marketing brief) | التخصص واضح وموجود في media layer. |
| Accounting / ledger | FINO | BIXO (integration), VIRA (controls) | FINO هو المالك الوحيد؛ لا WAVICA ولا POS القديم. |
| Markets / trading / portfolio | TIRO | SIRA (research sources), BASILLIO (approval) | TIRO هو المالك الوحيد للتحليل؛ الأوامر الحقيقية تظل موافقة المالك. |
| Marketing / sales / e-commerce | WAVICA | DIVA (creative), FINO (financial reporting) | الملكية واضحة؛ لا ننقل المحاسبة إلى WAVICA. |
| Browser and public web research | SIRA (research) | NIRO (technical integration), VIRA (security) | البحث العام موجود؛ التصفح المسجل الدخول/التحكم بحسابات خارجية غير مفعّل ولا نمنحه تلقائيًا. |
| Plugins and external skill supply chain | NIRO (technical evaluation) | VIRA (security), BIXO (integration) | لا تثبيت تلقائي؛ مراجعة المصدر والترخيص والاعتماديات أولًا. |
| ACP/IDE integrations | BIXO | NIRO (architecture), VIRA (security) | لا وكيل جديد؛ ميزة تطويرية مؤجلة حتى الحاجة. |
| RL training / trajectory datasets | SIRA (research/evaluation) | BIXO (pipeline), BASILLIO (governance) | trajectory evaluation موجود جزئيًا؛ لا يوجد تدريب أوزان محلي تلقائي. |
| Multi-platform adapters (Discord/WhatsApp/Slack/etc.) | BASILLIO (channel strategy) | BIXO (integration), VIRA (security) | غير مطلوبة الآن؛ Telegram/Web الحاليان كافيان. |
| Remote execution backends (SSH/Modal/Daytona/Vercel) | BIXO | NIRO (design), VIRA (security) | غير مفعلة؛ نستخدم بيئة Fedora/المشاريع المعزولة. لا ننقلها بلا حاجة وحدود عزل واضحة. |

## هل نحتاج وكيلًا جديدًا؟

**لا أوصي بإضافة وكيل عاشر حاليًا.** القدرات التي تبدو بلا مالك يمكن تغطيتها بتكليف واضح داخل الوكلاء التسعة: الجدولة لـNIRO، إدارة القنوات والمهام لـBASILLIO، IDE/ACP والـplugins لـBIXO، تقييم الأمان لـVIRA، وتقييم المعرفة/التجارب لـSIRA. إنشاء وكيل جديد الآن سيكرر أدوارًا موجودة ويزيد نقاط التنسيق.

## وظائف لا ننقلها حاليًا

1. Hermes Desktop/TUI/CLI/Gateway المستقل: واجهات تشغيل إضافية لا تخدم هدف كيان BIXO الواحد.
2. عشرات منصات المراسلة: نؤجلها إلى أن توجد حاجة تشغيلية فعلية.
3. Honcho user modeling: Basil Memories يغطي الحالة الحالية؛ نحتاج إثبات فجوة قبل إضافة مخزن شخصي آخر.
4. Remote terminal backends: لا نضيف SSH/Modal/Daytona/Vercel قبل threat model وbudget وisolation tests.
5. RL weight training: ذاكرة BIXO والمهارات المتعلمة تحسن الاسترجاع والسلوك، لكنها لا تدرب أوزان Qwen تلقائيًا. تدريب الأوزان يحتاج dataset نظيفًا وGPU وتجارب منفصلة.
