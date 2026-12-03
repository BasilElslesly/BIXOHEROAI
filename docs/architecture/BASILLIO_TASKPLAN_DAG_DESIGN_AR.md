# تصميم العقل المركزي BASILLIO — المرحلتان 1 و2
## قاعدة بيانات TaskPlan + DAG دائم في PostgreSQL، ومحرك إدارة الاعتماديات

**الحالة:** تصميم بانتظار موافقة المالك — **لا تنفيذ ولا Migration ولا تعديل ملفات في هذه الجولة.**
**التاريخ:** 2026-11-29
**المبادئ الثابتة:** PostgreSQL مصدر الحقيقة لحالة المهام · FlowPlan واجهة التخطيط والمتابعة · BASILLIO المنسق الذي يقرر ويشغّل · القفل التسلسلي الحالي في `basillio_runtime.py` **يبقى** حتى إثبات سلامة إدارة المهام.

---

## 1) تصميم قاعدة البيانات

### 1.1 الجداول الأربعة

```sql
-- ─────────────────────────── 1) خطط BASILLIO ───────────────────────────
CREATE TABLE basillio_plans (
    plan_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id      text NOT NULL,               -- basillio:basil:supervisor:… (للربط بالمحادثة)
    title          text NOT NULL CHECK (char_length(title) <= 300),
    description    text NOT NULL DEFAULT '',
    owner_request  text NOT NULL,               -- نص طلب المالك الأصلي (دليل المرجعية)
    status         text NOT NULL DEFAULT 'draft'
                   CHECK (status IN ('draft','approved','executing','paused',
                                     'completed','failed','cancelled')),
    flowplan_plan_id text,                      -- مرجع لوحة FlowPlan (اختياري، غير مطلوب للعمل)
    created_by     text NOT NULL DEFAULT 'basillio',
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX basillio_plans_thread_idx   ON basillio_plans(thread_id, created_at DESC);
CREATE INDEX basillio_plans_status_idx   ON basillio_plans(status) WHERE status IN ('executing','paused');

-- ─────────────────────────── 2) المهام الفرعية ───────────────────────────
CREATE TABLE basillio_tasks (
    task_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id        uuid NOT NULL REFERENCES basillio_plans(plan_id) ON DELETE CASCADE,
    seq            integer NOT NULL,            -- ترتيب العرض داخل الخطة (1,2,3…)
    title          text NOT NULL CHECK (char_length(title) <= 300),
    description    text NOT NULL DEFAULT '',
    agent_id       text NOT NULL CHECK (agent_id IN
                     ('bixo','niro','vira','sira','diva','wavica','fino','tiro','basillio')),
    domain         text NOT NULL,               -- من AGENT_DOMAIN (الوكيل يحدّده)
    status         text NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending','ready','running','waiting_approval',
                                     'succeeded','failed','cancelled','skipped')),
    result_summary text NOT NULL DEFAULT '',    -- ملخص نتيجة التنفيذ (≤2000 حرف)
    provider       text NOT NULL DEFAULT '',    -- المزود الذي نفّذ فعليًا
    attempt        integer NOT NULL DEFAULT 0,  -- عدد المحاولات الفعلية
    max_attempts   integer NOT NULL DEFAULT 2,
    failure_reason text NOT NULL DEFAULT '',
    -- Idempotency:
    idempotency_key text NOT NULL,              -- hash(plan_id, seq, title, agent_id)
    delegation_token uuid,                      -- يُولّد قبل التنفيذ ويُسجل قبل بدء العمل
    executed_at    timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (plan_id, seq),
    UNIQUE (idempotency_key)
);
CREATE INDEX basillio_tasks_plan_status_idx ON basillio_tasks(plan_id, status);
CREATE INDEX basillio_tasks_running_idx     ON basillio_tasks(status) WHERE status IN ('running','ready');

-- ─────────────────────────── 3) اعتماديات DAG ───────────────────────────
CREATE TABLE basillio_task_deps (
    plan_id       uuid NOT NULL,
    task_id       uuid NOT NULL REFERENCES basillio_tasks(task_id) ON DELETE CASCADE,
    depends_on    uuid NOT NULL REFERENCES basillio_tasks(task_id) ON DELETE CASCADE,
    wait_policy   text NOT NULL DEFAULT 'on_success'
                  CHECK (wait_policy IN ('on_success','on_any_terminal')),
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (task_id, depends_on),
    -- لا اعتمادية على نفسها ولا على مهمة في خطة أخرى:
    CONSTRAINT deps_same_plan CHECK (task_id <> depends_on),
    CONSTRAINT deps_pair_unique UNIQUE (depends_on, task_id)
);
-- كل اعتمادية داخل نفس الخطة (فرضه على مستوى القاعدة):
-- (فرض التحقق في الكود قبل الإدراج؛ cross-plan يحتاج join في CHECK غير ممكن مباشرة،
--  لذا يُفرض في حاجز الإدراج البرمجي + اختبار انحدار).

-- ─────────────────────────── 4) أحداث الانتقالات (append-only) ───────────────────────────
CREATE TABLE basillio_task_events (
    event_id    bigserial PRIMARY KEY,
    task_id     uuid REFERENCES basillio_tasks(task_id) ON DELETE SET NULL,
    plan_id     uuid,
    actor       text NOT NULL,                 -- basillio | bixo | owner | system | scheduler
    event       text NOT NULL CHECK (event IN
                ('plan_created','plan_approved','plan_paused','plan_resumed','plan_cancelled',
                 'task_created','dep_added','dep_rejected',
                 'task_ready','task_started','task_succeeded','task_failed',
                 'task_waiting_approval','task_cancelled','task_skipped','task_retried',
                 'execution_claimed','heartbeat','result_verified')),
    detail      jsonb NOT NULL DEFAULT '{}',
    at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX basillio_events_task_idx ON basillio_task_events(task_id, at DESC);
CREATE INDEX basillio_events_plan_idx ON basillio_task_events(plan_id, at DESC);
```

### 1.2 قرارات تصميم مُعلَّلة

| القرار | السبب |
|---|---|
| `UNIQUE(idempotency_key)` | إعادة التنفيذ بعد توقف أو إعادة إرسال لا تُنشئ مهمة ثانية (يُشرح في §6) |
| `UNIQUE(plan_id, seq)` | إعادة إرسال الخطة نفسها من النموذج لا تُكرر المهام |
| `ON DELETE CASCADE` للتبعيات | حذف مهمة يحذف اعتمادياتها بترتيب آمن |
| جدول أحداث منفصل append-only | لا نقص في الأثر؛ الحالة القابلة للاستعلام في `basillio_tasks` والاريخ كله في الأحداث |
| `agent_id` محدود بـ CHECK | لا وكيل غير مسجّل يدخل النظام أبدًا |
| `wait_policy` على مستوى الاعتمادية | يسمح بمسارات «بعد أي نهاية» مستقبلًا دون تعديل الجدول |
| `delegation_token` | ربط كل تنفيذ فعلي بصف واحد لا يتكرر (أساس Idempotency) |
| لا FK بين `plan_id` في الأحداث و`basillio_plans` | الأحداث تبقى موجودة حتى بعد حذف الخطة (أثر لا يُمس) |

### 1.3 الدوال المساعدة (تُنشأ في Migration واحدة)

```sql
-- جاهزية مهمة: كل اعتمادياتها على_success هي succeeded فقط ⇒ ready
CREATE OR REPLACE FUNCTION basillio_is_ready(t basillio_tasks) RETURNS boolean AS $$
  SELECT NOT EXISTS (
    SELECT 1 FROM basillio_task_deps d
    JOIN basillio_tasks dep ON dep.task_id = d.depends_on
    WHERE d.task_id = t.task_id
      AND (d.wait_policy = 'on_success' AND dep.status <> 'succeeded')
  )
$$ LANGUAGE sql STABLE;
```

---

## 2) نموذج TaskPlan والمهام الفرعية

### 2.1 دورة حياة الخطة

```
draft ──(موافقة المالك أو BASILLIO صلاحية تخطيط)──▶ approved
approved ──(بدء أول مهمة جاهزة)──▶ executing
executing ──(كل المهام نهايتها نهائية)──▶ completed | failed
executing/paused ──(إيقاف يدوي)──▶ paused  ──(استئناف)──▶ executing
أي حالة ──(إلغاء من المالك)──▶ cancelled
```

### 2.2 دورة حياة المهمة (الانتقالات المسموحة — آلة حالات صارمة)

```
pending ──(اعتمادياتها مكتملة)──▶ ready
ready ──(claim من BASILLIO: إسناد delegation_token)──▶ running
ready ──(بها مهمة تنتظر موافقة المالك)──▶ waiting_approval ──(بعد الموافقة)──▶ ready
running ──(نجاح)──▶ succeeded     [ثم يُعاد تقييم جاهزية التابعين]
running ──(فشل)──▶ failed         [ثم يُعاد تقييم: إعادة محاولة أم إفشال التابعين]
running ──(انقطاع خدمة)──▶ pending  [recovery؛ يُشرح في المرحلة 5]
أي حالة غير running ──(إلغاء)──▶ cancelled
أي حالة ──(المالك يقول تخطّها)──▶ skipped  [اعتماديات تعتبر مكتملة]
```

**قواعد صارمة:**
- الانتقال يحدث **داخل معاملة واحدة** مع كتابة حدث في `basillio_task_events`.
- لا انتقال رجوعي إلا للثنائي `running→pending` (recovery) المسجّل بـ`actor=scheduler`.
- `succeeded/failed/cancelled/skipped` نهايات نهائية — لا إحياء منها إلا بخطة جديدة.

### 2.3 الربط بالمحادثة والتفويض
- كل خطة مرتبطة بـ`thread_id` المحادثة؛ الرد على المالك يُساق من حالة الخطة لا من ذاكرة النموذج.
- `delegation_token` = نفس آلية `submit_change_request` السابقة في المنطق: يُحجز **قبل** الاستدعاء ويُسجَّل كحدث `execution_claimed`.

---

## 3) محرك إدارة الاعتماديات

### 3.1 الوحدة الجديدة: `app/basillio_planner.py` (تصميم، لا تنفيذ)

```python
class BasillioPlanner:
    async def create_plan(thread_id, owner_request, tasks) -> Plan
    async def add_dependencies(plan_id, deps) -> Result        # مع كشف الدورات
    async def mark_ready(plan_id) -> list[Task]                # كل pending جاهز
    async def claim_ready(plan_id, actor) -> Task | None       # حجز ذري بمقارنة حالة
    async def record_result(task_id, status, summary, provider) -> PlanState
    async def plan_state(plan_id) -> PlanState                  # للعرض والتكامل
    async def recover_interrupted() -> list[Task]              # running بدون heartbeat
```

### 3.2 كشف الاعتماديات الدائرية (Cycle Detection)

**الخوارزمية:** DFS ثلاثي الألوان (white/gray/black) على الرسم `basillio_task_deps` لكل خطة، بحد أقصى مهام = 100 لكل خطة (سقف أمان).

```python
def detect_cycle(plan_id: str) -> list[str] | None:
    """يُرجع مسار الدورة إن وُجد، أو None. يُستدعى قبل كل إضافة اعتمادية."""
    # 1) استعلام واحد يجلب كل (task_id, depends_on) للخطة
    # 2) DFS من كل عقدة غير زارة؛ gray يعني «في السطح الحالي» ⇒ دورة
    # 3) يُرجع أسماء المهام في المسار للعرض على المالك
```

**الفرض الثلاثي:**
1. **برمجيًا** قبل `INSERT` (يُستدعى من `add_dependencies`) — رسالة خطأ عربية تسمّي المسار الدائر.
2. **حاجز DB** في `add_dependencies` بمعاملة `SELECT … FOR UPDATE` على صفوف الخطة (يمنع سباق إضافة اعتماديتين دائرتين من طلبين متزامنين).
3. **اختبار انحدار** دائم يثبت الرفض.

**الاعتمادية الذاتية** (`task_id = depends_on`) مرفوضة على مستوى CHECK في الجدول.

### 3.3 الآلية التشغيلية بعد كل نهاية مهمة

```
record_result(task_id, status) داخل معاملة:
  1. UPDATE basillio_tasks SET status=… WHERE task_id=… AND status='running'
  2. INSERT basillio_task_events(…)
  3. SELECT كل التابعين المباشرين؛ لكل تابع:
       IF basillio_is_ready(t) AND t.status='pending':
           UPDATE … SET status='ready' + حدث task_ready
  4. IF لم يبقَ pending/ready/running/waiting_approval:
         UPDATE الخطة إلى completed/failed + حدث
  5. COMMIT
```

**الإفشال المتسلسل:** إذا فشلت مهمة، كل التابعين عليها بـ`on_success` تُعلَّم `cancelled` تلقائيًا بسبب `upstream_failed:<task_id>`، ويُبلَّغ المالك بالخطة المتبقية القابلة للإعادة.

**إعادة المحاولة:** `attempt < max_attempts` ⇒ إعادة المهمة إلى `pending` (حدث `task_retried`)؛ التابعون يبقون `pending`. فشل نهائي بعد آخر محاولة فقط.

---

## 4) التكامل مع FlowPlan

**المبدأ:** FlowPlan **مرآة عرض**، لا مصدر حالة. PostgreSQL هو المرجع؛ FlowPlan يجعل الخطة مرئية قابلة للمتابعة للمالك.

| العملية | PostgreSQL | FlowPlan |
|---|---|---|
| إنشاء خطة | `INSERT basillio_plans` + مهامها | `create_plan` → `flowplan_plan_id` يُحفظ |
| إضافة مهمة | `INSERT basillio_tasks` + deps | `add_cards` مع `dependencies=[card_id]` المرافق |
| بدء تنفيذ | UPDATE إلى `running` | (لا يُزامَن فوريًا؛ يتحدث عند النهاية) |
| نتيجة | UPDATE نهائي + حدث | تحديث بطاقة بحالة النتيجة |
| فشل الخدمة | — | يُعاد بناء العرض من PostgreSQL عند الاستئناف (FlowPlan لا يُستعاد من نفسه) |

**الترتيب:** يكتب PostgreSQL أولًا، ثم FlowPlan بـbest-effort. فشل FlowPlan لا يفشل التخطيط (يُسجّل تحذيرًا؛ لا مطلوب لواجهة العمل).

**عكس الاتجاه ممنوع:** لا شيء في FlowPlan يغيّر حالة PostgreSQL. تعديل المالك يدويًا على البطاقة لا يعني قرارًا — القرار يمر عبر أدوات BASILLIO وبصلاحية المالك فقط.

---

## 5) منع تكرار التنفيذ (Idempotency)

### 5.1 مفتاح الأمان
```
idempotency_key = sha256(plan_id || seq || title || agent_id)
```
- إعادة إرسال الخطة من النموذج بنفس المهام بترتيبها ⇒ لا تُنشأ مهام جديدة (`ON CONFLICT DO NOTHING` + إرجاع الخطة الموجودة).
- إعادة إرسال `delegate_to_specialist` بعد انقطاع الشبكة على الرد ⇒ نفس `task_id` يُستعاد، لا تنفيذ ثاني.

### 5.2 الحجز الذري (Claim)
```sql
UPDATE basillio_tasks
   SET status='running', delegation_token=gen_random_uuid(),
       attempt = attempt + 1, updated_at=now()
 WHERE task_id=:tid AND status='ready'
RETURNING delegation_token;
```
- `RETURNING delegation_token` مع صفر صفوف = خسر السباق (أمر آخر حجزها) ⇒ لا تنفيذ ثانٍ.
- كل نداء `delegate_to_specialist` يحمل الـtoken؛ النتيجة تُرفض إن الـtoken غير مطابق (واقٍ من نتيجة قديمة متأخرة).

### 5.3 ماذا لو انقطعت الخدمة أثناء `running`؟
- المهمة تبقى `running` بأثر `heartbeat` عند بدئها (جدول أحداث).
- عند الإقلاع: `recover_interrupted()` يجد `running` بلا نتيجة ويعيدها `pending` (حدث `task_retried` بـactor=scheduler) — **بتأكيد المالك في المرحلة 5**، وليس تلقائيًا.
- الحماية القصوى: التنفيذ الفعلي نفسه لا يبدأ إلا بعد `claim` ناجح.

---

## 6) معالجة الفشل والمعاملات المتزامنة

### 6.1 المعاملات
- كل عملية كتابة (إنشاء/إدراج اعتمادية/انتقال حالة/claim) في معاملة واحدة مع أحداثها.
- `claim` بمقارنة الحالة (`WHERE status='ready'`) بدل القفل — آمن مع طلبين متزامنين لأن أحدَهم فقط يحصل على صفوف من `RETURNING`.
- `add_dependencies` بـ`SELECT … FOR UPDATE` على كل مهام الخطة المشار إليها — يمنع سباق الدورات.
- لا قفل عام على الخطة كاملة أثناء التفويض — القفل التسلسلي الحالي في `basillio_runtime` يبقى (بطلب المالك) حتى إثبات سلامة المحرك.

### 6.2 مستويات الفشل واستجابة المحرك

| مستوى | الاستجابة |
|---|---|
| فشل مزود النموذج (موجود حاليًا) | fallback للمزود التالي — لا يمس حالة المهمة |
| فشل تنفيذ المهمة (استثناء) | `failed` + `failure_reason` + إعادة محاولة إن سمح `max_attempts` |
| فشل نهائي | `failed` + إلغاء التابعين + الخطة تُقيَّم |
| انقطاع الخدمة | `running→pending` عند الاستئناف (مرحلة 5) |
| فشل FlowPlan | تجاهل + تحذير — لا يُسقط التخطيط |
| فشل قاعدة البيانات | فشل العملية كلها؛ لا حالة نصف مكتملة (الحدث والحالة معًا) |

### 6.3 التزامن العملي
- **حالًا (مرحلة 1+2):** BASILLIO يكتب الخطة والمهام، لكن التنفيذ **لا يزال بالقفل التسلسلي الحالي** — المحرك يعمل على الحالة لا على التوازي.
- **المرحلة 3 لاحقًا:** القفل يُفتح جزئيًا (مجموعة مستقلة بالتوازي) بعد إثبات سلامة المحرك باختبارات القبول.

---

## 7) الملفات والخدمات المتأثرة

| ملف/خدمة | نوع التأثير |
|---|---|
| `core/agent-orchestrator/app/basillio_planner.py` | **جديد** — محرك الحالة والدورة |
| `core/agent-orchestrator/app/basillio_planner_schema.py` | **جديد** — Migration (create tables + دالة الجاهزية) |
| `core/agent-orchestrator/app/basillio_runtime.py` | **تعديل محدود** — `delegate_to_specialist` يستقبل اختياريًا `task_id`+`delegation_token` ويقرأهما من المحرك؛ **القفل لا يُلمس** |
| `core/agent-orchestrator/app/main.py` | **تعديل محدود** — نقاط مالك: `GET /v1/basillio/plans/{id}`, `POST /v1/basillio/plans/{id}/approve|pause|resume|cancel` |
| `core/agent-orchestrator/app/flowplan_bridge.py` | **تعديل محدود** — مزامنة mirror بعد كل انتقال نهائي |
| `apps/assistant/telegram_bot.py` | **تعديل لاحق** — عرض حالة الخطة أزرار (بعد إثبات المحرك) |
| `tests/unit/test_basillio_planner.py` | **جديد** — اختبارات القبول (§9) |
| `.project/memory/*` | تحديث عند التنفيذ |

**لا يُمس:** `agents.py` (سلاسل المزودين)، `graph.py`، `change_review.py` (دورة NIRO/VIRA مستقلة)، أي جدول موجود، ولا القفل في `basillio_runtime` قبل المرحلة 3.

---

## 8) خطة Migration وRollback

### 8.1 التنفيذ
- وحدة `basillio_planner_schema.py` بنمط `run_ledger.py` الحالي: `ensure_basillio_plan_schema(database_url)` تُستدعى من `lifespan` بعد `ensure_usage_schema` — `CREATE TABLE IF NOT EXISTS` + فهارس + الدالة.
- **غير مدمّرة:** لا DROP ولا ALTER لجدول موجود ولا حذف بيانات.
- تُشغَّل ضمن إقلاع الخدمة؛ أول إقلاع يبني كل شيء.

### 8.2 Rollback
- **كودي:** إزالة استدعاء `ensure_basillio_plan_schema` من `lifespan` + إعادة `delegate_to_specialist` إلى توقيعها الحالي — الخدمة تعمل كما كانت فورًا.
- **قاعدة البيانات:** الجداول الجديدة تبقى بلا ضرر (لا أحد يعتمد عليها بعد التراجع)؛ DROP متاح لاحقًا بقرار مالك منفصل.
- **توافق الحالة:** `thread_id` في الخطة = نفس مفاتيح المحادثة الحالية؛ لا انفصال بين ما قبل وبعد.

### 8.3 خطة التحقق قبل الإعلان
1. إقلاع نظيف مع الجداول الجديدة.
2. إنشاء خطة تجريبية بأدوات BASILLIO (بلا تنفيذ حقيقي).
3. التأكد من الأحداث والاعتماديات واكتشاف دورة.
4. إيقاف/استئناف/إلغاء — كلها على خطة تجريبية.

---

## 9) اختبارات القبول المطلوبة (معايير الإثبات)

### أ) المخطط والإنشاء
- `AC1` إقلاع نظيف يبني الجداول الأربعة + الدالة + الفهارس (idempotent: استدعاء ثانٍ لا يفشل).
- `AC2` رفض `agent_id` خارج القائمة، ورفض `status` خارج القائمة.

### ب) دورة الحياة
- `AC3` انتقال غير مسموح يُرفض (مثلاً `pending→running` بلا claim).
- `AC4` `pending→ready→running→succeeded` يُحدث الخطة إلى `completed` عند انتهاء كل المهام.
- `AC5` claim ذري: طلبان متزامنان على `ready` ⇒ واحد فقط ينجح ويعيد `delegation_token` صحيحًا.

### ج) الاعتماديات
- `AC6` DAG خطي 3 مهام يُنفَّذ بالترتيب؛ كل مهمة لا تبدأ إلا بعد `succeeded` لسابقتها.
- `AC7` DAG مع عقدة مستقلة: تُنجز مهما كانت الاعتماديات الأخرى.
- `AC8` إدراج دورة (A→B→C→A) يُرفض برسالة عربية تسمّي المسار، ولو من طلبين متزامنين.
- `AC9` اعتمادية ذاتية تُرفض على مستوى CHECK.
- `AC10` اعتمادية cross-plan تُرفض في حاجز الإدراج.
- `AC11` فشل مهمة يُلغي تابعيها بـ`upstream_failed` ويُقيّم الخطة `failed`.
- `AC12` إعادة محاولة ضمن `max_attempts` تعيد المهمة `pending` ولا تُلغي التابعين؛ تجاوز الحد ⇒ فشل نهائي.

### د) Idempotency
- `AC13` إرسال نفس الخطة مرتين ⇒ نفس `plan_id` ونفس المهام، لا تكرار.
- `AC14` `claim` ثم نتيجة قديمة بـtoken غير مطابق ⇒ مرفوضة.
- `AC15` `ON CONFLICT` على `idempotency_key` لا يُنشئ صفًا ثانيًا.

### هـ) التكامل
- `AC16` إنشاء خطة بـFlowPlan يُحفظ `flowplan_plan_id`؛ فشل FlowPlan لا يفشل الخطة.
- `AC17` الحالة النهائية في FlowPlan تعكس PostgreSQL (مرآة، لا مصدر).
- `AC18` لا مسار يكتب في PostgreSQL من تعديل يدوي على FlowPlan.

### و) التكامل مع التشغيل الحالي
- `AC19` القفل التسلسلي في `delegate_to_specialist` **يبقى كما هو** (اختبار يفشل إن حُرّف).
- `AC20` مهام BASILLIO الحالية بلا خطة ما زالت تعمل (توافق خلفي كامل).

**معيار التمرير الكلي:** 20/20 ناجحًا قبل أي فتح للقفل التسلسلي.

---

## 10) ما لا يُنفَّذ في هذه المرحلة (حدود صريحة)

- ❌ إزالة أو تخفيف القفل التسلسلي (مرحلة 3).
- ❌ حكم تحقق مستقل (مرحلة 4).
- ❌ استئناف تلقائي (مرحلة 5 — المحرك يجهّز الحالة فقط: `running→pending` المسجّل).
- ❌ أي تعديل على `graph.py` أو سلاسل المزودين أو دورة `change_review`.
- ❌ حذف أي بيانات أو DROP أي جدول.

---

## 11) اعتماد مشروط من المالك (2026-11-29) — الشروط الأربعة مُدمجة

المالك اعتمد التصميم **مشروطًا** بالأربعة التالية، وجميعها مُدمجة في هذا الإصدار:

### شرط 1) Lease Recovery للمهام المحجوزة ثم المتوقفة
- كل `claim` يكتب حدث `execution_claimed` مع `heartbeat_at` في نفس المعاملة.
- عند الإقلاع: `recover_interrupted()` يكتشف `running` تجاوزت `lease_timeout_seconds` (افتراضي 900) بلا نتيجة، ويعيدها `pending` بحدث `lease_recovered` (actor=scheduler).
- **النتائج القديمة محمية:** النتيجة تحمل `delegation_token`؛ بعد `lease_recovered` يُبطل الـtoken القديم (يُسجّل بطلانه في الحدث)، وأي نتيجة متأخرة بتoken غير مطابق تُرفض بحدث `stale_result_rejected`. لا نتيجة تُقبل لمهمة ليست `running` ولا بtoken غير حالي.
- معيار القبول الجديد: `AC21`–`AC24` (§9-بديل أدناه).

### شرط 2) تثبيت السقوف مع الفصل
- `MAX_TASKS_PER_PLAN = 100` (سقف تخطيط — يُفرض عند إنشاء/إضافة مهام) — ثابت في `Settings`.
- `MAX_DELEGATIONS_PER_CYCLE = 5` (سقف دورة تشغيل — يبقى في `basillio_runtime` كما هو) — ثابت مستقل لا يتأثر بسقف الخطة.
- الفصل الصريح: سقف الخطة يحدد **حجم المخطط**، وسقف الدورة يحدد **عدد التنفيذات في استدعاء واحد**. خطة بـ30 مهمة تعمل عبر عدة دورات، لا دورة واحدة.
- معيار القبول الجديد: `AC25`, `AC26`.

### شرط 3) Migration Versioning وفحص توافق Schema
- جدول `basillio_schema_migrations(version text PRIMARY KEY, applied_at timestamptz, description text)` — كل migration بمعرّف `V1__basillio_taskplan.sql`.
- `ensure_basillio_plan_schema` يطبق المigrations غير المطبقة **بالترتيب** داخل معاملة واحدة لكل نسخة، ويسجل في الجدول.
- **فحص توافق قبل تشغيل المحرك:** عند الإقلاع، إن وُجد أي نسخة سابقة أقل من النسخة المطلوبة ⇒ فشل واضح بـ«schema قديم — شغّل migration» بدل الصمت؛ وإن كانت أحدث من الكود ⇒ فشل «schema أحدث من الكود — حدّث الكود» (حماية من رولباك جزئي).
- التراجع: نسخة سابقة تبقى؛ التراجع الكودي يعطل استخدامها فقط. DROP غير مسموح بلا موافقة مسبقة منفصلة.
- معيار القبول الجديد: `AC27`–`AC29`.

### شرط 4) اختبارات التزامن والاستمرارية (مُدمجة مع AC5/AC13–AC15 الحالية)
- تزامن: `AC5` (claim سباق) + `AC30` (نتيجتان متزامنتان بtoken واحد صحيح ⇒ واحدة تُقبل والثانية `stale_result_rejected`).
- انتهاء الحجز: `AC22`/`AC23` (lease timeout + بطلان token).
- منع التنفيذ قبل الاعتماديات: `AC6` + `AC31` (محاولة claim على مهمة تبعياتها غير مكتملة ⇒ مرفوضة).
- منع النتائج القديمة: `AC14` + `AC24` + `AC30`.
- استمرارية الخطط بعد Restart: `AC32` (خطة executing → restart الخدمة → المحرك يجدها بحالتها الصحيحة ومهامها كما هي، بلا إعادة إنشاء).

### تجميد نطاق المرحلة (مؤكد من المالك)
- يُنفَّذ **TaskPlan + DAG فقط**.
- ❌ لا توازٍ (القفل التسلسلي يبقى كما هو بلا تغيير).
- ❌ لا تحقق مستقل من نتائج الوكلاء.
- ❌ واجهة Telegram للخطط: **مؤجلة** (تُبنى بعد إثبات المحرك).
- ❌ ممنوع حذف بيانات أو تعديل جداول قائمة دون Migration واضحة وموافقة مسبقة.
- ❌ لا إعلان نجاح المرحلة إلا بعد: نجاح اختبارات القبول **و** تشغيل فعلي مثبت.

---

## 11-ب) جدول AC1–AC32 كاملًا بشروط النجاح

| AC | الاختبار | شرط النجاح (كيف يعرف الاختبار أنه نجح) |
|---|---|---|
| AC1 | إقلاع نظيف | الجداول الأربعة + الدالة + الفهارس موجودة؛ استدعاء ثانٍ idempotent بلا خطأ |
| AC2 | قيود الحقول | `agent_id` خارج القائمة و`status` خارجها يُرفضان من CHECK |
| AC3 | انتقال غير مسموح | `pending→running` بلا claim يُرفض من الحاجز برسالة سبب |
| AC4 | دورة حياة كاملة | خط بسيط pending→ready→running→succeeded ⇒ الخطة `completed` عند انتهاء الكل |
| AC5 | سباق الـclaim | طلبان متزامنان على `ready` ⇒ واحد فقط `RETURNING` يرجع صفًّا، والثاني صفر صفوف |
| AC6 | تنفيذ DAG خطي | 3 مهام A→B→C: B لا تُنقل `ready` إلا بعد `A.status='succeeded'`، وC بعد B |
| AC7 | عقدة مستقلة | مهمة بلا تبعيات في خطة مرتبطة تصل `ready` فورًا مهما كان الآخرون |
| AC8 | كشف دورة | إدراج A→B→C→A يُرفض برسالة تسمّي المسار؛ ولو من طلبين متزامنين |
| AC9 | اعتمادية ذاتية | `(task_id = depends_on)` مرفوضة من CHECK |
| AC10 | cross-plan | اعتمادية بين خطتين مرفوضة في حاجز الإدراج |
| AC11 | إفشال متسلسل | فشل A يُلغي تابعيه بـ`upstream_failed` ويقيّم الخطة `failed` |
| AC12 | إعادة محاولة | `attempt<max_attempts` ⇒ `pending`؛ تجاوز الحد ⇒ `failed` نهائي |
| AC13 | تكرار الخطة | إرسال الخطة مرتين ⇒ نفس `plan_id` والمهام، صفر تكرار |
| AC14 | نتيجة قديمة | نتيجة بtoken غير مطابق تُرفض بحدث `stale_result_rejected` |
| AC15 | UNIQUE idempotency | `ON CONFLICT` لا يُنشئ صفًّا ثانيًا |
| AC16 | FlowPlan اختياري | فشل FlowPlan لا يفشل الخطة؛ `flowplan_plan_id` يبقى NULL |
| AC17 | مزامنة المرآة | الحالة النهائية في FlowPlan تعكس PostgreSQL |
| AC18 | لا عكس للاتجاه | تعديل يدوي على بطاقة FlowPlan لا يغيّر حالة PostgreSQL |
| AC19 | القفل يبقى | اختبار يفشل إن حُرّف القفل التسلسلي في `basillio_runtime` |
| AC20 | توافق خلفي | مهام BASILLIO الحالية بلا خطة تعمل كما هي |
| AC21 | Lease Recovery | `running` تجاوزت `lease_timeout` ⇒ `pending` بحدث `lease_recovered` (actor=scheduler) |
| AC22 | بطلان token | بعد recovery، النتيجة القديمة بtoken المنتهي تُرفض صراحة |
| AC23 | تكوين مهلة | `lease_timeout_seconds` قابل للضبط في Settings (افتراضي 900) |
| AC24 | نتيجة لحالة خاطئة | نتيجة لمهمة ليست `running` تُرفض دائمًا |
| AC25 | سقف الخطة | إنشاء خطة بـ101 مهمة يُرفض (MAX_TASKS_PER_PLAN=100) |
| AC26 | فصل السقوف | تغيير سقف الدورة لا يغير سقف الخطة والعكس (ثابتان مستقلان في Settings) |
| AC27 | versioning | الجدول يسجل نسخة `V1__basillio_taskplan` بتاريخ التطبيق |
| AC28 | schema أقدم | كود يتوقع V1 على DB بلا V1 ⇒ فشل واضح «شغّل migration» |
| AC29 | schema أحدث | كود أقدم على DB بها V1 ⇒ فشل «schema أحدث من الكود» |
| AC30 | تزامن النتائج | نتيجتان متزامنتان بنفس token ⇒ واحدة `succeeded` والثانية مرفوضة |
| AC31 | claim قبل الاكتمال | claim على مهمة تبعياتها غير مكتملة ⇒ مرفوضة |
| AC32 | استمرارية بعد restart | خطة executing → restart الخدمة → نفس `plan_id` و`status` و`task statuses` بلا إعادة إنشاء |

## 11-ج) خطة التنفيذ وخطواتها (بترتيب الإسناد)

| الخطوة | العمل | الملف | التحقق قبل الانتقال |
|---|---|---|---|
| 1 | Migration versioning (جدول النسخ + فحص التوافق) | `basillio_planner_schema.py` (جديد) | AC27–AC29 |
| 2 | إنشاء الجداول + الدالة + الفهارس | نفس الملف | AC1, AC2 |
| 3 | محرك الحالة: create/claim/record/ready | `basillio_planner.py` (جديد) | AC3, AC4, AC5, AC30 |
| 4 | DAG: إدراج + كشف دورات + تقييم جاهزية | نفس الملف | AC6–AC12, AC31 |
| 5 | Idempotency + delegation_token | نفس الملف | AC13–AC15, AC14, AC24 |
| 6 | Lease Recovery + Settings | نفس الملف + `config.py` | AC21–AC23 |
| 7 | ربط `delegate_to_specialist` (بلا لمس القفل) | `basillio_runtime.py` | AC19, AC20 |
| 8 | نقاط المالك للقراءة والتحكم | `main.py` | AC17, AC18 |
| 9 | FlowPlan mirror (best-effort) | `flowplan_bridge.py` | AC16, AC17 |
| 10 | التشغيل الفعلي المثبت | systemd + curl | AC32 + لقطات من قاعدة البيانات |

**لا يُنفَّذ:** توازٍ، تحقق مستقل، واجهة Telegram للخطط.

## 11-د) مخاطر التنفيذ وتخفيفها

| الخطر | الاحتمال | الأثر | التخفيف |
|---|---|---|---|
| سباق claim بين طلبين | متوسط | تنفيذ مزدوج | `RETURNING` ذري؛ AC5 يثبت |
| نتيجة قديمة بعد recovery | متوسط | تلويث النتيجة | بطلان token + AC22/AC24 |
| دورة اعتماديات تُدرج متزامنًا | منخفض | خطة معلقة | FOR UPDATE في الحاجز + AC8 |
| schema قديم بعد رولباك | منخفض | فشل صامت | فحص توافق + AC28/AC29 |
| فشل FlowPlan أثناء المزامنة | مرتفع | إزعاج | best-effort + تحذير + AC16 |
| زيادة الاستعلامات (لكل نهاية تابعين) | منخفض | بطء | فهارس (plan,status) + دالة SQL جاهزية STABLE |
| إقلاع بمخطط غير مكتمل | منخفض | انهيار | فحص التوافق يفشل مبكرًا برسالة واضحة |
| تجاوز سقف الدورة (5) بسهو | منخفض | نفاد رصيد | ثابت مستقل + AC26 |
| أدوات المحرك تُستخدم من غير BASILLIO | منخفض | تجاوز صلاحية | الحاجز يتحقق actor=bascillio فقط؛ أدوات المالك نقاط مالك فقط |


1. ✅/❌ اعتماد المخطط أعلاه (الجداول الأربعة، الحالات، المحرك).
2. ✅/❌ اعتماد سقف 100 مهمة لكل خطة و5 مهام لكل دورة BASILLIO (الحد الحالي).
3. ✅/❌ اعتماد أن FlowPlan مرآة لا مصدر.
4. ✅/❌ السماح بتنفيذ Migration (`CREATE TABLE IF NOT EXISTS` فقط) ضمن إقلاع الخدمة.
5. ✅/❌ عرض حالة الخطة على تليجرام الآن أم بعد إثبات المحرك باختبارات القبول.

## 11-ه) إثبات التشغيل الفعلي (مُنجز 2026-11-29 — حقائق لا نوايا)

المصدر: جولة تنفيذ في جلسة باسل، إعادة تشغيل خدمة `bixoheroai-agent-orchestrator.service` عبر `systemctl --user restart` (بلا kill يدوي، وفق ADR-034/035)، والتحقق من systemd + `ss` معًا.

| الإثبات | الحقيقة المرصودة | المصدر/التاريخ | الثقة |
|---|---|---|---|
| Migration V1 مطبّقة | صفّ `V1__basillio_taskplan` بتاريخ 2026-11-29 22:29:34+02 في `basillio_schema_migrations` | PostgreSQL `bixoheroai_orchestrator` | مرصود |
| الجداول الأربعة موجودة | `basillio_plans`, `basillio_tasks`, `basillio_task_deps`, `basillio_task_events` | `\\dt` بعد الإقلاع | مرصود |
| اختبارات القبول | **تصحيح للجولة الأولى**: 36 اختبارًا في `test_basillio_planner.py` تغطي AC1–AC32 **عدا AC17/AC18** (مؤجلتان مع المرآة بقرار المالك) + AC33–AC37 + AC38. عبارة «32/32» السابقة كانت غير دقيقة — AC7/AC16/AC29 كانت ناقصة حتى جولة المراجعة. المجموعة الكاملة **1335 ناجحًا** | pytest (قاعدة تجريبية معزولة `bixo_planner_test` تُبنى وتُهدم لكل جلسة) | مرصود |
| AC32 على خدمة حية | خطة نُشئت 22:30:05 ثم `systemctl restart` فعلي 22:30:42 ثم قراءتها كاملة بنفس plan_id وحالتها | curl + systemctl journal | مرصود |
| دورة DAG حية عبر API | ready → claim(bixo) → heartbeat → succeeded → نتيجة قديمة مرفوضة (`stale_result_rejected`) → claim(niro) بعد اكتمال الأول → succeeded → الخطة `completed` (plan `bfc49ad0-78d2-4468-bd92-c3235693ee56`) | curl | مرصود |
| Lease Recovery حي | claim → `POST /v1/basillio/planner/recover?lease_timeout_seconds=0` ⇒ `recovered_count=1`؛ النتيجة بالتوكن القديم مرفوضة؛ الخطة عادت pending | plan `826939cd-…` ثم أُلغيت | مرصود |
| إيقاف/استئناف/إلغاء | نقاط مالك تعمل؛ خطة منتهية ترفض الإلغاء (انتقال صارم) | AC33–AC34 + curl | مرصود |
| قيد مرصود | مرآة FlowPlan تُرجع 502 صريح: `Read-only file system: data/flowplan/session.json` — البيئة (95-workspace-write) تمنع الكتابة من الخدمة؛ المرآة best-effort لا تؤثر على PostgreSQL. يحتاج قرار مالك إن أُريد تفعيلها (تغيير sandbox أو رفع المزامنة لوكيل بصلاحية كتابة) | curl | مرصود |
| القيد الأمني على السجل | سطر بدء "TaskPlan schema ready" يستخدم INFO وخدمة الإنتاج بلا basicConfig للمستوى INFO؛ الدليل بدلًا منه هو صف المهاجرة والجداول (أعلاه) | journalctl | مرصود |


## 11-و) أدلة مراجعة المالك (2026-11-29 — بعد قرار القبول المبدئي)

اكتشافات المراجعة (حقائق):
1. **خطأ AC29 أُصلح**: نسخة schema غير معروفة (أحدث من الكود، مثل V99) كانت تُعامل خطأً كـ«قديم» — الآن تُرفض صراحة «schema أحدث من الكود» (`basillio_planner_schema.py`).
2. **AC16 أُصلح**: `mirror_plan_to_flowplan` لم تكن تلتقط فشل `create_flowplan_plan` — الآن تُرجع `flowplan_rejected` ولا تُفسد الخطة.
3. **الاختبارات الناقصة أُضيفت**: AC7 (عقدة مستقلة)، AC16 (فشل المرآة لا يفشل الخطة)، AC29 (schema أحدث ⇒ فشل)، AC38 (إعادة المحاولة بلا تنفيذ مكرر: 2×execution_claimed، 1×failed، 1×retried، 1×succeeded، العداد attempt=2).
4. **صلاحيات المالك**: `tests/unit/test_basillio_plan_auth.py` (35 اختبارًا) — بلا توكن ⇒ 401 على كل نقطة BASILLIO؛ توكن خاطئ ⇒ 401؛ توكن DIVA لا يعبر بوابة المالك؛ التوكن الصحيح يعبر. **إفصاح**: وضع المراجعة نشط في الإنتاج (`BIXOHEROAI_AUTH_REVIEW_MODE=true` على loopback) ⇒ النقاط مفتوحة فعليًا محليًا الآن (curl بلا توكن ⇒ 200) — قرار إلغاء وضع المراجعة للمالك (drop-in قائم من قرار سابق).
5. **عدادات المحاولات**: attempt تصاعد حقيقي (لا تصفير عند إعادة الحجز)؛ التوكن يُبطل عند كل retry (token_epoch+1) — لا أثر جانبي مكرر (AC38).

**ما زال ساريًا:** القفل التسلسلي في `basillio_runtime.py` لم يُلمس (AC19/AC20 ضمن 32 الاختبار). التوازي والتحقق المستقل وواجهة تليجرام للخطط غير منفذة — بانتظار قرار المالك.
