# تقرير مراجعة VIRA الأمنية — 20 نوفمبر 2026

## نطاق الفحص
- FINO الرسمي: apps/fino/
- نموذج POS التجريبي: projects/pos-experiment/
- الفحص قراءة فقط، ولم تُعدّل ملفات أو قواعد بيانات أو حزم.

## FINO الرسمي
- 102 ملفًا نصيًا قابلًا للفحص.
- Bandit: 191 تحذيرًا منخفض الشدة، صفر High وMedium. أغلب التحذيرات من assertions/strings داخل الاختبارات وأوامر النسخ الاحتياطي؛ يلزم مراجعة السياق قبل اعتبارها عيوبًا.
- pip-audit: صفر advisories في backend/requirements.txt وbackend/requirements-dev.txt.
- npm audit: صفر ثغرات معلنة في frontend/package-lock.json.
- Docker Compose: الإعداد صالح، ولم تظهر قواعد الحاويات الحالية التي يفحصها VIRA.
- إعداد Nginx للواجهة يضع CSP وX-Content-Type-Options وX-Frame-Options وReferrer-Policy. فحص Backend المباشر على loopback لا يعيد هذه الرؤوس؛ لا يعني ذلك أن مسار الواجهة عبر Nginx يفتقدها.

**النتيجة:** لم تظهر ثغرات High أو Medium مؤكدة من الفحوص الحالية على FINO. هذا ليس شهادة خلو من الثغرات ولا بديلًا عن مراجعة يدوية واختبارات اختراق مصرح بها.

## POS التجريبي — ليس منتج FINO
- CORS wildcard مع credentials مفعّلة: High، backend/main.py:11-14.
- SQL query في backend/analytics.py:70-72 يدمج قيمة days داخل SQL باستخدام format؛ يجب تحويلها إلى parameterized query والتحقق من days.
- Bandit رصد ربط خدمات على جميع الواجهات في main.py وrun.py وsimple_pos.py وwsgi.py؛ راجع الحاجة للنشر الخارجي وقيد المنافذ.
- npm audit: ثلاث ثغرات High قابلة للإصلاح في @remix-run/router وreact-router وreact-router-dom؛ لم يتم تحديث أي dependency.
- pip-audit: صفر advisories في manifests التي فُحصت.
- Docker Compose config صالح، ولا توجد قواعد الحاويات المحددة التي اكتشفها الفحص.

ملاحظة: database_manager.py يحتوي SQL ديناميكيًا لأسماء جداول من قائمة ثابتة داخل الكود؛ هذا التحذير يحتاج مراجعة، ولا يُعامل تلقائيًا كثغرة قابلة للاستغلال دون إثبات أن اسم الجدول يأتي من مدخل غير موثوق.

## الصلاحيات والأدوات
VIRA لديها أدوات: static scan + Bandit، pip-audit/npm audit، Docker/Compose audit، local HTTP GET header check، بحث وقراءة workspace، بحث GitHub/web، استعراض نماذج OpenCode وطلب خطة read-only، وتسجيل النتائج وإسنادها إلى BIXO. لا تملك تنفيذ كود أو قراءة أسرار أو استغلالًا حيًا أو تعديل الإنتاج.

## الخطوات التالية
- FINO: BIXO يكمل الواجهة والتكاملات المحاسبية؛ VIRA تعيد الفحص بعد كل دفعة.
- POS التجريبي: لا تُجرى تحديثات dependencies أو إصلاحات CORS/SQL إلا إذا قرر المالك استمرار المشروع التجريبي.
- كل إصلاح يمر باختبارات regression وإعادة فحص مستقلة.
