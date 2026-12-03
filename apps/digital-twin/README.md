# BIXO Hero AI — Digital Twin of Basil

**الحالة:** تأسيس معماري موثق؛ التنفيذ الوظيفي الكامل لم يكتمل بعد  
**تاريخ التحقق:** 2026-11-26  
**المالك وصاحب القرار النهائي:** باسل

## 1. الهدف

تحويل BIXO Hero AI إلى مساعد رقمي تشغيلي يمثل هوية المالك وسياق حياته وأعماله وأهدافه وقراراته، ويستطيع التخطيط والتحليل والتنسيق والتنفيذ المفوض، مع بقاء المالك صاحب القرار النهائي.

هذا Digital Twin مساعد للقرار والتنفيذ، وليس نسخة بشرية واعية أو بديلًا عن حكم المالك. لا يجوز للنظام اختلاق معرفة غير موجودة أو الادعاء بأنه يعرف معلومة لم تُوثق أو يتحقق منها.

## 2. الهيكل المعتمد للوكلاء

| الوكيل | المسؤولية |
|---|---|
| BASILLIO | المدير التنفيذي الشخصي، إدارة الحياة والأهداف والمواعيد، تنسيق الوكلاء والموافقات |
| BIXO | التنفيذ والبرمجة وتشغيل البنية التقنية |
| NIRO | هندسة الحلول والأتمتة والتكاملات ومراجعة الجودة التقنية |
| SIRA | البحث والتحقق وإدارة المعرفة والتعلم |
| VIRA | الأمن السيبراني ومراجعة الصلاحيات والثغرات |
| WAVICA | التسويق والنمو والمبيعات والتجارة الإلكترونية |
| DIVA | التصميم والصور والفيديو والمحتوى الإبداعي |
| TIRO | تحليل الأسواق والاستثمار والتداول |
| FINO | المحاسبة والإدارة المالية والتدفقات النقدية |

لا تُنشأ نسخ إضافية من هؤلاء الوكلاء. الوكلاء التسعة مسجلون حاليًا في سجل النظام وحالتهم active، لكن حالة active لا تعني أن كل أداة أو تكامل خارجي متاح أو مختبر.

## 3. مكونات Digital Twin

1. **Identity Profile:** هوية المالك وتفضيلاته وأسلوب العمل والقيم والأهداف.
2. **Life Timeline:** الأحداث والقرارات والتغييرات المهمة بترتيب زمني.
3. **Conversation Archive:** النصوص الأصلية للمحادثات مع مصدرها وتاريخها ومعرفها.
4. **Structured Memory:** حقائق وتفضيلات ومشروعات وقرارات ومهام مستخلصة من المحادثات.
5. **Knowledge Base:** أبحاث ومراجع ومصادر موثوقة.
6. **Operating State:** حالة الأعمال والمهام والالتزامات والمشروعات والمحفظة عند ربط مصادرها.
7. **Decision Policies:** ما يمكن تنفيذه تلقائيًا وما يحتاج موافقة المالك.
8. **Feedback Loop:** تسجيل تصحيحات المالك ونتائج التنفيذ وتحديث المعرفة بعد المراجعة.

## 4. نطاقات الذاكرة وتصنيف البيانات

النظام مخصص لمالك واحد على جهازه؛ لا حاجة لبناء عزل متعدد المستخدمين أو منظومة صلاحيات ثقيلة بين أشخاص مختلفين. تبقى المجالات التالية تصنيفات منطقية لتحسين البحث وتوجيه السياق، وليست حدود خصوصية بين مستخدمين.

يظل مطلوبًا حماية مفاتيح API وكلمات المرور، وتأكيد المالك قبل التحويلات المالية والتداول الحي والنشر والحذف النهائي والتغييرات الحساسة.

المجالات المنطقية:

- PERSONAL: الحياة الشخصية والعائلية والأهداف والمواعيد.
- BUSINESS: العملاء والموردون والمبيعات والمخزون والتشغيل.
- FINANCE: الالتزامات والميزانيات والحسابات الشخصية والتجارية.
- INVESTMENT: المحفظة والصفقات والتحليلات.
- TECHNICAL: BIXO والكود والبنية التقنية والأسرار التشغيلية.
- KNOWLEDGE: الأبحاث والمصادر والدروس العامة.

BASILLIO هو المنسق الذي يطلب الحد الأدنى اللازم من السياق. الوكيل المتخصص يحصل على ملخص أو مقتطفات مرتبطة بمهمته، ولا يحصل تلقائيًا على سجل الحياة الكامل.

يجب فرض هذه الحدود في API وطبقة الاسترجاع وقاعدة البيانات، لا في تعليمات النماذج فقط. سجلات المحادثات الخام لا تُعرض تلقائيًا لكل الوكلاء.

## 5. ربط محادثات ChatGPT

يوجد بالفعل:
- scripts/import_chatgpt_export.py
- POST /v1/conversations/import
- اختبار تطبيع ملف التصدير.
- تخزين المحادثة المستوردة في bixo_memories بنوع conversation ومصدر chatgpt_export.
- معرف مصدر ثابت لكل جزء لتقليل التكرار عند إعادة الاستيراد.

الاستيراد يتطلب ملف تصدير ChatGPT الرسمي الذي يقدمه المالك. لا توجد مزامنة مباشرة تلقائية لكل محادثات حساب ChatGPT من داخل BIXO.

**حالة قاعدة البيانات عند الفحص في 2026-11-26:** عدد سجلات chatgpt_export يساوي صفرًا. لذلك لا يجوز الادعاء بأن محادثات ChatGPT التاريخية استوردت بالفعل.

قبل الاستيراد:
1. يرفع المالك ملف ZIP أو conversations.json.
2. تشغيل Dry Run وعرض عدد المحادثات والرسائل والأحجام.
3. استبعاد أو مراجعة المحادثات التي لا يريد حفظها.
4. تصنيف المحادثات حسب النطاق.
5. استيراد السجل الأصلي مع provenance.
6. استخراج الحقائق والقرارات والأهداف كمرشحات منفصلة.
7. عرض المرشحات على المالك للاعتماد قبل تحويلها إلى حقائق دائمة.
8. اختبار الاسترجاع حسب الصلاحيات.

المحادثات الجديدة داخل BIXO تحفظ تلقائيًا وفق سياسة الاحتفاظ المعتمدة. لا تعتبر كل رسالة حقيقة دائمة؛ يجب فصل نص المحادثة عن المعلومة المستخلصة وعن القرار المؤكد.

## 6. التنفيذ والصلاحيات

- قراءة وتحليل: مسموح ضمن نطاق الوكيل.
- إعداد مسودة أو خطة: مسموح.
- تنفيذ روتيني: مسموح فقط عند وجود تفويض مسبق ومحدد.
- تحويل مالي أو تداول حي أو نشر خارجي أو حذف نهائي أو تغيير أمني: موافقة صريحة مرتبطة بالعملية.
- لا يجوز للوكيل منح نفسه صلاحيات إضافية.
- كل عملية ذات أثر خارجي يجب أن تسجل الفاعل والطلب والموافقة والنتيجة.

## 7. حالة النظام التي تم التحقق منها

- سجل الوكلاء: 9 وكلاء active.
- PostgreSQL وpgvector: موجودان.
- Basil Memories: 1491 سجلًا إجمالًا وقت الفحص، موزعة على أنواع متعددة.
- سجلات ChatGPT المستوردة بمصدر chatgpt_export: صفر.
- أرشيف المحادثات المحلية الحالي: ملفات Telegram فقط ضمن المسار الذي تم فحصه.
- مستورد ChatGPT: موجود؛ الاختبارات المرتبطة به وباستمرارية المحادثات نجحت (16 اختبارًا).
- مجلد apps/digital-twin: كان فارغًا قبل إنشاء هذا الملف.
- يوجد عدد كبير من التغييرات المحلية غير المحفوظة في Git؛ يجب الحفاظ عليها وعدم تنفيذ reset أو clean أو checkout أو استعادة عشوائية.

## 8. مراحل التنفيذ

### المرحلة A — حماية الذاكرة
تنفيذ نطاقات الوصول، تصنيف البيانات، ومنع الاسترجاع العابر للمجالات. لا يستورد أرشيف الحياة قبل اجتياز هذه المرحلة.

### المرحلة B — ملف الهوية والحياة
إنشاء ملف منظم لهوية المالك وأهدافه وتفضيلاته وخط زمني للأحداث والقرارات، مع مصدر وتاريخ وثقة لكل معلومة.

### المرحلة C — أرشيف ChatGPT
استقبال التصدير الرسمي، Dry Run، التصنيف، الاستيراد، ثم استخراج مرشحات الذاكرة واعتمادها.

### المرحلة D — الحالة الحية
ربط التقويم والمهام والحسابات التجارية والمالية ومصادر الاستثمار، مع إظهار حداثة كل مصدر وفجواته.

### المرحلة E — التنفيذ المفوض
تفعيل إجراءات روتينية محددة، ثم اختبارات الموافقات وسجلات التدقيق وإيقاف الطوارئ.

### المرحلة F — تقييم Digital Twin
اختبارات على أسئلة من تاريخ المالك، واسترجاع القرارات، وعدم خلط الحسابات، ودقة التوجيه، واحترام الموافقات. لا يعلن اكتمال النظام قبل اجتيازها.

## 9. شروط إعلان الاكتمال

لا يعتبر BIXO Digital Twin مكتملًا إلا إذا:
- يستطيع استرجاع المعلومات الصحيحة مع مصدرها وتاريخها.
- يميز الحقيقة عن التوقع والقرار عن الاقتراح.
- يحافظ على الفصل بين الحياة الشخصية والعمل والمال والاستثمار.
- لا يكشف المعلومات الحساسة لوكيل غير مخول.
- يتذكر التصحيحات والقرارات المعتمدة.
- ينفذ المهام المفوضة فقط.
- يطلب موافقة المالك على الآثار الحساسة.
- يستطيع توضيح ما لا يعرفه وما لا يستطيع تنفيذه.
- يمكن تصدير الذاكرة واستعادتها دون فقد أو تكرار.


## 10. Context seed and ongoing Telegram interview

### Seed imported on 2026-11-26
Ten provisional memory records were inserted into Basil Memories from the prior ChatGPT context summary:
- Owner identity and current-life context.
- Family business and product groups.
- Business growth and e-commerce goals.
- Marketing/content preferences.
- Trading approach and verification requirements.
- Historical Lotus position, explicitly marked stale and requiring reconfirmation.
- BIXO/Digital Twin vision.
- Nine-agent responsibility map.
- Historical technical environment and infrastructure preferences.
- Communication and decision-making preferences.

These entries use source chatgpt_context_seed, confidence=provisional, and owner_decision=pending. They are starting points, not verified current facts or a complete ChatGPT archive. The accompanying source note is apps/digital-twin/SEED_CONTEXT_AR.md.

### Telegram interview
The private BIXO Telegram bot now supports /twin and a 16-question interview. Each answer is written to Basil Memories with its question, topic, domain, source, and owner-confirmation metadata. The local bot state tracks progress so a restart does not lose the interview position.

Commands:
- /twin — show status.
- /twin start — start or resume.
- /twin restart — restart all questions to update the profile.
- /twin now — resend the current question.
- /twin skip — skip without saving.
- /twin pause — pause.
- /twin review — review saved interview answers.

The existing Telegram polling process schedules one unanswered question per day at 08:30 Africa/Cairo. It does not send another question that day until the next day, and it waits for an answer before advancing. On Fridays at 08:45 it sends a weekly review of answers collected by the interview. The existing 07:00 SIRA morning report and 06:30 self-learning run remain unchanged.

The first question was sent to the owner's Telegram bot on 2026-11-26. Answer persistence and live delivery should be confirmed by the owner's first response.

### Implementation verification
- 10 provisional seed records inserted successfully (memory IDs 1543–1552).
- Telegram interview flow and schedule compiled successfully.
- 34 existing Telegram, import, registry, and orchestrator tests passed before the final small command/documentation edits; rerun the relevant suite after those edits.
- The scheduled prompt was integrated into the already-running Telegram polling service. A separate systemd oneshot attempt was removed after it encountered a network timeout; no redundant failed timers remain.
