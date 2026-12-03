# تصميم الإصلاح 2 — التحقق المستقل من نتائج الوكلاء في BASILLIO

**Status:** Approved by owner (2026-11-29) — النسخة 2 معتمدة بالشروط الخمسة، والتنفيذ متدرّج بمراحل مع تقرير بعد كل مرحلة.
**التاريخ:** 2026-11-29 · **المرجع:** سجل التفويضات الدائم (`basillio_delegations`) المنفَّذ في إصلاح 1.
**النطاق:** إغلاق فجوة التحقق فقط. لا توازي ولا DAG في هذه المرحلة.
**مراجعة المالك (2026-11-29):** مقبولة مبدئيًا مع خمسة شروط ملزمة قبل التنفيذ — نصها الملزم الوحيد في قسم **«النسخة 2»** أسفل هذه الوثيقة (V2-1…V2-5 + اختبارات AC-V2-1…9)، وأشير إليه من النسخة 1 حيث يلزم. لا قسم موازٍ ثانٍ — هذا هو النص المعتمد.
**C1 نزاهة الأدلة (V2-1)، C2 التحقق الحتمي المالي (V2-2)، C3 فصل عدادات إعادة المحاولة (V2-3)، C4 فشل التحقق → NEEDS_HUMAN (V2-4)، C5 فصل الحالات وقواعد الانتقال (V2-5).**

---

## 1) الوضع الحالي والفجوات (بالمراجعة، بلا تعديل)

### المسار الحالي
```
مالك → /v1/basillio/run → graph.ainvoke(BASILLIO)
   → delegate_to_specialist(agent_id, task, reason)          [basillio_runtime.py:47]
      → factory.run / run_niro / run_development_team
      → _DELEGATIONS.append(...)                             [ذاكرة الدورة]
      → _ledger_record(...) → basillio_delegations           [Postgres — إصلاح 1]
   ← status=completed + answer[:16000]
→ BASILLIO "يتفقد" النتائج (برومبت فقط) ويصيغ الرد للمالك
```

### ما يحمي الموثوقية اليوم (موجود فعلًا)
| حماية | أين | قوتها |
|---|---|---|
| سجل تفويضات دائم بانتقالات الحالة | `basillio_delegations` + `_events` | قوية (إصلاح 1) |
| عدّ التفويضات الحقيقية ورفض ادعاء الكذب | `delegations verified count=N` + fallback حتمي لـcoding | متوسطة — تثبت **أن** تفويض حدث لا **صحة مضمونه** |
| مراجعة مستقلة بأدلة (git diff + اختبارات) | داخل `run_development_team` لمسار coding فقط | قوية لكن محصورة |
| دورة تعديل الخماسية (VIRA→BASILLIO→BIXO→NIRO) | `change_review.py` | قوية لكنها لتغيير النظام لا لنتائج المهام |
| حارس المحتوى (أسرار/حقن) | `ContentGuardCapability` على كل وكيل | قوية — سائدة |

### الفجوات (تُغلق بهذا التصميم)
1. **G1 — الاعتماد على المنفّذ ذاته**: خارج مسار coding، لا أحد يفحص مضمون `answer`. المنفّذ يعلن completed ويُحفظ COMPLETED كما هو.
2. **G2 — لا معايير قبول قابلة للفحص**: لا يوجد مكان يعرّف «متى تُعد النتيجة مقبولة» لكل نوع مهمة.
3. **G3 — لا قرار مراجعة هيكلي**: التحقق كلامي (`inspect each result`) بلا حالة APPROVED/REJECTED/NEEDS_REVISION محفوظة.
4. **G4 — لا دورة إعادة موثّقة**: فشل المراجعة اليوم = BASILLIO يعيد الصياغة أو يتجاهل؛ لا حدّ محاولات ولا ربط الملاحظات بالتفويض.
5. **G5 — المراجع قد يهلوس**: رأينا NIRO يرفض أدواته ويدّعي غيرها؛ مراجع LLM بلا قاعدة «دليل من أداة» سيدّعي فحوصًا لم تُنفَّذ.
6. **G6 — لا مراجعة بشرية مُسلَّطة**: بعض المهام (مالية، خارجية، غير قابلة للتراجع) لا يجوز أن يغلقها ذكاء اصطناعي وحده.

---

## 2) التصميم المقترح

### 2.1 المبدأ الأساسي: التحقق بوابة، والمراجع لا يثق بكلام أحد
- **التحقق طبقة بعد التنفيذ داخل مسار التفويض نفسه** — لا وكيل جديد ولا runtime جديد.
- **المراجع يُختار حسب النوع ولا يكون هو المنفّذ أبدًا** (ضابط 7): جدول مراجع لكل مجال، وممنوع المنفّذ من مراجعة نفسه حتى لو كان الوكيل الوحيد المتاح (عندها يصير النوع `needs_human`).
- **الأدلة من أدوات، لا من النص**: المراجع يستدعي أداة فحص حقيقية؛ الادعاء بلا استدعاء أداة = `rejected` بسبب `no_evidence` (ضابط 9).

### 2.2 مصفوفة التحقق (ضابط 3 + 10)
لكل نوع مهمة: **المعيار القابل للفحص** و**المراجع** و**أداة الدليل**:

| نوع المهمة (مرشّح من domain/task) | معيار قبول قابل للفحص | المراجع | أداة الدليل | مراجعة؟ |
|---|---|---|---|---|
| `coding` / تنفيذ برمجي | اختبار/فحص `run_bixo_project_check` بنجاح فعلي | NIRO (بلا تنفيذ) | مخرج الأداة + git diff | ✅ كاملة |
| `research` / SIRA | مصادر موثّقة (روابط+تواريخ) وتحديد درجة ثقة لكل معلومة | VIRA أو NIRO | `ask_sira_knowledge`/فحص المصدر | ✅ مخففة |
| `security`/VIRA finding | دليل (ملف/سطر) + severity صحيح + اختبار قبول مقترح | NIRO | قراءة المسار المزعوم | ✅ مخففة |
| `accounting`/FINO | **تحقق حتمي أولًا (C2 §2.6):** توازن القيد يعاد حسابه بكود خالص، واختبارات قواعد المحاسبة تعمل فعليًا؛ ثم مراجع LLM للصياغة فقط. لا اعتماد على مراجع LLM وحده أبدًا | FINO→NIRO (بلا كتابة) | مخرج التحقق الحتمي + 33 أداة قراءة FINO | ✅ كاملة + بشري إذا مسّ دفاتر أو قرار حساس |
| `trading`/TIRO | أرقام بمصدر + عدم وجود أمر تنفيذ | NIRO | `tiro_*` قراءة | 🟡 مخففة |
| `marketing`/WAVICA | مخرجات مخططة (خطة/تقويم) منطقية ومختصرة | BASILLIO ذاته (خارجي عن المنفّذ) | قراءة المخرج | 🟡 مخففة |
| `content_design`/DIVA | ملف وسائط موجود فعليًا + مسار صحيح | BASILLIO | فحص وجود الملف | 🟡 مخففة |
| **استعلام/سؤال بسيط** (إجابة نصية بلا أثر خارجي) | لا معيار عامل | — | — | **⛔ لا تحقق مستقل** (ضابط 10) |

**القاعدة**: التحقق الكامل يُستدعى فقط إذا: (أ) النوع في جدول «كامل»، (ب) النتيجة تدّعي تغييرًا قابلًا للفحص، (ج) الأدوات المستخدمة تُنتج أثرًا. غير ذلك: `SKIP` مع سبب مسجَّل — هذا يحقق ضابط 10 بلا تخمين.

### 2.3 مرجع الحكم: لا اختراع أدلة (ضابط 9)
المراجع يعمل داخل **قيد إلزامي** (prompt + أداة):
- يُمنح: المهمة، رد المنفّذ، و**قائمة أدوات الفحص المسموحة فقط** لهذا النوع.
- أداة `submit_verdict(evidence_tool, evidence_summary, verdict)` — **الاستدعاء الوحيد المسجل** للحكم؛ لا يُقبل حكم نصي في الرد الحر.
- `evidence_tool` يجب أن يكون اسم أداة استدعيت فعلًا في نفس الدورة (يتحقق منه الكود من سجل استدعاءات الأدوات، لا من كلامه).
- إن لم يستدعِ أي أداة → حكم آلي `rejected/no_evidence` بلا استدعاء LLM إضافي.

### 2.4 منع اعتماد المنفّذ لنتيجته (ضابط 7)
- جدول التحقق `delegation_verifications` يُكتب **حصرًا** من طبقة التحقق (لا أداة كتابته لأي منفّذ).
- المنفّذ لا يحصل على أي أداة برموز التحقق (`verifier_submit_verdict`…).
- BASILLIO نفسه لا يملك أداة اعتماد/رفض — يقرأ فقط (`get_verification_summary`). حتى لو «أعتمد كلاميًا» في رده، الحالة في القاعدة لا تتغير.

---

## 3) جداول قاعدة البيانات (تصميم فقط — لم تُنشأ)

```sql
-- ملحق لصف التفويض القائم (إصلاح 1): لا تعديل على الجدول الحالي
CREATE TABLE IF NOT EXISTS delegation_verifications (
    id              BIGSERIAL PRIMARY KEY,
    delegation_id   UUID NOT NULL REFERENCES basillio_delegations(delegation_id) ON DELETE CASCADE,
    run_id          TEXT NOT NULL,
    attempt_no      INTEGER NOT NULL DEFAULT 1,          -- محاولة التنفيذ المراجعة
    verifier_agent  TEXT NOT NULL,                       -- المراجع المختار
    executor_agent  TEXT NOT NULL,                       -- المنفّذ (للتحقق من عدم التطابق)
    task_kind       TEXT NOT NULL,                       -- نوع المهمة في مصفوفة التحقق
    verdict         TEXT NOT NULL,                       -- APPROVED | REJECTED | NEEDS_REVISION | SKIP | NEEDS_HUMAN | FAILED_TO_VERIFY (V2-4)
    criteria        TEXT NOT NULL DEFAULT '',            -- معايير القبول المطبقة
    evidence_tool   TEXT NOT NULL DEFAULT '',            -- اسم أداة استُدعيت فعلًا
    evidence        TEXT NOT NULL DEFAULT '',            -- مقتطف الدليل (≤4000)؛ الأدلة الكاملة في verification_evidence (V2-1)
    notes           TEXT NOT NULL DEFAULT '',            -- ملاحظات المراجع للمنفّذ
    verifier_provider TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_delegation_verifications_delegation
    ON delegation_verifications (delegation_id, attempt_no);

CREATE TABLE IF NOT EXISTS delegation_revisions (
    id            BIGSERIAL PRIMARY KEY,
    verification_id BIGINT NOT NULL REFERENCES delegation_verifications(id) ON DELETE CASCADE,
    revision_no   INTEGER NOT NULL,
    dispatch_note TEXT NOT NULL DEFAULT '',              -- ملاحظات المراجع المرسلة للمنفّذ
    revision_answer TEXT NOT NULL DEFAULT '',            -- رد المنفّذ بعد التصحيح (مقتطف)
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
```
- ملاحظة: سجل «استدعاءات أدوات المراجع» لغرض التحقق من `evidence_tool` يأتي من آلية موجودة (سجل استخدام المهارات/الأدوات في الدورة) — لا جدول جديد إن أمكن، وإلا عمود في `delegation_verifications` يلخّصها.

---

## 4) دورة حياة التحقق

```
delegate_to_specialist ينفّذ
   │
   ├─ تصنيف النوع (task_kind) من domain + محتوى المهمة        [كود، لا LLM]
   ├─ SKIP؟ (استعلام بسيط/لا أثر قابل للفحص) → verdict=SKIP + reason → انتهى
   │
   └─ يحتاج تحققًا:
        1. اختيار المراجع من المصفوفة (≠ executor)              [كود]
        2. PENDING_VERIFICATION على صف التفويض (انتقال جديد في ledger)
        3. تشغيل المراجع بأدوات الفحص المسموحة + submit_verdict  [LLM واحد]
             ├─ APPROVED      → انتقال التفويض إلى COMPLETED_VERIFIED
             ├─ REJECTED      → إعادة للمنفّذ أو NEEDS_HUMAN حسب حد المحاولات (V2-3)
             ├─ FAILED_TO_VERIFY → حفظ نتيجة المنفّذ + سبب الفشل + NEEDS_HUMAN (V2-4)
             └─ NEEDS_REVISION→ 4
        4. إعادة إرسال للمنفّذ مع notes (attempt++ حتى MAX_VERIFIED_ATTEMPTS)
        5. بعد الحد: NEEDS_HUMAN + إشعار المالك (بطاقة تيليجرام موجودة البنية)
```
- التراجع بعد REJECTED → **إعادة تنفيذ** لا اعتماد صامت؛ البند لا يظهر للمالك كمكتمل إلا بـAPPROVED أو NEEDS_HUMAN صريح.

---

## 5) آلية إعادة المحاولة (ضابط 5)
| عنصر | القيمة |
|---|---|
| الحد الأقصى | `MAX_VERIFIED_ATTEMPTS = 2` (المحاولة الأصلية + إعادة واحدة). السبب: كل محاولة = LLM منفّذ + LLM مراجع؛ بعد 2 تنخفض القيمة ويؤجل لhuman |
| ما يُرسل للمنفّذ | المهمة الأصلية + رده السابق (مقتطف) + ملاحظات المراجع `notes` + معيار القبول الذي فشل |
| ما لا يُرسل | حكم مراجع سابق عن معاملات أخرى (تلوث)؛ لا يُرسل حكم مراجع آخر متزامن |
| تجاوز الحد | `NEEDS_HUMAN` + سطر واحد في بطاقة موافقات المالك الحالية (`/approvals`) |
| منع الحلقة | إذا عاد المنفّذ بنفس الرد تقريبًا (نفس تجزئة المخرج) → لا محاولة ثالثة، `NEEDS_HUMAN` مباشرة |
| فصل العدّادات (C3) | العدّادات الثلاثة منفصلة حصرًا كما في **V2-3** — فشل اتصال المزود لا يستهلك أي محاولة تنفيذ أو تصحيح |

---

## 6) الملفات المتأثرة (عند الموافقة)
| ملف | التغيير |
|---|---|
| `app/verification_matrix.py` **(جديد)** | المصفوفة: نوع المهمة → معيار + مراجع + أدوات دليل + قرار SKIP |
| `app/delegation_ledger.py` | إضافة انتقالات `PENDING_VERIFICATION / COMPLETED_VERIFIED / FAILED_TO_VERIFY / NEEDS_HUMAN` وفق جدول V2-5 + جدول الأدلة `verification_evidence` (V2-1) + العدّادات المنفصلة (V2-3) + حارس الإغلاق (V2-5) |
| `app/basillio_runtime.py` | بعد التنفيذ الناجح: استدعاء طبقة التحقق (بدل الحفظ المباشر COMPLETED)، ومنع أي مسار اعتماد ذاتي |
| `app/verification_tools.py` **(جديد)** | `submit_verdict` + `get_verification_summary` — تُسجَّل للمراجع والمالك فقط، لا للمنفّذ |
| `tests/unit/test_verification_matrix.py`، `test_delegation_verification.py` **(جديد)** | اختبارات القبول أدناه |
| غير متأثر | `main.py` (لا تغيير في الرد للمالك)، development_team (تحققه الداخلي يبقى كما هو)، content_guard |

---

## 7) اختبارات القبول (تصميم — تُكتب عند التنفيذ)
1. **APPROVED حقيقي**: نتيجة coding تمر فحصًا فعليًا → verdict=APPROVED بأداة دليل مسجّلة، وحالة التفويض COMPLETED_VERIFIED.
2. **REJECTED بأدلة**: نتيجة تدّعي تعديلًا لم يحدث → REJECTED + notes، وحالة التفويض لا تُغلق ناجحة.
3. **بلا أدلة**: مراجع لم يستدعِ أداة → رفض آلي `no_evidence` بلا LLM إضافي (العدّ ثابت).
4. **منع الاعتماد الذاتي**: المنفّذ نفسه كمراجع مرفوض بالتصميم؛ ولا أداة verdict في أدوات المنفّذ (فحص tool-manifest).
5. **NEEDS_REVISION → إعادة → APPROVED**: دورة كاملة بأدلة (رسالة الإعادة تحتوي notes).
6. **تجاوز الحد**: فشلان → NEEDS_HUMAN + ظهور في قائمة موافقات المالك.
7. **SKIP للمهام البسيطة**: استعلام نصي بلا أثر → verdict=SKIP + سبب، صفر استدعاء مراجع (العدّ ثابت — ضابط 10).
8. **عزل الدورات**: مراجعتان لدورتين متزامنتين لا تتبادلان الأدلة (run_id مفهرس).
9. **رد المالك غير المتأثر**: `/v1/basillio/run` يبقى بنفس الشكل والزمن تقريبًا (التحقق غير حاجب للرد النهائي؛ النتيجة النهائية تُنتظر قبل الرد).
10. **فشل طبقة التحقق لا يُفشل التفويض**: خطأ في التحقق → NEEDS_HUMAN، لا COMPLETED زائف ولا انهيار الخدمة.

---

## 8) مخاطر التصميم والتكلفة

| خطر | التأثير | التخفيف |
|---|---|---|
| زمن التحقق يطيل الرد (LLM إضافي) | ثوانٍ–عشرات الثواني لكل مهمة كاملة | SKIP للمهام البسيطة؛ التحقق الكامل للأنواع عالية الأثر فقط؛ حد محاولات 2 |
| تكلفة LLM مراجع | استدعاء إضافي لكل مهمة غير بسيطة | مراجع محلي (ollama) أولًا، وسحابي كخيار؛ لا تحقق لاستعلامات نصية |
| المراجع يهلوس أدلة | اعتماد زائف | أداة verdict إلزامية + مطابقة `evidence_tool` بسجل استدعاءات فعلي؛ بلا أداة = رفض آلي |
| جدال المراجع والمنفّذ | حلقة بلا نهاية | حد 2 محاولات ثم NEEDS_HUMAN؛ كشف الرد المتطابق |
| خلط أدوار داخل دورة واحدة | تحيز | جدول المصفوفة يمنع تطابق executor/verifier بالكود |
| تجميد رد المالك | تجربة سيئة | التحقق داخل مسار الرد فقط للمهام الفحصية القصيرة؛ لاحقًا يمكن جعله غير حاجب (بإشعار لاحق) بعد قرار المالك |
| أثر على اختبارات موجودة | فشل suite | فصل وحدة التحقق كطبقة قابلة للتعطيل بمتغير إعداد، والاختبارات القديمة تعمل بحالتها الافتراضية نفسها |

**التكلفة التقديرية**: مهام coding/FINO → مراجع واحد محلي (~0 تكلفة مالية، +5–15 ثانية). مهام بحث/أمن → مراجع واحد (سحابي خفيف أو محلي). المهام النصية البسيطة → صفر.

**ما لا يفعله هذا التصميم عمدًا**: لا توازي ولا DAG، ولا تغيير في رد المالك، ولا مراجعة داخل مسار التطوير القائم (يبقى كما هو) — هذا التصميم يغطي التفويض العام الذي لم يكن له فحص.

---

# النسخة 2 — شروط المالك الخمسة (معتمدة 2026-11-29)

**الحالة:** معتمدة من المالك مع النص التكاملي A/B/C/D (`BASILLIO_TASKPLAN_RELIABILITY_INTEGRATION_AR.md`). الأقسام التالية هي النص الملزم الوحيد، وتُلغي الأجزاء المتعارضة في النسخة 1 حيث يوجد تعارض صريح.

## مراجعة توافق `verification_evidence` مع `delegation_ledger.py` (قبل الـMigration — شرط المالك 2)
تمت المراجعة قبل إنشاء أي جدول، والنتيجة مطابقة:
| نقطة الفحص | النتيجة |
|---|---|
| `delegation_verifications.delegation_id` (UUID) → `basillio_delegations(delegation_id)` (UUID UNIQUE) | مطابق — قيد FK موجود فعليًا في القاعدة |
| وجود صف التفويض قبل صف التحقق | مفروض: start_verification بعد start_delegation، وإلا FK يفشل صراحة (لا صفوف يتيمة) |
| `ON DELETE CASCADE` من التفويض | متسق مع سلوك إصلاح 1 لجدول الأحداث |
| لا ALTER على جداول قائمة | مؤكد: `basillio_delegations` و`basillio_delegation_events` بلا أي تعديل عمود |
| CREATE IF NOT EXISTS فقط (تراجع = DROP للجداول الأربعة الجديدة حصرًا) | مؤكد في الإنتاج: الجداول الأربعة منشأة وصفوف التفويضات القائمة سليمة (3 صفوف) |
| العدّادات على مستوى التفويض لا المحاولة | `delegation_retry_counters` مفتاحه delegation_id وحده — تنفيذ ≠ تصحيح ≠ اتصال مزود |
**تسوية الاتساق مع وثيقة TaskPlan+DAG:** حالة `succeeded` في TaskPlan تعني انتهاء المنفّذ فقط؛ إغلاق المهمة/الخطة يتطلب حكم هذه الطبقة للأنواع الإلزامية (الجدول في V2-5)، وأنواع SKIP تُغلق فورًا — تفصيل التسوية في فصل 1 من وثيقة A/B/C/D.

## V2-1) نزاهة الأدلة (Evidence Integrity)
- تسجيل «أداة استُدعيت» **لا يكفي**. كل معيار قبول يحتاج **دليلًا فعليًا محفوظًا** أو **مرجعًا ثابتًا** لمخرجات الأداة، مع تحديد **الادعاء الذي يدعمه**.
- جدول جديد (تصميم فقط): `verification_evidence`:
```sql
CREATE TABLE IF NOT EXISTS verification_evidence (
    id              BIGSERIAL PRIMARY KEY,
    verification_id BIGINT NOT NULL REFERENCES delegation_verifications(id) ON DELETE CASCADE,
    criterion_id    TEXT NOT NULL,          -- معيار القبول الذي يخدمه الدليل
    claim           TEXT NOT NULL,          -- الادعاء الذي يدعمه هذا الدليل صراحةً
    evidence_type   TEXT NOT NULL,          -- direct | inference
    artifact_ref    TEXT NOT NULL,          -- مسار مخرجات الأداة المحفوظة (غير قابلة للتعديل)
    artifact_sha256 TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
```
- مخرجات أدوات المراجع تُحفظ append-only تحت `var/verification_evidence/<verification_id>/` مع sha256، ويُمنع التعديل بعد الكتابة.
- **direct**: دليل مباشر من مخرج أداة حقيقية (مخرج اختبار، diff، رد فحص). **inference**: استنتاج من النص/السياق. القاعدة: أي معيار **حاجب** (يمنع الاعتماد) يتطلب دليلًا من نوع direct؛ دليل inference فقط ⇒ لا APPROVED (ينخفض الحكم إلى NEEDS_HUMAN أو NEEDS_REVISION مع بيان السبب).

## V2-2) التحقق الحتمي المالي (FINO)
- مهام FINO/الحسابات: مراجع **حتمي** بالكود (قواعد توازن القيود، فحص الجمع/الطرح، مطابقة الأرصدة، قواعد ضريبة/فاتورة) — وحدة قواعد نقية بلا LLM. المراجع LLM يُستخدم فقط لتلخيص/شرح، وليس لحكم قبول مالي.
- أي مهمة مالية **حساسة** (معاملة خارجية، تعديل دفتر نهائي، دفع/تحويل) ⇒ `needs_human` دائمًا: لا يغلقها ذكاء اصطناعي وحده أبدًا.

## V2-3) فصل العدّادات (Retry Separation)
ثلاثة عدّادات مستقلة لا تختلط:
| العدّاد | ماذا يحسب | متى يتزايد |
|---|---|---|
| `execution_attempts` | إعادة تنفيذ المهمة كاملة | NEEDS_REVISION → إعادة إرسال للمنفّذ |
| `revision_attempts` | جولات التصحيح بعد رفض جودة | REJECTED/NEEDS_REVISION من المراجع |
| `provider_attempts` | فشل اتصال/مهلة مزود | Timeout، انقطاع شبكة، 5xx، رفض مؤقت |
- **قاعدة**: فشل الاتصال بالمزود **لا يُحسب رفضًا لجودة النتيجة** ولا يستهلك `revision_attempts` — يعاد الاتصال وفق سياسة provider (V2-3 في وثيقة الموثوقية) ومهمة تبقى بلا حكم جودة. حدّ كل عدّاد مستقل، وتجاوز أي حد ⇒ NEEDS_HUMAN (ولا خلط بين أسباب التجاوز).

## V2-4) فشل التحقق نفسه (Verification Failure)
- تعذّر التحقق (خطأ في المراجع، أدوات الفحص غير متاحة، مهلة المراجعة): **تُحفظ نتيجة المنفّذ كما هي** (لا تُرمى ولا تُعدَّل)، ويُسجَّل سبب فشل التحقق في `delegation_verifications.verdict=FAILED_TO_VERIFY` + سبب واضح، وتنتقل المهمة إلى **NEEDS_HUMAN**.
- **ممنوع إعلان COMPLETED_VERIFIED** عند فشل التحقق — صمت التحقق ليس موافقة.

## V2-5) اتساق الحالات (State Consistency)
- **فصل الحالتين**: حالة التنفيذ في `basillio_delegations` (PENDING→RUNNING→COMPLETED/FAILED…)، وحالة التحقق في `delegation_verifications` (PENDING→IN_PROGRESS→APPROVED/REJECTED/NEEDS_REVISION/SKIP/NEEDS_HUMAN/FAILED_TO_VERIFY). لا عمود حالة واحدة يجمعهما.
- قواعد الانتقال بين الطبقات (تُنفَّذ كودًا، لا كلامًا):
  1. لا طبقة تحقق تبدأ قبل COMPLETED/FAILED للتفويض.
  2. لا COMPLETED_VERIFIED في طبقة التنفيذ إلا بعد APPROVED في طبقة التحقق (تحديث باتجاه واحد: verification → delegation).
  3. **قانون الإغلاق**: الخطة لا تُغلق ناجحة والأدنى منها مهمة REJECTED أو غير متحقق منها (في نطاق التحقق الإلزامي) — دالة الإغلاق تفحص هذا حتميًا وترفض الإغلاق بخطأ صريح.
  4. تعارض أي كتابة مخالفة (مثلًا إغلاق خطة بمهمة غير متحققة) ⇒ استثناء + حدث تدقيق، لا تخمين.
- جدول الانتقالات الملزم (يُنفَّذ كدوال حتمية في `delegation_ledger.py` مع اختبار رفض كل انتقال غير مسموح):

| من | إلى | شرط |
|---|---|---|
| RUNNING | COMPLETED + PENDING_VERIFICATION | المنفّذ عاد بنجاح |
| RUNNING | PROVIDER_FAILED | فشل اتصال المزود (لا يُحسب رفضًا للجودة — V2-3) |
| RUNNING | TIMED_OUT / EXECUTOR_FAILED | مهلة/خطأ تنفيذ |
| PENDING_VERIFICATION | APPROVED | كل معيار حاجب له دليل direct مربوط (V2-1، AC-V2-1/2) |
| PENDING_VERIFICATION | NEEDS_REVISION | حكم المراجع + notes |
| PENDING_VERIFICATION | FAILED_TO_VERIFY | تعذّر التحقق (V2-4): يُحفظ رد المنفّذ حرفيًا + سبب الفشل |
| NEEDS_REVISION | PENDING_VERIFICATION | إعادة تنفيذ بعد التصحيح (execution_attempts++، بحد V2-3) |
| FAILED_TO_VERIFY | — | لا انتقال آلي؛ NEEDS_HUMAN + إشعار المالك |

- **حارس الإغلاق على مستوى الحاوية (TaskPlan/مجموعات المهام لاحقًا)**: لا تُغلق مهمة ولا خطة إلا إذا كانت كل مهامها في نهاية صالحة: `COMPLETED_VERIFIED` أو `NEEDS_HUMAN(بقرار مالك)` أو `SKIP`. مهمة `REJECTED/NEEDS_REVISION/FAILED_TO_VERIFY/PENDING_VERIFICATION` تمنع إغلاق الحاوية — فحص حتمي بالاستعلام لا بكلام النموذج (يكمل القانون 3 أعلاه ويخدم اختبار AC-V2-8).

## عدم تكرار الوظائف القائمة
| موجود | وظيفته | القرار |
|---|---|---|
| `development_team` (مسار bixo) | مراجعة NIRO داخلية بأدلة git+اختبارات | **لا تحقق مزدوج**: نتيجة مسار development_team تُعتمد بأدلته الداخلية (تُخزّن كأدلة direct في `verification_evidence` بمرجع، دون مراجع LLM إضافي) |
| `change_review.py` (الخماسية) | دورة تغيير النظام (كود المشروع) | كائن مختلف (change_request لا نتيجة تفويض) — لا دمج؛ إن اقترح منفّذ تغييرًا في كود النظام، تُنشأ change_request بالدورة القائمة بدل محاولة اعتماده كنتيجة |
| `ContentGuardCapability` | أسرار/حقن في مخرجات الأدوات | يبقى سائدًا قبل طبقة التحقق |

## اختبارات قبول النسخة 2 (تُضاف إلى الجدول السابق)
| # | الاختبار | شرط النجاح |
|---|---|---|
| AC-V2-1 | دليل direct محفوظ | لكل معيار حاجب: صف في `verification_evidence` بـ`evidence_type=direct` و`artifact_sha256` يطابق الملف المخزّن |
| AC-V2-2 | الادعاء مربوط بالدليل | كل دليل يحمل `criterion_id` و`claim` غير فارغين؛ حكم بلا ربط يُرفض آليًا |
| AC-V2-3 | inference لا يُغلق | معيار حاجب بدليل inference فقط ⇒ الحكم NEEDS_HUMAN/NEEDS_REVISION، لا APPROVED |
| AC-V2-4 | FINO حتمي | مخرج مالي بمجموع غير متوازن يُكتشف بالوحدة القواعدية **بلا أي استدعاء LLM** (العدّ ثابت) |
| AC-V2-5 | مالي حساس | معاملة خارجية/دفع ⇒ needs_human دومًا حتى لو نجح المراجع الحتمي |
| AC-V2-6 | فصل العدّادات | 3 فشل اتصال متتالٍ ثم نجاح ⇒ provider_attempts=3، revision_attempts=0، والحكم على الجودة عادي |
| AC-V2-7 | فشل التحقق | تعطل أداة المراجع ⇒ نتيجة المنفّذ محفوظة حرفيًا + verdict=FAILED_TO_VERIFY + NEEDS_HUMAN؛ لا COMPLETED_VERIFIED |
| AC-V2-8 | قانون الإغلاق | خطة فيها مهمة REJECTED أو غير متحققة ⇒ دالة الإغلاق ترفع استثناء ولا تُعلن إتمام |
| AC-V2-9 | لا ازدواج | مهمة عبر development_team ⇒ صف تحقق واحد بأدلة مرجعية من مسارها الداخلي، وصفر مراجع LLM إضافي |

**آلية اتصال المراجع بالحكم بعد هذا التحديث:** `submit_verdict(criterion_verdicts, evidence_refs)` — كل معيار حاجب بصف دليل مرجعي، والكود يتحقق من وجود الأثر وsha256 قبل قبول الحكم.

---

# سجل تنفيذ المرحلة 3 (2026-11-29 — منفَّذة ومختبرة)

**الموافقة:** المالك اعتمد تنفيذ طبقة التحقق V2 فقط، مع تقرير بعد المرحلة.

## التقسيم المعتمد بين الوكلاء (تدقيق حي كشف تعارض مخططات وأُحلّ)
- **طبقة البيانات المرجعية (الوكيل النظير):** `verification_matrix.py` (المصفوفة/النطاق/المراجع المغاير) + `verification_rules.py` (قواعد FINO الحتمية: توازن القيود + ضريبة الفاتورة) + `delegation_verification.py` (جداول `delegation_verifications`/`verification_evidence`/`delegation_revisions`/`delegation_retry_counters` + فرض الحكم V2-1 + العدّادات الثلاثة + قانون الإغلاق `assert_plan_closable`).
- **طبقة التنسيق (BIXO):** `verification_tools.py` — دورة التحقق (SKIP مسجَّل → FINO حتمي → مراجع مغاير LLM → حلقة تصحيح بمحاولة جديدة → ترجمة الحكم إلى انتقالات delegation) + `get_verification_summary` للمالك + `assert_container_closable` للحاويات.
- **الربط (BIXO):** `basillio_runtime._verification_pass` بعد كل تنفيذ ناجح — بوابة `settings.verification_enabled` (الافتراضي True)، وبلا سجل دائم لا تغيير في السلوك؛ و`internal_evidence_available=True` لمسار development_team (لا تحقق مزدوج AC-V2-9).
- **delegation_ledger.py:** امتدادات الحالات فقط (COMPLETED_VERIFIED/FAILED_TO_VERIFY/NEEDS_HUMAN/PROVIDER_FAILED/TIMED_OUT/EXECUTOR_FAILED) + `VERIFICATION_DRIVEN_FROM_COMPLETED` (الانتقالات الوحيدة المسموحة من COMPLETED يقودها حكم التحقق) — تكراراتي الأولى للجداول أُزيلت لصالح مخطط النظير بعد كشف تعارض CREATE IF NOT EXISTS.

## الـMigration المنفَّذة على الإنتاج
- أربع جداول جديدة CREATE IF NOT EXISTS (FK إلى `basillio_delegations(delegation_id)` UUID، بلا أي ALTER على جداول قائمة). **تحقق فعلي:** 6 جداول موجودة، وصفوف التفويضات الثلاثة القائمة محفوظة كما هي.
- **التراجع:** `DROP TABLE IF EXISTS delegation_retry_counters, delegation_revisions, verification_evidence, delegation_verifications CASCADE;`

## نتائج AC-V2-1…9 (تشغيل فعلي — 13/13 ناجحًا في `tests/unit/test_delegation_verification.py`)
| # | النتيجة |
|---|---|
| AC-V2-1 | ✅ دليل direct بملف append-only وsha256 مطابق؛ إعادة كتابة نفس الاسم تُرفض |
| AC-V2-2 | ✅ حكم بلا أدلة ⇒ REJECTED/no_evidence آليًا (صفر LLM)؛ إحالة وهمية تُرفض |
| AC-V2-3 | ✅ دليل inference وحده ⇒ NEEDS_HUMAN لا APPROVED |
| AC-V2-4 | ✅ قيد غير متوازن (مدين 1500/دائن 1400) يُكتشف حتميًا بلا أي LLM؛ والمتوازن APPROVED |
| AC-V2-5 | ✅ مهمة تحويل مالي حساس ⇒ NEEDS_HUMAN دائمًا رغم نجاح الفاحص الحتمي |
| AC-V2-6 | ✅ 3 فشل اتصال ⇒ provider_attempts=3 وrevision/execution=0 وبلا أي REJECTED جودة |
| AC-V2-7 | ✅ فشل التحقق ⇒ نتيجة المنفّذ حرفيًا محفوظة + FAILED_TO_VERIFY + NEEDS_HUMAN |
| AC-V2-8 | ✅ حاوية فيها REJECTED ⇒ closure_guard يرفع ويُسمّي المعوّق؛ بعد COMPLETED_VERIFIED تُغلق |
| AC-V2-9 | ✅ مسار development_team ⇒ صف واحد بأدلة داخلية مباشرة وصفر مراجع LLM إضافي |
| إضافية | ✅ دورة كاملة بمراجع مغاير → COMPLETED_VERIFIED بسجل أحداث كامل · تغطية معيار حاجب ناقصة ⇒ رفض آلي · منع اعتماد ذاتي مفروض في طبقة البيانات نفسها · عزل دورتين متزامنتين |

## الانحدار
- **المجموعة الكاملة: 1296 ناجحًا** (تشغيل فعلي 2:30د) — تشمل اختبارات إصلاح 1 (السجل الدائم) و57 اختبار supervisor السابقة و17 اختبار وحدات النظير للمصفوفة والقواعد. صفر فشل.

## الحالة الحية والقيود
- الخدمة لم تُعاد تشغيلها بعد (يتطلب موافقة المالك وفق ADR-034/035) — الطبقة تنشط عند أول `/v1/basillio/run` بعد restart.
- المراجع المخففة (research/security/trading/marketing/content) SKIP مسجَّل حتى يفعّل المالك `verification_reduced_llm_enabled`.
- قانون الإغلاق على مستوى الخطة (`assert_plan_closable`) جاهز وربطه بـbasillio_planner في المرحلة 4 (بوابة `verification_plan_closure_enabled=False`).
- مطابقة `evidence_tool` مع سجل استدعاءات الأدوات الفعلي للمراجع تُسجَّل كقيد متبقٍ للمرحلة 4 (الحالي: أداة مسموحة + نص مخرَج محفوظ بـsha256).
