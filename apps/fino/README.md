# FINO — النظام المحاسبي ونقاط البيع

نظام محاسبي متكامل (Double-Entry) مع نقطة بيع، مبني داخل منظومة **BIXO HERO AI** كخدمة مستقلة داخل `apps/fino/`.

---

## 1. ما الذي يفعله FINO

| المجال | التفاصيل |
|---|---|
| المحاسبة | دليل حسابات، قيود يومية متوازنة، ترحيل مزدوج، قيود عكسية (لا تعديل للتاريخ)، فترات محاسبية قابلة للإغلاق |
| المخزون | تكلفة متحركة (Moving Weighted Average)، حركات مخزون موقّعة، تقييم مخزون، تنبيه نواقص |
| المبيعات | فواتير بيع/شراء/مرتجع، خصومات على مستوى السطر (بلا ضرائب — بقرار المالك) |
| نقطة البيع | بيع فوري بمصادقة حركة دفع متعددة، طباعة فاتورة، تقرير يوم (Z-Report) |
| المخزون الفرعي | ذمم مدينة/دائنة لكل شريك، تحصيلات وسداد، أعمار الذمم والدائنين |
| التقارير | ميزان المراجعة، المركز المالي، قائمة الدخل، كشف حساب، أعمار الذمم، تقييم المخزون، ملخص المبيعات، اتجاه شهري |
| الأمان | JWT (HS256) + Refresh-token بتدوير، RBAC بأربعة أدوار، تجزئة PBKDF2، حدّ محاولات دخول (مستخدم + IP)، سجل تدقيق لكل عملية حساسة |
| التشغيل | Docker Compose (PostgreSQL + Backend + Frontend)، ترحيلات Alembic، سجل JSON منظّم، OpenAPI |

---

## 2. البنية

```
apps/fino/
├── FINO_PROJECT_ASSESSMENT.md   # تقييم المشاريع القائمة وقرار اختيار المعمارية (ADR-FINO-001)
├── docker-compose.yml           # postgres + backend + frontend
├── .env.example                 # نموذج الإعدادات (لا أسرار)
├── backend/
│   ├── app/
│   │   ├── main.py              # تطبيق FastAPI + استثناءات الأعمال + تسجيل
│   │   ├── cli.py               # init-db, create-admin, create-user, seed-demo
│   │   ├── core/                # config, security, money, errors, logging
│   │   ├── db/                  # session, seed (دليل الحسابات والضرائب)
│   │   ├── models/              # accounting, party, system, advisory (SQLAlchemy 2.x)
│   │   ├── schemas.py           # مخططات Pydantic v2
│   │   ├── api/                 # deps (RBAC) + routers
│   │   └── services/            # posting, inventory, invoicing, reports, periods, advisory, council, settings, audit
│   ├── alembic/                 # الترحيلات
│   ├── scripts/smoke_test.py    # فحص دخان شامل على قاعدة حقيقية
│   └── tests/                   # pytest (76 اختبارًا)
├── frontend/                    # React + TS + Vite (RTL)
└── docs/                        # مراجع بحثية، مراجعة أمنية، تقييمات
```

---

## 3. التشغيل

### 3.1 محليًا بدون Docker (تطوير)

```bash
cd apps/fino/backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

export FINO_DATABASE_URL="postgresql+psycopg://fino:<password>@127.0.0.1:55432/fino_db"
export FINO_SECRET_KEY="$(python -c 'import secrets;print(secrets.token_urlsafe(48))')"

alembic upgrade head          # إنشاء الجداول
python -m app.cli init-db     # دليل الحسابات + الضرائب + التصنيفات
python -m app.cli create-admin --username admin   # يطلب كلمة المرور تفاعليًا
uvicorn app.main:app --reload --port 8001
```

- توثيق OpenAPI: `http://127.0.0.1:8001/docs`
- فحص الحالة: `GET /health`

### 3.2 عبر Docker Compose

```bash
cd apps/fino
cp .env.example .env         # عدّل FINO_SECRET_KEY و FINO_DB_PASSWORD
docker compose up -d db
docker compose run --rm backend alembic upgrade head
docker compose run --rm backend python -m app.cli init-db
docker compose up -d backend frontend
```

- الواجهة: `http://127.0.0.1:5175`
- الـ API: `http://127.0.0.1:8001`

> ملاحظة: منافذ FINO مستقلة ومربوطة على `127.0.0.1` فقط، ولا تُشارك حاويات POS القائمة.

### 3.3 الاختبارات

```bash
cd apps/fino/backend
python -m pytest -c pytest.ini            # 40 اختبارًا (SQLite مؤقت)
```

### 3.4 فحص دخان على قاعدة حقيقية

```bash
FINO_BASE_URL=http://127.0.0.1:8001 FINO_USERNAME=admin FINO_PASSWORD=... \
  python scripts/smoke_test.py
```

---

## 4. القواعد المحاسبية المُطبَّقة

1. **توازن إلزامي**: مجموع المدين = مجموع الدائن في كل قيد؛ سطر لا يحمل قيمتين، ولا سطر بقيمة صفر.
2. **الحساب غير النشط أو غير القابل للترحيل** يُرفض في أي قيد.
3. **القيود المُرحَّلة غير قابلة للتعديل** — التصحيح بقيد عكسي فقط (رقم القيد الأصلي محفوظ كمرجع).
4. **الفترات المحاسبية**: تُنشأ شهريًا تلقائيًا عند أول ترحيل؛ الفترة المغلقة تمنع أي تسجيل بتاريخها؛ الفتح وإعادة الفتحRequires صلاحية admin.
5. **المبالغ**: `Numeric(18,2)` + `Decimal` فقط — لا `float` في أي مسار مالي (تحقق بـ rg عن float).
6. **المخزون**: تكلفة متحركة — `(قيمة + كمية×تكلفة) ÷ كمية` بعد كل استلام؛ الصرف بالتوسط، والمرتجع بتكلفة الشراء الأصلية.
7. **لا ضرائب ولا فاتورة إلكترونية** (قرار المالك 2026-11-23): لا حقول ضريبة في الأصناف أو الفواتير، وإجمالي الفاتورة = الصافي بعد الخصم. أُزيلت جداول/أعمدة الضريبة نهائيًا.
8. **الخريطة التشغيلية للحسابات** قابلة للتغيير من `PUT /api/v1/settings/account-mapping/{key}` (admin).
9. **التسلسل**: ترقيم مستقل لكل نوع (`JV-`, `INV-S-`, `INV-P-`, `RET-`, `PAY-`) مع السنة.

---

## 5. الأدوار

| الدور | الصلاحيات |
|---|---|
| `admin` | كل شيء + إدارة المستخدمين + إغلاق/فتح الفترات + خريطة الحسابات |
| `accountant` | القيود، الفواتير، التقارير، الفترات، دليل الحسابات، عرض المستخدمين |
| `cashier` | POS، الفواتير، الأصناف، العملاء/الموردون، المدفوعات |
| `viewer` | قراءة فقط |

الصلاحية تُفرض في الخادم (`app/api/deps.py`) — إخفاء الأزرار في الواجهة لا يُعد بديلًا.

---

## 6. توثيق الـ API

- OpenAPI تفاعلي: `/docs` —Describe في `docs/FINO_API_CONTRACT.md` (ملخص المسارات).
- كل المسارات المالية تتطلب `Authorization: Bearer <access_token>` — عدا `/health` و`/auth/login` و`/auth/refresh`.

---

## 7. سياسة البيانات

- FINO يستخدم قاعدة بيانات جديدة (`fino_db`) على حاوية مستقلة تمامًا عن `pos-postgres-1`.
- **لم يُستورد** أي صف من قواعد الاختبار السابقة (`accounting_system.db`, `pos_db`) — ولا أرقام أرصدة افتتاحية منها.
- بيانات التهيئة (دليل الحسابات والضرائب) مراجع منطقية، لا بيانات أعمال.
- `seed-demo` ينشئ بيانات تجريبية للاختبار اليدوي فقط، ولا يُستخدم في الإنتاج.

---

## 8. الحالة الحالية (2026-11-20)

| المرحلة | الحالة |
|---|---|
| تقييم المشاريع + قرار المعمارية | ✅ `FINO_PROJECT_ASSESSMENT.md` |
| نواة المحاسبة (قيود/مخزون/فواتير/تقارير) | ✅ مُنفَّذة ومختبَرة |
| API + RBAC + سجل تدقيق | ✅ 61 مسارًا |
| الترحيلات (Alembic) على PostgreSQL | ✅ مُطبَّقة ومُتحقَّقة |
| الاختبارات | ✅ 76/76 ناجحة (pytest) + 18/18 في الواجهة (vitest) + 7/7 في محرك المجلس + فحص دخان ناجح على PostgreSQL |
| الواجهة الأمامية | ✅ مبنية: 13 صفحة RTL (منها صفحة الاستشارات) + طبقة API + 18 اختبارًا (بناء ناجح) |
| نطاق الاستشارات (مستشار مالي/استثماري) | ✅ موضوع داخل FINO: الدفتر، المشاريع، المحفظة الورقية، الإشارات، سلسلة الأثر، الأطروحات، حزمة القرار (ADR-028) |
| مجلس SIRA/TIRO | ✅ محرك محاجاة في orchestrator + نشر الموجز إلى FINO (قراءة فقط) |
| المراجعة الأمنية (VIRA) | ✅ ثلاث جولات + إصلاحات مُنفَّذة (لا بند حرج/عالي معلّق؛ جاهز للتجريب الداخلي) |
| مراجعة الجودة (NIRO) | ⏳ لم تبدأ |
| مراجع محاسبية/تنظيمية (SIRA) | ✅ 21 استنتاجًا موثقًا في `docs/FINO_RESEARCH_REFERENCES.md` (511–531) |
| تصنيف التدفق النقدي + تقريره | ✅ مُنفَّذ تشغيليًا (غير بديل محاسبي عن IAS 7) |
| جاهزية الإنتاج | ❌ غير جاهز: TLS وبروكسي مضبوط، تحصين الحاويات، فحص CVEs آلي، Redis للمحدّد عند التوسع (تقرير VIRA جولة 3) |
| جسر MCP للوكلاء | ✅ قراءة فقط: أدوات محاسبية + أدوات استشارات (حزمة القرار، سلسلة الأثر، المجلس، المشاريع، المحفظة) |

---

## 9. القيود البيئية الموثقة

- **بناء صور Docker غير متاح في هذه البيئة**: سجلات Docker الأساسية (`production.cloudfront.docker.com`) غير قابلة للوصول من هذه الشبكة، بينما صورة `postgres:16-alpine` متاحة محليًا (لذلك تعمل خدمة `db` فعليًا). لم يُبنَ `fino-backend`/`fino-frontend` كصور هنا؛ التحقق أُجري بتشغيل الباك-إند مباشرة من البيئة الافتراضية، وبناء الواجهة بـ Vite، وفحص دخان حي على PostgreSQL. أوامر البناء موجودة في `backend/Dockerfile` و`frontend/Dockerfile` وتُنفَّذ في بيئة فيها وصول للسجل.
- **لا يوجد فحص E2E في متصفح**: أداة المعاينة التفاعلية غير متاحة في هذه الجلسة، فتم التحقق من الواجهة: بناء ناجح بلا أخطاء TypeScript، 15 اختبارًا ناجحًا، اختبار عقد يفحص أن كل مسار تستدعيه الواجهة موجود في OpenAPI، وفحص دخان حي على الـ API الحقيقي.

## 10. حدود النسخة الحالية (وماذا تقتضيها المراجع)

1. **لا فاتورة إلكترونية ولا إيصالات رسمية**: كلا المنظومتين تحتاج تكاملًا مع هيئة الضرائب، وFINO لا ينفّذه. كما أن نظام الإيصالات يشترط جهاز نقطة بيع معتمدًا — FINO برنامج قائم بذاته لا يستوفي بُعد الجهاز (المرجعان 529 و530 في `docs/FINO_RESEARCH_REFERENCES.md`).
2. **لا قائمة تدفقات نقدية معتمدة**: يوجد تصنيف تشغيلي لسطر النقدية/البنك (تحصيلات عملاء، سداد موردين، مصروفات مدفوعة...) مع عرض التغطية ونسبة المصنَّف، لكنه **ليس** بيان تدفقات نقدية معتمدًا ويتطلب مراجعة محاسب وفق IAS 7 (المرجع 525).
3. **لا write-down للمخزون** ولا **مخصص خسائر متوقعة للذمم** (IFRS 9 / IFRS for SMEs) — موثقة كفجوات (526 و527 و528).
4. **لا تسويات بنكية ولا مصروفات متراكمة (accruals)**.
5. **الإغلاق**: التقارير تُبنى من القيود المُرحَّلة فقط؛ لا توجد قيود إقفال تلقائية للنتائج.
6. **متوسط التكلفة** في FINO سياسة محاسبية تشغيلية تحتاج اعتماد محاسب عند الحاجة لتقارير رسمية (الفجوة البحثية 531 أصبحت غير متعلقة بالنطاق بعد إزالة الضرائب).
7. **التقارير المالية تحتاج مراجعة محاسب معتمد** قبل أي اعتماد رسمي.

## التشغيل والاستعادة داخل BIXO

تم ربط Backend بخدمة systemd user مستقلة باسم `bixoheroai-fino.service` مع إعدادات سرية خارج المستودع. راجع [دليل التشغيل والاستعادة](docs/FINO_OPERATIONS_AR.md) قبل فصل FINO أو نقل قاعدة بياناته أو استعادتها.


## BIXO integration (2026-11-21)

The production FINO application is the canonical accounting tool for the FINO agent.
A read-only MCP bridge lives at apps/fino/mcp_server.py and authenticates through a
dedicated viewer account. It uses the FINO REST API, not direct database access.
Credentials are stored outside the repository in ~/.config/bixoheroai/fino-mcp.env.
No invoice posting, journal creation, deletion, or balance modification tools are
exposed. The legacy POS MCP connector has been removed from the active configuration.

### Advisory tools (2026-11-22)

The same read-only bridge now also exposes the advisory scope so the FINO agent can
answer the owner as a financial advisor without touching the ledger:
`fino_decision_pack`, `fino_transmission_chain`, `fino_list_signals`,
`fino_list_council_briefs`, `fino_get_council_brief`, `fino_list_theses`,
`fino_list_portfolios`, `fino_portfolio_valuation`, `fino_list_projects`, and
`fino_project_performance`. All are GET-only against `/api/v1/advisory/*` and require
at least the `viewer` role on the dedicated MCP account. Verified live against the
running API (HTTP 200 on every tool).

The council engine itself lives in `core/agent-orchestrator/app/investment_council.py`
(SIRA claims, TIRO challenges, agreement/dissent computation, publish to FINO).
