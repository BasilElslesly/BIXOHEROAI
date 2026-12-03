# FINO — الواجهة الأمامية

واجهة نظام FINO المالية (React 19 + TypeScript + Vite)، عربية بالكامل RTL، تتصل بالباك-إند FastAPI على `http://localhost:8001` (API base = `/api/v1`).

## المتطلبات

- Node.js 22+ و npm 10+
- الباك-إند يعمل على `http://localhost:8001` (انظر `apps/fino/docker-compose.yml`)

## التشغيل (تطوير)

```bash
cd apps/fino/frontend
npm install
npm run dev
```

ثم افتح `http://localhost:5173`.

## متغيرات البيئة

| المتغير | الافتراضي | الوصف |
|---|---|---|
| `VITE_FINO_API_URL` | `http://localhost:8001/api/v1` | عنوان الـAPI الخلفي |

انسخ `.env.example` إلى `.env` وعدّل القيمة عند الحاجة. لا توجد أسرار في هذا الملف ولا تُخزَّن أسرار في الكود.

## البناء والإنتاج

```bash
npm run build     # فحص TypeScript (strict) + بناء Vite في dist/
npm run preview   # معاينة نسخة الإنتاج محليًا
```

## الاختبارات

```bash
npm test          # تشغيل جميع الاختبارات مرة واحدة (vitest)
npm run test:watch # وضع المراقبة
```

الاختبارات تغطي: تنسيق المبالغ (EGP) والتواريخ العربية، مكون Table، ProtectedRoute (توجيه لصفحة الدخول بلا توكن)، وصلاحيات الأدوار.

## البنية

```
src/
├── api/
│   ├── client.ts       # طبقة الـAPI الموحدة: Bearer token، تحديث التوكن عند 401 مرة واحدة، استخراج {detail} عربيًا
│   └── endpoints.ts    # كل نقاط النهاية المكتوبة بتعريف واضح
├── auth/AuthContext.tsx # حفظ access_token + refresh_token + بيانات المستخدم في localStorage
├── components/
│   ├── Layout.tsx       # قائمة جانبية حسب الدور + رأس الصفحة
│   ├── ProtectedRoute.tsx
│   └── ui.tsx           # Button, Input, Select, Table, Modal, Toast, Loading, EmptyState, ErrorState
├── pages/               # لوحة التحكم، نقطة البيع، المنتجات، العملاء/الموردون، الفواتير، المدفوعات،
│                        # القيود، دليل الحسابات، الفترات، التقارير، الإدارة، الدخول
├── utils/
│   ├── format.ts        # Intl ar-EG: عملة EGP، تواريخ، تسميات عربية
│   ├── permissions.ts   # أدوار admin / accountant / cashier / viewer (إخفاء في الواجهة فقط؛ الخادم هو مصدر الحقيقة)
│   └── print.ts         # طباعة الفاتورة بنافذة RTL
└── tests/
```

## الأدوار في الواجهة

| الدور | ما يراه/يفعله في الواجهة |
|---|---|
| admin | كل شيء + إغلاق/إعادة فتح الفترات + إنشاء/تعديل المستخدمين |
| accountant | كل شيء قابل للقراءة + قيود يدوية، حسابات، فترات جديدة |
| cashier | نقطة البيع، الفواتير، المدفوعات، إضافة منتجات وشركاء |
| viewer | عرض فقط |

ملاحظة: إخفاء الأزرار في الواجهة مجرد تحسين تجربة استخدام؛ الحماية الحقيقية مطبقة في الخادم (`RBAC` في `app/api/deps.py`).

## الجلسات

- `access_token` يُرفق تلقائيًا مع كل طلب (`Authorization: Bearer`).
- عند 401: محاولة `POST /auth/refresh` مرة واحدة ثم إعادة الطلب؛ عند فشل التحديث تُمسح الجلسة ويوجَّه المستخدم لصفحة الدخول.
- رسائل الخطأ تُستخرج من `{detail}` وتبالغ العربية.

## ملاحظات

- لا توجد بيانات وهمية (mock) في الكود؛ كل البيانات من الخادم.
- نافذة الطباعة (الفاتورة) تفتح عبر `window.open` — اسمح بالمنبثقات لموقع `localhost`.
