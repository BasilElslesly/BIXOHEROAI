# تصميم تأمين المصادقة — منصة BIXO الموحدة (المرحلة ١: تصميم فقط)

**التاريخ:** 2026-11-29 · **الحالة:** بانتظار موافقة المالك — لم يُنفَّذ أي تعديل
**الجولة الثانية (2026-11-29 ليلًا):** دمج شروط المالك السبعة (Argon2id، جدول مسارات كامل، تدوير متزامن، كوكي وSecure، اختبارات إضافية، الدخول الأول والاستعادة، ثوابت التراجع). التنسيق: صاحب الوثيقة الأصلية (cd21839f) اختار الكتابة ثم لم يسلّمها خلال سقف التنسيق (10 دقائق)، فتولّى خيط مراجعة المالك (26571990) الكتابة بنص متفق عليه سلفًا؛ أي إضافة من صاحب الوثيقة تُدمج بعدها مع ذكر مصدرها.
**النطاق:** مسارات المصادقة في `web_chat.py` و`/command-center` و`/hud` و`/api/cc/*` و`/api/cc/hud/*`، وعلاقها بمنفذ المنسق 8034
**خارج النطاق:** فتح المنفذ للشبكة/الهاتف، تغيير قاعدة البيانات بما لا يخص الجلسات، تغيير صلاحيات النظام، Git

---

## ١. الأدلة الحية التي بُني عليها التصميم (لقيستُها الآن، لا استنتاج)

### ثغرة أ — الويب يمنح هوية المالك لكل طلب من 127.0.0.1 بلا كلمة مرور
`apps/assistant/web_chat.py:156-176` (`_is_local_owner_request`) ثم `:179-192`:
إذا كان `request.client.host` حلقيًا والـ Host من `{localhost,127.0.0.1,::1}` ⇒ تُرجَع سجلّة المالك الفعلية من `bixo_accounts` **بلا كوكي وبلا كلمة مرور** (مع تخطي `parse_session_token` بالكامل).
النتيجة: كل المسارات المحمية بـ`require_session`/`require_owner_session`/`command_center.require_owner` (الذي يُحقن من نفس الدالة، `command_center.py:52-63`، و`hud.py:56-59`) مفتوحة لأي عملية محلية على الجهاز — بما فيها أي كود ينفّذه وكيل أو أي عملية بـuid=1000.
إثبات: `curl http://127.0.0.1:8035/command-center` بلا كوكي = **200 (75377 بايت)**، و`/api/cc/hud/state` = **200**، و`/api/login` غير ضروري إطلاقًا.

### ثغرة ب — المنسق 8034 بلا توكين ملكية أصلًا (وضع المراجعة)
`~/.config/systemd/user/bixoheroai-agent-orchestrator.service.d/99-auth-review-mode.conf` ⇒ `BIXOHEROAI_AUTH_REVIEW_MODE=true`، و`core/agent-orchestrator/app/auth.py:49-56,108-116` يجعل أي مستدعٍ حلقي = المالك (`user_id=basil`) على كل مسارات `require_owner_access`.
إثبات حي (بدون تنفيذ أي فعل):
| المسار | بلا توكين |
|---|---|
| `GET /v1/agent/approvals` | **200** |
| `GET /v1/system/service-drift` | **200** |
| `GET /v1/system/privileged-status` | **200** |
| `POST /v1/agent/run` (جسم فارغ) | **422** — تجاوز المصادقة ووصل إلى التحقق |
| `/health` | `"auth": "disabled_review_mode"` |

**التركيب الأخطر:** أي ملف يُنزَّله المتصفح (صور/Markdown/HTML من SIRA أو الذاكرة) قد تستدعيه صفحة محلية بصلاحيات المالك؛ ومع 8034 بلا مصادقة و8035 بلا كلمة مرور تختفي الحدود بين «قارئ» و«منفّذ». وPUT/POST على `/v1/system/estop` و`/v1/agent/approve` و`/v1/basillio/plans/*` و`/v1/identity/accounts` كلها ضمن هذا النطاق.

### نقاط صحيحة حاليًا (لا نغيرها)
- المصادقة على 8034 بالتوكين ثابتة الوقت (`hmac.compare_digest`) وتُغلق عند عدم الإعداد (503).
- هوية DIVA الموقّعة تُحلّ قبل وضع المراجعة، فلا خلط مستأجرين.
- المستمع: `127.0.0.1:8035` و`127.0.0.1:8034` (تحقّق `ss` + `systemctl` معًا، drift = 0). `auth_review_mode_effective` يعيد المصادقة تلقائيًا لو تحوّل المستمع لغير حلقي — حارس جيد يبقى.
- الكوكي الحالية `HttpOnly` + `SameSite=Strict` + `Path=/` (`web_chat.py:143-153`).
- تسجيل الدخول: حد 5 محاولات/5 دقائق لكل `host:email`، والتسجيل بدعوة، و`verify_login` لا يسرّب الهاش.
- `bixoheroai-telegram` يقرأ `%h/.config/bixoheroai/owner-api.env` (توكين موجود، طول 64) ⇒ bots التليجرام تحمل توكين حقيقيًا.
- `command_center._headers()` و`web_chat:444-446` يرسلان توكين المالك عند استدعاء 8034 ⇒ المنصة لا تحتاج وضع المراجعة لتعمل.
- `apps/niro/rd_cycle.py:144` يستخدم توكين NIRO الموقّع، لا وضع المراجعة ⇒ لا ينكسر.

### نقطة تصميم ناقصة (تظهر مع الإصلاح)
`identity.issue_session_token` توكن HMAC بدون `jti` (identity.py:115-133) ⇒ **لا إبطال**؛ `POST /api/logout` يمسح الكوكي فقط والطرف الموقّع يحتفظ بجلسة صالحة حتى 12 ساعة. «إبطال الجلسة» المطلوب لا يتحقق بدون حالة على الخادم.

---

## ٢. نموذج التهديد

**الأصول:** حساب المالك وصلاحياته الكاملة (ADR-036) · كلمة مرور المالك وهاشها · ذاكرة المحادثات والمعرفة · الموافقات وبوابة الأفعال · سجلّات العمليات · محفظة FINO وإعداداته · مفاتيح الوكلاء والمزودات · الميكروفون (HUD) · صحة النظام (estop، خدمات).

**المهاجمون المفترضون:**
1. **عملية محلية غير موثوقة** (أولوية): أي كود بـuid=1000 — وكيل برمجيات، حزمة npm/pip، سكربتنزّله صفحة، MCP خادم معطوب. اليوم: يملك المالك بلا كلمة مرور (أ) وبلا توكين (ب).
2. **صفحة ويب/محتوى يُعرض في متصفح المالك** (XS‌O‌F عبر نتائج بحث/ملفات) — اليوم يكفي fetch حلقي بلا كوكي، ومع 8034 بلا مصادقة لا يلزم حتى نفس الأصل.
3. **إعادة توجيه/سرقة الكوكي عبر CORS أو وسيط محلي** — التخفيف الحالي `SameSite=Strict` بلا `Origin` check صريح.
4. **تخمين كلمة المرور** — mitigated بحد المحاولات، لكن الحصر في عملية واحدة وزائلة.
5. **رموز/نسخ متسرّبة** — ملف `owner-api.env`، سجلات، لقطات.
6. **DNS-rebinding/Host مضلّل** — `request.url.hostname` يتبع Host؛ الحارس الحالي يسمح بـ`localhost` فقط، لكنه يسقط مع أي تفافير حلقي (port-forward).
7. **المستخدم الثانوي (DIVA) يصعد لمالك** — ممنوع بالدور، لكن يجب أن يبقى كذلك بعد الإصلاح.

**فرضيات تبقى صالحة:** لا TLS على 8035 (حلقي فقط)؛ `Secure` على الكوكي لا يعمل على http، لذلك نعتمد `HttpOnly`+`SameSite=Strict`+فحص `Origin`. المصادقة تُقيس الجلسة، ولا تُغني عن بوابة الموافقة على الأفعال الخطرة (تبقى كما هي).

---

## ٣. آلية المصادقة المقترحة

### ٣.٠ كلمة المرور: التخزين بArgon2id، حد المحاولات، القفل، والاستعادة (شرط المالك 1 و6)

**الوضع الحالي المرصود (لا استنتاج):**
- التخزين: `pbkdf2_sha256$600000$<salt_hex>$<digest_hex>` — `identity.py:25` `PBKDF2_ITERATIONS = 600_000`، `hash_password` (:90-95)، التحقق `verify_password` (:98).
- الحد الحالي: `MAX_LOGIN_FAILURES = 5` و`LOCKOUT_SECONDS = 300` لكل `host:email` في `_login_failures` dict **بالذاكرة فقط** (`web_chat.py:62-67,81-115`) — زائل عند إعادة التشغيل، ولا يُشارك بين أي workers مستقبلية.
- حزمة `argon2-cffi` **غير مثبتة** في venv (ModuleNotFoundError — مرصود). تثبيتها في مرحلة التنفيذ يحتاج إذنًا صريحًا (تثبيت حزمة خارج صلاحيات الأدوات الروتينية).

**المواصفة المعتمدة للتصميم:**

| البند | المواصفة |
|---|---|
| الخوارزمية | **Argon2id**: `time_cost=3, memory_cost=65536 (64 MiB), parallelism=2` (OWASP 2024). عبر `argon2-cffi`، الإصدار `argon2.PasswordHasher` |
| التوافق مع الموجود | تحقق **مزدوج الصيغة**: `verify_password` يقبل `pbkdf2_sha256$` (الحالي) و`argon2id$`. عند أول دخول ناجح بهاش قديم ⇒ **rehash-on-login** إلى Argon2id بلا migration قسري للبيانات |
| مكتبة بديلة إن رُفض التثبيت | `hashlib.scrypt` (stdlib) كخطة (ب) مؤقتة بمعاملات n=2^17, r=8, p=1 — لا أبقى pbkdf2 وحده طويل الأمد. القرار للمالك عند التنفيذ |
| حد المحاولات | **ثلاث طبقات مستقلة**: (أ) لكل `host:email` — 5 فشل/5 دقائق (كما اليوم)؛ (ب) لكل حساب — 10 فشل/15 دقيقة عبر **جدول DB** `bixo_login_failures(key, count, window_start, locked_until)` (يموّح إعادة التشغيل)؛ (ج) عالمي — 200 فشل/دقيقة مع جواب 429 و`Retry-After` |
| القفل المؤقت | تأخير أسي: القفل = `min(300 * 2^(المحاولات الزائدة), 3600)` ثانية. النجاح يمسح عدّاد (أ) فقط؛ عدّاد (ب) يبقى للتدقيق. فشل القاعدة ⇒ **رفض الدخول مغلقاً (503)** لا فتحًا |
| الاستعادة الآمنة | **لا استعادة بريد آلية في هذه المرحلة** (OTP غير مثبتة — §5-ب). المسار: (1) تغيير كلمة المرور من جلسة صالحة (`/api/account/password` + كلمة المرور الحالية + إبطال باقي الجلسات)؛ (2) فقدان كلمة المرور كليًا ⇒ إعادة إصدار حساب بواسطة المالك عبر بوت تليجرام بمسار مُدقَّق (elevation + مراجعة + سجل في `privileged_audit.jsonl`) ينشئ هاشًا جديدًا ويبطل كل الجلسات. **ممنوع** أي استعادة تعتمد على الاستثناء الحلقي الملغى |
| أسرار الدخول | كلمة المرور لا تُسجل إطلاقًا (لا في الـlogs ولا في الـevents)؛ جواب الدخول الفاشل موحّد دائمًا «البريد أو كلمة المرور غير صحيحة» (كما اليوم `identity.py:190-192`) — لا كشف لموجود الحساب |

### ٣.٠-ب خصائص الكوكي كاملةً + اختبار Secure على HTTP الحلقي (شرط المالك 2)

| الخاصية | القيمة | السبب |
|---|---|---|
| `HttpOnly` | ✓ (كما اليوم) | منع قراءة JS للجلسة |
| `SameSite` | `Strict` (كما اليوم) | منع CSRF عابر-الموقع؛ إضافة فحص `Origin` طبقة ثانية (§3.3) |
| `Path` | `/` | كوكي واحدة للموقع كله |
| `Domain` | **يُحذف الخاصية إطلاقًا** (host-only) | بلا `Domain` لا تُرسل الكوكي إلا لنفس المضيف تمامًا — أضيق نطاق ممكن |
| `Secure` | **شرطي**: يُضبط فقط عندما يكون الطلب HTTPS. على HTTP الحلقي الحالي لا يُضبط | انظر الاختبار أدناه |
| `Max-Age` | = ttl الجلسة (12h مطلق) | |

**اختبار توافق Secure مع HTTP الحلقي (يُنفّذ ويُوثق نتيجته قبل الاعتماد):**
- الحقيقة المرصودة: Chrome ≥89 وFirefox ≥75 يعاملان `localhost` أصلًا موثوقًا ويقبلان كوكي `Secure` على `http://localhost`، لكن **السلوك غير مضمون** لـ`http://127.0.0.1` وعلى متصفحات أخرى.
- الاختبار: 3 حالات مع كوكي `Secure` (a) `http://localhost:8035` (ب) `http://127.0.0.1:8035` (ج) بعد إعادة تشغيل المتصفح — يُنادى الصفحات؛ إن رفض المتصفح إرسالها ⇒ يُفعَّل `Secure` فقط عند HTTPS ولا يُضبط في الإطلاق الحلقي الحالي، **بلا أي تراجع عن بقية الخصائص**.
- القاعدة القرارية: الافتراضي `Secure` فقط مع HTTPS؛ تسليم «Secure=true دائمًا» ينتظر يوم TLS، ويُسجَّل في §7 كخطر متبقٍ لا كخصلة محققة.

### ٣.١ إلغاء «حلقي = مالك»
- حذف `_is_local_owner_request` ومسارها من `account_from_request` — **لا استثناء IP/منفذ إطلاقًا**. المصدر الوحيد للهوية: كوكي جلسة موقّعة + مسجلة.
- حارس برمجي في الاختبارات: طلب من `127.0.0.1` بلا كوكي على `/command-center`، `/api/cc/hud/state`، `/api/chat` ⇒ **401** (نفس الـassertion لكل مسار محمي، عبر جدول مسارات).
- إبقاء `host in {localhost,127.0.0.1,::1}` كشرط **مضيف** (رفض Host المجهول بـ421/400) لا كشرط هوية.

### ٣.٢ جلسة موثّقة قابلة للإبطال (جداول حقيقية، لا JWT فقط)
نموذج هيبريد: كوكي = **رمز عشوائي غير شفاف** (opaque)，والخادم يملك السجل.

`core/agent-orchestrator/app/identity.py` — DDL جديد (migration ضمن الأسلوب الحالي `ensure_tables`، `CREATE TABLE IF NOT EXISTS`):
```
bixo_web_sessions(
  id BIGSERIAL PRIMARY KEY,
  token_hash TEXT UNIQUE NOT NULL,        -- sha256(opaque_token)، لا الرمز نفسه
  account_id BIGINT NOT NULL REFERENCES bixo_accounts(id) ON DELETE CASCADE,
  csrf_hash  TEXT NOT NULL,               -- sha256(csrf_token)
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at TIMESTAMPTZ NOT NULL,        -- مطلق: min(now+TTL, 7d)
  revoked_at TIMESTAMPTZ,                 -- إبطال: logout / كلمة مرور / إلغاء
  rotate_after TIMESTAMPTZ,               -- موعد التدوير التالي (30 min)
  user_agent TEXT,                        -- نص العميل فقط، لا أسرار
  peer_ip TEXT
)
```
فهارس: `token_hash` (فريد جزئي حيث `revoked_at IS NULL`)، `account_id`، `expires_at`.

دوال جديدة: `create_session(...) -> (row, opaque_token, csrf_token)`، `resolve_session(database_url, token) -> (account_id, csrf_hash) | None` (تتحقق من `revoked_at`، `expires_at`، وتُحدّث `last_seen_at`)، `revoke_session(token_hash)`، `revoke_sessions_for_account(account_id, reason)`، `purge_expired_sessions()` (تستدعى في `_lifespan` كل إقلاع + عدّاد دوري).

`web_chat.py`:
- `COOKIE_NAME = "bixo_web_session"` → القيمة تصبح 256-bit `secrets.token_urlsafe(32)`. الرمز لا يظهر في أي سجل ولا يُطبع.
- `set_session_cookie(...)` يبقى `HttpOnly`, `SameSite=Strict`, `Path=/`, `Secure=HTTPS`, `Max-Age=ttl`، مع `Cache-Control: no-store` على الاستجابات الحاملة.
- **Policy:** مطلق 12h (كما اليوم) + خمول 8h + **تدوير** كل 30 دقيقة: عند انقضاء `rotate_after` يصدر رمز جديد ويُعلَّم القديم `revoked_at` (منحنى سماح 60 ثانية للطلبات المتزامنة) ⇒ ضد ثبات الجلسة المسروقة.

**سلوك التدوير عند الطلبات المتزامنة (شرط المالك 3 — تحديد صريح):**
1. **انتخاب حصرية:** التدوير `UPDATE … SET revoked_at=now(), rotated_to=$new_hash WHERE token_hash=$old AND revoked_at IS NULL RETURNING id` — طلب واحد فقط يفوز بالـ`RETURNING` ويصدر الرمز الجديد؛ بقية الطلبات المتزامنة على نفس الرمز تتعامل معه كجلسة ملغاة.
2. **منحنى سماح للقديم (60s) مقيد:** خلال المنحنى يُقبل الرمز القديم **لإتمام الطلب الجاري فقط** ويُرفض إصدار أي رمز جديد منه؛ **الطلبات الجديدة بعد انقضاء المنحنى ⇒ 401 فورًا** — لا إعادة استخدام للرمز القديم بعدها إطلاقًا (اختبار AC-ROT-2).
3. **تحديث الخمول ذرّيًا:** `UPDATE … SET last_seen_at = GREATEST(last_seen_at, $now)` — idempotent وآمن مع التزامن (لا يفقد آخر مشاهدة أحدث)؛ بلا شرط سوى `revoked_at IS NULL AND expires_at > now()`.
4. **الكوكي المتعددة:** في نفس الاستجابة يُكتب الرمز الجديد وتُمسح القديمة (`Set-Cookie` الجديد + `Max-Age=0` للقديم) — لا مرحلة يكون فيها بمتصفح المالك رمزان صالحان بعد المنحنى.
5. **فشل القاعدة أثناء التدوير:** يبقى الرمز القديم صالحًا لمُحاولة الـrotate الفائزة فقط حتى انتهاء المنحنى، والجلسة تعاد قراءتها من القاعدة في الطلب التالي — الفشل مغلقاً لا مفتوحاً.
- حد جلسات: 5 لكل حساب؛ الجلسة الأقدم تُبطَل.
- `POST /api/logout` → إبطال فعلي في القاعدة + مسح الكوكي.
- `POST /api/account/password` → إبطال **كل** جلسات الحساب (عدا الحالية) + تدوير.
- حالة `pending_owner` لا تحصل على جلسة مالك: نفس فحص الدور، لا استثناءات.
- فشل قاعدة الجلسات ⇒ **401/503 مغلق** (لا رجوع إلى «حلقي = مالك» أبدًا).

**متوافقات:** التوكن HMAC القديم لا يُقبل بعد الترقية ⇒ المستخدمون الحاليون يعيدون الدخول مرة واحدة. لا كسر لبروتوكول التليجرام لأنه لا يستخدم كوكي الويب.

### ٣.٣ CSRF لكل طلب غيْر-آمن
- كوكي ثانية `bixo_csrf` **غير HttpOnly** (تُقرأ من JS)، `SameSite=Strict`, `Path=/`، مرتبطة بالجلسة (`csrf_hash` في الجدول). لا وجود لها بلا جلسة.
- **double-submit + فحص ربط:** على كل `POST/PUT/PATCH/DELETE` في 8035 يلزم `X-BIXO-CSRF` يطابق توكن الجلسة (مقارنة `hmac.compare_digest` مع `csrf_hash`). غياب/عدم مطابقة ⇒ **403** قبل أي منطق عمل.
- الاعتماد على `Origin` وحده **لا يكفي** (يتطلب fetch بسيط، وقد يُحذف)؛ يُستخدم طبقة ثانية: إن وُجد `Origin`/`Sec-Fetch-Site` يجب أن يكونا نفس الأصل (`http://127.0.0.1:8035` / `http://localhost:8035`).
- المسارات المشمولة: `/api/login`، `/api/register`، `/api/logout`، `/api/account/password`، `/api/identity/link/start`، `/api/chat`، `/api/memory/search`، `/api/cc/hud/tts`، `/api/cc/hud/transcribe`، وأي POST مستقبلي. `/api/memory/status` GET لكنه يقرّر صلاحية — يبقى GET بلا كتابة.
- **لا مسارات قراءة تُحمَّل بـ`<img>` تتأثر** (لا أفعال على GET).
- واجهة المنصة: `fetch` مركزي `apiFetch(url, opts)` يضيف الترويسة تلقائيًا، ويقرأ الكوكي من `document.cookie` عند الإقلاع، ويعيد المحاولة مرة واحدة بعد `/api/session` إذا تغيّرت الجلسة.

### ٣.٤ تنفيذ الأوامر الحساسة لا يعتمد على الوصول المحلي
- **إلغاء `BIXOHEROAI_AUTH_REVIEW_MODE`** بحذف `99-auth-review-mode.conf` (أو تحويله إلى `=false` + ADR يلغي `AUTH_REVIEW_MODE_AR.md` المؤقت). بعدها `/health` يجب أن يعرض `"auth": "token_required"`.
- توكين المالك يبقى في `owner-api.env` (0600، خارج المستودع) ويستدعيه فقط: `bixoheroai-telegram` (مؤكد)، `web_chat`/`command_center` (يملكانه حاليًا؛ إن نقص `EnvironmentFile` لوحدة الويب نضيف سطرًا واحدًا)، `bixo_cli.py`. **المنصة لا تعمل بفضل وضع المراجعة** (مؤكد: الكود يرسل الترويسة).
- بعد الإلغاء: اختبار إثبات — `curl -X POST http://127.0.0.1:8034/v1/agent/run -d '{}'` بلا ترويسة ⇒ **401/403** (اليوم 422).
- كل الأفعال المدمّرة تبقى مشروطة بـ`elevation_token` + عبارة تأكيد + لقطة استرجاع (ADR-036) — لا نغيرها، لكن نضيف: **لا تُصدر تصريحًا من جلسة ويب لم تُثبت CSRF** (فحص `require_owner_session` + CSRF في أي endpoint جديد يطلق تصريحًا).
- `/api/chat` يمرر ترويسة `X-BIXOHEROAI-Agent` بـallowlist ثابت من سجل الوكلاء؛ لا يقبل اسم وكيل من نص المستخدم.
- مراجعة ترويسات أمان للصفحات: `Referrer-Policy: no-referrer`، `X-Content-Type-Options: nosniff`، `frame-ancestors 'none'` — تحقن في استجابات 8035 middleware واحد.

### ٣.٥ ما يبقى كما هو (شرط المالك)
المستمع `--host 127.0.0.1 --port 8035` (`80-localhost-only.conf` لا يلمسه أحد)؛ 8034 حلقي؛ لا فتح للشبكة/الهاتف؛ لا TLS؛ لا تغيير خدمات أو أدوار أو صلاحيات أدوات؛ الميكروفون يعمل من loopback (سياق آمن)، وصوت Whisper/Edge TTS لا يعتمدان على الاستثناء الملغى لأنهما خلف `require_owner` بالكوكي الجديدة.

---

## ٤-ب) الجرد الكامل لمسارات 8035 و8034 (شرط المالك 4 — من الكود لا من الذاكرة)

**8035 (جرد فعلي من `web_chat.py`/`command_center.py`/`hud.py` — 25 مسارًا):**

| المسار | الطريقة | التصنيف | الجلسة | CSRF | الحساسية/إعادة التأكيد |
|---|---|---|---|---|---|
| `/` و`/command-center` و`/hud` | GET | صفحة | **مطلوبة** (بعد الإصلاح) | — (قراءة) | — |
| `/api/session` | GET | حالة الجلسة | بلا (يكشف صلاحية الجلسة فقط) | — | بلا أسرار في الجواب |
| `/api/health` | GET | عام | بلا | — | بلا كشف داخلي |
| `/api/login` و`/api/register` | POST | **عام قبل الجلسة** | بلا | مطلوب (يصدر مع أي جلسة أو طلب صفيح جديد) | حد المحاولات + القفل (§3.0) |
| `/api/auth/google/start` و`/callback` | GET | **عام قبل الجلسة** | بلا | state/nonce بالجلسة | مراجعة redirect آمنة لاحقًا |
| `/api/logout` | POST | محمي | مطلوبة | **مطلوب** | إبطال خادمي فعلي |
| `/api/account/password` | POST | محمي | مطلوبة | **مطلوب** | **إعادة تأكيد بالكلمة الحالية + إبطال باقي الجلسات** (إجراء حساس) |
| `/api/identity/link/start` | POST | محمي | مطلوبة | **مطلوب** | ربط الحسابات — حساس |
| `/api/chat` | POST | محمي | مطلوبة + دور المالك | **مطلوب** | allowlist للوكيل، لا اسم من نص المستخدم |
| `/api/memory/search` | POST | محمي | مطلوبة | **مطلوب** | ذاكرة مشتركة/شخصية حسب الدور |
| `/api/memory/status` | GET | محمي | مطلوبة | — (قراءة) | |
| `/api/cc/*` (summary, agents, projects, projects/{slug}, memory, memory/{id}, approvals, tasks) | GET | محمي | مطلوبة | — (قراءة) | رؤية المالك الكاملة |
| `/api/cc/hud/state`, `/usage`, `/voices` | GET | محمي | مطلوبة | — | |
| `/api/cc/hud/tts` | POST | محمي | مطلوبة | **مطلوب** | حد 30/دقيقة (قائم) |
| `/api/cc/hud/transcribe` | POST | محمي | مطلوبة | **مطلوب** | ميكروفون — أصل حلقي موثوق فقط |

**8034 (منسق الوكلاء — مجمّعة؛ المصادقة بالتوكين بعد إلغاء وضع المراجعة):**

| المجموعة | التصنيف | الحماية | عمليات حساسة ضمنها |
|---|---|---|---|
| `/health` | عام | بلا أسرار | — |
| `/v1/agent/run`, `/v1/agent/approve`, `/v1/agent/approvals` | محمي | توكين المالك | `approve` ⇒ بوابة الموافقة + تصريحات ADR-036 |
| `/v1/system/estop` (GET/POST), `/v1/system/service-drift`, `/v1/system/privileged-status`, `/v1/system/retention-policy` | محمي | توكين المالك | estop حساس ⇒ يسجل دائمًا |
| `/v1/basillio/plans*` و`/v1/basillio/tasks/*` و`/v1/basillio/planner/recover` (14 نقطة) | محمي | توكين المالك (مثبت 401 بلا/خطأ توكن) | cancel/recover حساسة ⇒ تسجيل الأحداث |
| `/v1/identity/owner-otp/*`, `/v1/identity/accounts` | محمي | توكين المالك | إنشاء حساب/OTP — عمليات حساسة؛ OTP لا يُعاد في أي جواب |
| `/v1/memory/*`, `/v1/dashboard/*`, `/v1/usage/*`, `/v1/sira/collect`, `/v1/agents/tool-manifest`, `/v1/niro/run` | محمي | توكين المالك | — |

**قاعدة عامة:** أي مسار جديد في 8035 لا يحمل جلسة صالحة ⇒ 401؛ أي POST/PUT/PATCH/DELETE بلا CSRF صحيح ⇒ 403؛ أي إجراء حساس فوق ذلك (تغيير كلمة المرور، إلغاء خطة، recover، estop) ⇒ إعادة تأكيد صريحة في نفس الطلب.

## ٤. حصر المسارات والملفات المتأثرة

| ملف | التغيير |
|---|---|
| `core/agent-orchestrator/app/identity.py` | DDL + دوال الجلسات/الإبطال/التدوير/التنظيف (لا لمس `issue_session_token` القديم إلا لإهماله) |
| `apps/assistant/web_chat.py` | حذف `_is_local_owner_request`؛ `account_from_request` عبر الجلسة؛ `set_session_cookie`→opaque+csrf؛ `/api/login|register|logout|password`؛ فحص CSRF وOrigin؛ ترويسات أمان |
| `apps/assistant/command_center.py` | لا مسار مصادقة ثانٍ (يبقى `configure()`). فقط: `Cache-Control: no-store`، وروابط خروج لـ`/api/logout` تعمل بالترويسة |
| `apps/assistant/hud.py` | لا تغيّر في المنطق؛ `require_owner` يرث الإصلاح. `/api/cc/hud/tts|transcribe` تحتاج CSRF (POST) |
| `apps/assistant/bixo_platform.html` | `apiFetch` بالترويسة، حقن كوكي CSRF، معالجة 401→شاشة الدخول، مسح `authLost` الحالي غير الكافي |
| `apps/assistant/hud.html` | نفس نمط `apiFetch` (POST tts/transcribe) |
| `apps/assistant/web_chat.html` | إرسال ترويسة CSRF في login/register/password + زر خروج حقيقي |
| `~/.config/.../99-auth-review-mode.conf` | حذف (خدمة المنسق: `daemon-reload` + `restart`) |
| `docs/architecture/AUTH_REVIEW_MODE_AR.md` | وسم «متجاوز» مع رابط هذا التصميم (لا حذف السجل) |
| اختبارات | جديدة: `tests/unit/test_web_auth_sessions.py`، `tests/unit/test_web_csrf.py`؛ تعديل `test_bixo_platform.py`/`test_hud_surface.py`/`test_web_chat_auth.py` لإزالة فرضية «حلقي بلا كوكي» (13 اختبارًا حاليًا تعتمد `account_from_request` patch — تبقى عاملة) |
| ذاكرة | `CURRENT_STATE.md`، `PROGRESS.md`، `RECOVERY.md`، `daily`، و`DECISION_LOG.md` (ADR جديد) |

لا تغيير في: `core/agent-orchestrator/app/auth.py` (منطق التوكين سليم)، قواعد البيانات الأخرى، الوكلاء، الأدوات، FINO، n8n، FlowPlan.

---

## ٥. خطة الترحيل (خمس خطوات، كل واحدة قابلة للتراجع)

1. **الأساس (بلا سلوك جديد):** الجداول والدوال في `identity.py` + اختبارتها. الخدمات لا تستدعيها بعد. التراجع: لا شيء (DDL إضافي).
2. **الجلسات + CSRF في الويب مع مفتاح تدرّج:** `BIXO_WEB_SESSION_MODEL=v1|v2` (افتراضي `v1` = السلوك القديم + كوكي جديدة تعمل للطرفين). التراجع: drop-in بـ`v1` + `daemon-reload` + `restart`.
3. **قلب الافتراضي إلى `v2`** ثم **حذف `_is_local_owner_request`** في نفس الطلب (خطوتان متتاليتان؛ كل واحدة بـcommit لاحق عند المالك). التراجع: `git checkout -- web_chat.py` (لا commit مني).
4. **إلغاء وضع المراجعة على 8034** بعد التأكد أن bots/الويب يرسلون التوكين: حذف الـdrop-in، ثم الإثبات: `/health.auth` بلا `disabled_review_mode`، وPOST `/v1/agent/run` بلا ترويسة = 401، ودورة محادثة وصوت من المنصة ناجحة. التراجع: إعادة الملف + restart (موثق خطوة بخطوة).
5. **الاختبارات الحية والتوثيق:** المجموعة الكاملة + فحص حي (الميكروفون لا يُختبر آليًا؛ TTS/STT طرف-إلى-طرف بـcurl) + ADR وسجل يومي.

**ترتيب إلزامي:** لا خطوة 4 قبل خطوة 3 ناجحة (وإلا بقي 8035 مفتوحًا محليًا بلا فائدة)؛ ولا خطوة 3 قبل خطوة 2 مخضَّبًا محليًا.

**ثوابت التراجع غير القابلة للانتهاك (شرط المالك 7 — تُفحص في كل تراجع):**
- **I1:** لا تراجع يعيد تفعيل `_is_local_owner_request` أو «حلقي = مالك» في أي شكل — لا حتى مؤقتًا أثناء التشخيص.
- **I2:** لا تراجع يعيد `BIXOHEROAI_AUTH_REVIEW_MODE=true` أو يعيد إنشاء `99-auth-review-mode.conf`. إذا تعطل شيء بعد خطوة 4 يُصلاح المصدر المتعطل، لا يُفتح بابًا كان مغلقًا.
- **I3:** تراجع خطوة 3 (قلب الافتراضي) يعيد الويب لنموذج `v1` **مع بقاء المصادقة مطلوبة** — «v1» هنا سلوك الكوكي القديم لمستخدمين لديهم جلسة، لا استثناء الهوية.
- **I4:** كل تراجع يمر أولًا بفحص الانحدار (جدول اختبارات §6) ويُسجَّل في السجل اليومي بسببه ونتيجة الفحص.
- **I5:** حذف أي drop-in أو إعادة تشغيل يحتاج موافقة المالك — التراجع ليس استثناءً من ADR-034/036.

### ٥-ب) خطة الدخول الأول والاستعادة (شرط المالك 6 — لا افتراض جاهزية OTP)

**المرحلة الأولى (مع هذا التنفيذ): كلمة مرور الحساب القائم فقط.**
- شرط مسبق قبل الاعتماد: **فحص سلامة كلمة المرور الحالية** — `verify_login` على حساب المالك الموجود بنجاح فعلي مرة واحدة (بلا تسجيل لقيمة كلمة المرور)، وتوثيق صيغة الهاش المرصودة. إن فشل الفحص ⇒ لا قلب افتراضات، وتوقف قبل التنفيذ.
- بيانات الدخول: `OWNER_WEB_EMAIL` (موجود) + كلمة المرور من `bixo_accounts` — بلا أي مسار بديل.

**المرحلة الثانية (لاحقًا، بقرار مالك): OTP كطبقة ثانية.**
- **OTP غير جاهزة للاستخدام اليوم** — الحقيقة المرصودة: آخر محاولة حية انتهت `delivery_failed: smtp_not_configured;n8n_http_500;resend_not_configured`، وGmail credential في n8n (1XL12qDjgmwLzlSc) يحتاج إعادة ربط يدوي من المالك.
- شرطها المسبق قبل الربط: `POST /v1/identity/owner-otp/test-mail` يعيد `sent` **عبر n8n مع تحقق من نجاح التنفيذ الفعلي** (200 وحده ليس نجاحًا — ADR-037) + ربط App Password بـ`smtp.env` أو `RESEND_API_KEY` كبديل، ثم دورة OTP كاملة حية (طلب→تحقق→expiring) بتقنير.

**آلية الاستعادة (تفصيل §3.0):** من جلسة صالحة = تغيير كلمة مرور بإعادة تأكيد (يبطل كل الجلسات الأخرى). من فقدان كلي = مسار مالك مُدقَّق عبر تليجرام (elevation + لقطة + سجل تدقيق) يعيد إنشاء الهاش ويبطل كل الجلسات. لا رابط بريد آلي قبل إثبات قناة OTP أعلاه.

**نافذة انقطاع:** إعادة تشغيل ويب + منسق (~5 ثوانٍ). ستُعاد جلسات الويب (دخول مرة واحدة). لا إيقاف لأي خدمة أخرى، ولا `kill` (ADR-034).

**قرار مفتوح للمالك (لا أختار عنه):** بعد إلغاء «حلقي = مالك»، كيف يدخل المالك أول مرة؟ الخيارات: (أ) كلمة المرور الحالية من `bixo_accounts` (موجود، طول 24) — الافتراضي المقترح؛ (ب) OTP على بريد المالك عبر `/v1/identity/owner-otp/*` (موجود) كطبقة ثانية للجلسات الحساسة؛ (ج) (أ)+(ب) للمالك فقط. أنصح (أ) الآن و(ج) في مرحلة لاحقة.

---

## ٦. خطة الاختبارات (لا إعلان نجاح بلا قياس)

**وحدات جديدة (`test_web_auth_sessions.py`)**
- `test_loopback_without_cookie_is_401` — جدول: `/command-center`, `/hud`, `/api/cc/hud/state`, `/api/cc/summary`, `/api/chat`, `/api/cc/hud/tts`, `/api/cc/hud/voices` ⇒ كلها 401 من `testclient` (حلقي افتراضيًا).
- `test_host_header_spoof_does_not_authenticate` (Host: evil.example) ⇒ 401.
- `test_session_resolves_owner_and_role_is_enforced` (owner ⇒ 200، diva ⇒ 403).
- `test_logout_revokes_server_side` (نفس الرمز بعد logout ⇒ 401) — هذا لا يعمل مع النموذج القديم، دليل على صحته.
- `test_expired_session_rejected` (ttl مصغّر 300) و`test_idle_expiry` و`test_rotation_invalidates_old` و`test_max_five_sessions` و`test_password_change_revokes_others` و`test_disabled_account_rejected` و`test_db_down_fails_closed` (لا رجوع لمسار loopback).
- `test_token_never_stored_in_plaintext` (قيمة الكوكي ≠ `token_hash`، والهاش في الصف).

**وحدات CSRF (`test_web_csrf.py`)**
- POST `/api/chat` بلا ترويسة ⇒ 403؛ بترويسة خاطئة ⇒ 403؛ صحيحة ⇒ 200.
- كوكي CSRF مع جلسة أخرى ⇒ 403 (ربط بالجلسة).
- ترويسة `Origin` من أصل آخر ⇒ 403.
- `GET` بلا ترويسة ⇒ يعمل (قراءة).
- ترويسة على `/api/cc/hud/tts|transcribe` مطلوبة.

**وحدات موجودة تُشَدَّد (لا تُرخَّى):** في `test_web_chat_auth.py` و`test_hud_surface.py` و`test_bixo_platform.py` أزيل كل «patch account_from_request ثم نتوقع 200 بلا كوكي» وأستبدله بجلسة حقيقية من `create_session`.

**اختبارات إضافية بطلب المالك (شرط المالك 5 — مكممة للجدول أعلاه):**

| الاختبار | التحقق |
|---|---|
| `test_session_expiry_absolute` | جلسة تجاوزت `expires_at` ⇒ 401 حتى لو last_seen_at حديث |
| `test_session_idle_expiry` | تجاوز خمول 8h ⇒ 401 رغم بقاء المطلق |
| `test_invalidation_on_logout_and_password_change` | بعد logout أو تغيير كلمة مرور: الرمز مرفوض خادمياً وليس مسح كوكي فقط |
| `test_db_failure_fails_closed` | قاعدة الجلسات غير متاحة ⇒ 503/401 على كل المحمي، **لا رجوع لمسار loopback** |
| `test_csrf_matrix` | بلا ترويسة ⇒ 403 · خاطئة ⇒ 403 · لجلسة أخرى ⇒ 403 · صحيحة ⇒ 200 · GET بلا ترويسة ⇒ 200 |
| `test_concurrent_rotation_race` | طلبان متزامنان على رمز عند نقطة التدوير ⇒ رمز جديد واحد فقط، القديم مرفوض بعد المنحنى، لا كوكيتان صالحتان |
| `test_old_token_reuse_after_grace` | استخدام الرمز القديم بعد انقضاء منحنى السماح ⇒ 401 (لا إعادة تفويض) |
| `test_idle_touch_atomic` | تحديثات خمول متزامنة بـGREATEST لا تفقد آخر مشاهدة (محاكاة asyncio.gather) |
| `test_rate_limit_persistent_across_restart` | 5 فشل ثم محاكاة إعادة تشغيل (dict جديد) ⇒ العدّاد من جدول DB لا من الذاكرة؛ والقفل الأسي يطول مع التكرار حتى 3600s |
| `test_no_secrets_in_logs` | التقاط السجلات أثناء login/logout/tts/فشل قاعدة: **لا توكن ولا كوكي قيمة ولا كلمة مرور ولا رمز OTP** في أي سطر |
| `test_host_spoof_rejected` | `Host: evil.example` ⇒ 401/400 لا مصادقة |
| `test_origin_mismatch_rejected` | `Origin: http://evil.example` على POST ⇒ 403 حتى مع CSRF صحيحة |
| `test_dns_rebinding_rejected` | طلب بمضيف حلقي مع Host خارج `{localhost,127.0.0.1,::1}` ⇒ 421/400 |
| `test_secure_cookie_loopback_matrix` | مصفوفة الكوكي على `localhost` مقابل `127.0.0.1` (نتائج §3.0-ب) |
| `test_verify_login_dual_hash_and_upgrade` | دخول بهاش pbkdf2 قديم ينجح ويعيد كتابة الهاش Argon2id؛ دخول ثانٍ يقرأ Argon2id مباشرة |

**اختبارات المنسق:** بعد حذف الـdrop-in، في `tests/unit/test_auth_review_mode.py` (أو ملفه الحالي): `require_owner_access` بلا ترويسة ⇒ 401، ومع ترويسة خاطئة ⇒ 401، ومع صحيحة ⇒ 200؛ و`auth_review_mode_effective` تبقى false لمستمع غير حلقي.

**فحص حي بعد التنفيذ (أُنفّذه وأُبلّغ النتائج):**
```
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8035/command-center            # ⇒ 401 (اليوم 200)
curl -s -X POST http://127.0.0.1:8034/v1/agent/run -d '{}'                                # ⇒ 401 (اليوم 422)
curl -s http://127.0.0.1:8034/health | jq -r .auth                                        # ⇒ token_required
# دخول حقيقي: POST /api/login → كوكيتان، ثم GET /command-center → 200، POST /api/chat → 200 برد BASILLIO
# صوت: POST /api/cc/hud/tts (بـCSRF) → MP3، ثم transcribe → نفس النص (local_whisper)
# logout → GET /api/cc/hud/state بنفس الكوكي ⇒ 401
# systemd + ss معًا: مستمع واحد حلقي على 8035 و8034، NRestarts متوقع +1 لكل وحدة، drift = 0
.venv/bin/python -m pytest tests/unit -q --ignore=... (الاستثناءان المعتادان)             # كل الأخضر ≥ 1288
```

**مقاييس قبول:** صفر مسارات محمية تقبل طلبًا حلقيًا بلا كوكي صالحة · صفر 2xx على 8034 بلا توكين · إبطال logout مثبت · مجموعة الاختبارات خضراء · المحادثة والصوت (TTS+STT) تعمل من المنصة الموحدة · لا `git add`/commit/push · لا فتح منفذ.

---

## ٧. المخاطر المتبقية بعد هذا النطاق (أمانة لا طمأنة)
1. **أي عملية local بـuid=1000 ما زالت تقرأ `owner-api.env`** وتنتحل المالك على 8034 بالتوكين الحقيقي. الحل الجذري يحتاج عزل مستخدم/خدمة أو Vault — خارج «مرحلة المصادقة» وموثق كقرار لاحق.
2. **لا TLS**: كوكي http معرضة على الوسيط المحلي؛ الحصر الحلقي يخفف ولا يُلغي.
3. **كلمة مرور واحدة**: لا MFA (OTP موجود كبنية تحتية، غير مربوط بدخول الويب).
4. `X-Frame`/إضافات المتصفح reads للـDOM: الجلسة في كوكي HttpOnly، لكن CSRF لا يمنع XSS مسروق — النصوص في المنصة تهرَّب بـ`esc()` (متحقق)، ويحتاج مراجعة XSS مستقلة لاحقًا.
