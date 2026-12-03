# VIRA Security Toolkit

VIRA هي جهة المراجعة الأمنية المستقلة داخل BIXO Hero AI. تملك الأدوات التالية، وكلها قراءة فقط:

- vira_scan_project: فحص النصوص بحثًا عن مخاطر AppSec/OWASP وأسرار محتملة مع حجب القيم.
- vira_audit_dependencies: pip-audit وnpm audit على manifests دون تثبيت أو تحديث.
- vira_audit_containers: مراجعة Dockerfiles وCompose والتحقق من صحة Compose فقط.
- vira_check_local_http_security: GET فقط إلى localhost لمراجعة رؤوس الأمان ومنع التحويلات الخارجية.
- submit_vira_security_finding: تسجيل نتيجة بدليل وشدة وأثر ومعالجة واختبار قبول وإسنادها إلى BIXO.
- list_vira_security_findings: متابعة النتائج المفتوحة/المغلقة.

لدى VIRA أيضًا قراءة مساحة العمل، البحث العام وGitHub، واستعراض نماذج OpenCode وطلب خطط مراجعة read-only. لا تملك تنفيذ كود أو قراءة أسرار أو استغلالًا حيًا أو تغيير الإنتاج. BIXO ينفذ الإصلاحات المعتمدة ثم تعيد VIRA الاختبار.

حدود التغطية: لا يوجد فحص آلي يثبت خلو النظام من الثغرات. اختبارات الاختراق النشطة، فحص الشبكات الخارجية، استغلال الثغرات، واختبارات الإنتاج المدمرة خارج صلاحيات VIRA وتتطلب نطاقًا وموافقة منفصلين.
