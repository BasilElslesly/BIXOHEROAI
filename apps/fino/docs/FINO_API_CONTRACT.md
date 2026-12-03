# FINO — عقد الـ API

> مولَّد من OpenAPI للتطبيق الفعلي. base path: `/api/v1` — التوكن: `Authorization: Bearer <access_token>`
> عدد المسارات: 61

## المصادقة

- `POST /auth/login` → access_token + refresh_token + بيانات المستخدم (مع حد محاولات)
- `POST /auth/refresh` → تدوير التوكنات (يلغي القديم)
- `POST /auth/logout` → إبطال refresh_token (جسم الطلب إجباري)
- `GET /auth/me` → المستخدم الحالي

## المسارات

## نطاق الاستشارات (قراءة فقط)

- `GET /advisory/decision-pack` — حزمة قرار تجمع الدفتر والمحفظة وسلسلة الأثر وآخر موجز مجلس
- `GET /advisory/transmission-chain` — سلسلة الأثر: عالمي ← مصر ← البورصة المصرية
- `GET /advisory/signals` — الإشارات الاقتصادية المسجلة
- `GET /advisory/council-briefs` — موجزات مجلس SIRA/TIRO
- `GET /advisory/theses` — الأطروحات الاستثمارية
- `GET /advisory/portfolios` و`/advisory/portfolios/{id}/valuation` — المحافظ الورقية وتقييمها
- `GET /advisory/projects` و`/advisory/projects/{id}/performance` — المشاريع: الميزانية مقابل الصرف الفعلي
- `POST /advisory/internal/council-briefs` — استقبال موجز المجلس (مقفل برمز خدمة داخلي فقط)

> كل مسارات الاستشارات للقراءة فقط ما لم يُذكر غير ذلك، وتحتاج دور VIEWER على الأقل.


### دليل الحسابات

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/accounts | List Accounts | مطلوب |
| POST | /api/v1/accounts | Create Account | مطلوب |
| GET | /api/v1/accounts/tree | Account Tree | مطلوب |
| GET | /api/v1/accounts/{account_id} | Get Account | مطلوب |
| PATCH | /api/v1/accounts/{account_id} | Update Account | مطلوب |

### نطاق الاستشارات

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/advisory/council-briefs | List Council Briefs | مطلوب |
| GET | /api/v1/advisory/council-briefs/{brief_id} | Get Council Brief | مطلوب |
| GET | /api/v1/advisory/decision-pack | Decision Pack | مطلوب |
| POST | /api/v1/advisory/internal/council-briefs | Ingest Council Brief | رمز خدمة داخلي |
| GET | /api/v1/advisory/portfolios | List Portfolios | مطلوب |
| POST | /api/v1/advisory/portfolios | Create Portfolio | مطلوب |
| POST | /api/v1/advisory/portfolios/{portfolio_id}/positions | Create Position | مطلوب |
| GET | /api/v1/advisory/portfolios/{portfolio_id}/valuation | Portfolio Valuation | مطلوب |
| PATCH | /api/v1/advisory/positions/{position_id} | Update Position | مطلوب |
| GET | /api/v1/advisory/projects | List Projects | مطلوب |
| POST | /api/v1/advisory/projects | Create Project | مطلوب |
| GET | /api/v1/advisory/projects/{project_id}/performance | Project Performance | مطلوب |
| POST | /api/v1/advisory/signals | Create Signal | مطلوب |
| GET | /api/v1/advisory/signals | List Signals | مطلوب |
| GET | /api/v1/advisory/theses | List Theses | مطلوب |
| POST | /api/v1/advisory/theses | Create Thesis | مطلوب |
| POST | /api/v1/advisory/theses/{thesis_id}/decision | Decide Thesis | مطلوب |
| GET | /api/v1/advisory/transmission-chain | Transmission Chain | مطلوب |
| POST | /api/v1/advisory/transmission-links | Create Transmission Link | مطلوب |

### سجل التدقيق

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/audit-logs | List Audit Logs | مطلوب |

### المصادقة

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| POST | /api/v1/auth/login | Login | مفتوح |
| POST | /api/v1/auth/logout | Logout | مطلوب |
| GET | /api/v1/auth/me | Me | مطلوب |
| POST | /api/v1/auth/refresh | Refresh | مفتوح |

### الأصناف

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/categories | List Categories | مطلوب |
| POST | /api/v1/categories | Create Category | مطلوب |

### لوحة المعلومات

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/dashboard/summary | Dashboard Summary | مطلوب |

### الفواتير

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/invoices | List Invoices | مطلوب |
| POST | /api/v1/invoices | Create Invoice | مطلوب |
| GET | /api/v1/invoices/{invoice_id} | Get Invoice | مطلوب |
| POST | /api/v1/invoices/{invoice_id}/cancel | Cancel Invoice | مطلوب |
| POST | /api/v1/invoices/{invoice_id}/post | Post Invoice | مطلوب |

### القيود

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/journals | List Journals | مطلوب |
| POST | /api/v1/journals | Create Manual Journal | مطلوب |
| GET | /api/v1/journals/{journal_id} | Get Journal | مطلوب |
| POST | /api/v1/journals/{journal_id}/reverse | Reverse Journal | مطلوب |

### أخرى

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/partners | List Partners | مطلوب |
| POST | /api/v1/partners | Create Partner | مطلوب |
| GET | /api/v1/partners/{partner_id} | Get Partner | مطلوب |
| PATCH | /api/v1/partners/{partner_id} | Update Partner | مطلوب |
| GET | /health | Health | مطلوب |

### المقبوضات والمدفوعات

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/payments | List Payments | مطلوب |
| POST | /api/v1/payments | Create Payment | مطلوب |

### الفترات المحاسبية

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/periods | List Periods | مطلوب |
| POST | /api/v1/periods | Create Period | مطلوب |
| POST | /api/v1/periods/{period_id}/close | Close Period | مطلوب |
| POST | /api/v1/periods/{period_id}/reopen | Reopen Period | مطلوب |

### نقطة البيع

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/pos/products | Pos Products | مطلوب |
| POST | /api/v1/pos/sales | Create Pos Sale | مطلوب |
| GET | /api/v1/pos/z-report | Z Report | مطلوب |

### المنتجات

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/products | List Products | مطلوب |
| POST | /api/v1/products | Create Product | مطلوب |
| GET | /api/v1/products/{product_id} | Get Product | مطلوب |
| PATCH | /api/v1/products/{product_id} | Update Product | مطلوب |
| GET | /api/v1/products/{product_id}/moves | Product Moves | مطلوب |

### التقارير

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/reports/aging | Aging | مطلوب |
| GET | /api/v1/reports/balance-sheet | Balance Sheet | مطلوب |
| GET | /api/v1/reports/cash-flow | Cash Flow | مطلوب |
| GET | /api/v1/reports/general-ledger | General Ledger | مطلوب |
| GET | /api/v1/reports/income-statement | Income Statement | مطلوب |
| GET | /api/v1/reports/inventory-valuation | Inventory Valuation | مطلوب |
| GET | /api/v1/reports/monthly-trend | Monthly Trend | مطلوب |
| GET | /api/v1/reports/sales-summary | Sales Summary | مطلوب |
| GET | /api/v1/reports/trial-balance | Trial Balance | مطلوب |

### الإعدادات

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/settings/account-mapping | Get Account Mapping | مطلوب |
| PUT | /api/v1/settings/account-mapping/{key} | Set Account Mapping | مطلوب |

### الضرائب

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|

### المستخدمون

| الطريقة | المسار | الوصف | الحماية |
|---|---|---|---|
| GET | /api/v1/users | List Users | مطلوب |
| POST | /api/v1/users | Create User | مطلوب |
| PATCH | /api/v1/users/{user_id} | Update User | مطلوب |
| POST | /api/v1/users/{user_id}/reset-password | Reset Password | مطلوب |

## قيود معلنة

- لا تنفيذ أوامر تداول ولا اتصال بوسطاء؛ المحافظ ورقية (paper) وتقييمها يعتمد أسعارًا يدوية مسجلة بمصدرها وتاريخها.
- لا بيان تدفقات نقدية معتمد؛ تصنيف التدفق تشغيلي ويعتمد مراجعة محاسب وفق IAS 7.
- الأدوات القانونية والاستشارية تحتاج محاسبًا أو مستشارًا مرخّصًا؛ مخرجات النظام توصية غير مُلزِمة.
