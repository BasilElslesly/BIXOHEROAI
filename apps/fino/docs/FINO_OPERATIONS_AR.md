# FINO — دليل التشغيل والاستعادة داخل BIXO Hero AI

## الحالة التشغيلية المتحققة — 20 نوفمبر 2026

- التطبيق: `apps/fino/` — نظام محاسبي ونقطة بيع مستقل.
- Backend: خدمة systemd user باسم `bixoheroai-fino.service`، مفعلة للإقلاع التلقائي وإعادة التشغيل عند الفشل.
- API: `http://127.0.0.1:8001` — فحص الصحة `/health`.
- قاعدة البيانات: PostgreSQL داخل الحاوية `fino-postgres`، قاعدة `fino_db`، منفذ loopback `127.0.0.1:55432`، volume باسم `fino_pgdata`.
- إعدادات التشغيل السرية: `~/.config/bixoheroai/fino.env` بصلاحيات قراءة/كتابة للمالك فقط؛ لا تنسخها للمستودع ولا تطبع محتواها.
- نسخة الحفظ الحالية: `apps/fino/backups/fino-preservation-20261120-115738.dump.gz`.
- SHA-256: `376dc6edece367f5ab3776296db4e6becf1ab1ba55ad6e9c8371d636f746cd94`.
- الترحيل المطبق: `0002_cash_flow_category`.
- الاختبارات: 65 اختبار Backend ناجح.

## التشغيل والفحص

```bash
systemctl --user status bixoheroai-fino.service
systemctl --user restart bixoheroai-fino.service
systemctl --user enable bixoheroai-fino.service
curl -fsS http://127.0.0.1:8001/health
docker exec fino-postgres pg_isready -U fino -d fino_db
```

لو قاعدة البيانات غير شغالة:

```bash
cd /home/basil/BIXOHEROAI
docker compose -f apps/fino/docker-compose.yml up -d db
systemctl --user restart bixoheroai-fino.service
```

## النسخ الاحتياطي

```bash
cd /home/basil/BIXOHEROAI
docker exec fino-postgres pg_dump -U fino -d fino_db -Fc | gzip > apps/fino/backups/fino-preservation-$(date +%Y%m%d-%H%M%S).dump.gz
sha256sum apps/fino/backups/fino-preservation-*.dump.gz
```

## الاستعادة

الاستعادة عملية مدمرة للبيانات الموجودة في قاعدة الهدف. قبلها:
1. أوقف خدمة FINO.
2. خذ نسخة جديدة من قاعدة الهدف الحالية.
3. تحقق من سلامة ملف النسخة وبصمة SHA-256.
4. استعد إلى قاعدة مؤقتة أولًا، وافحص الأرصدة والقيود والبيانات.
5. لا تستبدل `fino_db` إلا بعد اعتماد المالك.

مثال الاستعادة إلى قاعدة مؤقتة بعد إنشائها:

```bash
gzip -dc apps/fino/backups/FILE.dump.gz | docker exec -i fino-postgres pg_restore -U fino -d fino_restore --no-owner
```

## حدود يجب عدم إخفائها

- قاعدة البيانات الحالية وقت الفحص تحتوي على مستخدم إداري واحد، ولا تحتوي حاليًا على قيود يومية أو فواتير أو منتجات. لم يتم استيراد بيانات النشاط التجاري إليها.
- التطبيق مكتمل كنواة محاسبية تشغيلية واختبارية، لكنه غير جاهز للإنتاج القانوني/الضريبي النهائي.
- لا يوجد حاليًا تكامل فاتورة إلكترونية/إيصال إلكتروني مع مصلحة الضرائب، ولا تسويات بنكية أو مخصص خسائر ائتمانية متوقعة أو write-down للمخزون أو قيود إقفال آلية.
- لا يوجد حاليًا MCP/API adapter يتيح لوكيل FINO تنفيذ عمليات مباشرة على دفتر الإنتاج. هوية FINO وتوجيه المحاسبة مسجلان، لكن تنفيذ عمليات الدفتر عبر الوكيل غير مفعّل.
- لا تحذف `apps/fino/` أو volume `fino_pgdata` أو ملف إعداد التشغيل الخاص دون خطة نقل ونسخة احتياطية متحققة.
