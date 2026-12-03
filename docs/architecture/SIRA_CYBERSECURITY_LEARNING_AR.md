# مسار SIRA للأمن السيبراني وتطوير VIRA

## القرار والنطاق
SIRA مسؤولة عن البحث والتعلم الأمني المستمر بهدف تطوير قدرات VIRA وتأمين منظومة BIXO Hero AI بالكامل. هذا المسار بحثي/معرفي، ولا يمنح SIRA صلاحية فحص هجومي أو تعديل الكود أو الخدمات أو الصلاحيات.

## المسؤوليات
- **SIRA:** اكتشاف المصادر الرسمية، قراءة الإرشادات والتنبيهات، تحليل CVE/CVSS، إعداد ملخصات موثقة، حفظ المواد في RAG بحالة مراجعة، وفتح مهام تطوير محددة إلى BIXO.
- **VIRA:** مالكة التقييم الأمني، threat modeling، static/dependency/container/API checks، تسجيل النتائج بالدليل والشدة والأثر والمعالجة واختبار القبول، ثم إعادة اختبار الإصلاحات. VIRA قراءة فقط ولا تستغل الأنظمة ولا تعدل الإنتاج.
- **NIRO:** مراجعة تقنية مستقلة لصحة المصادر والتصميم والاختبارات والنتيجة؛ لا يعتمد ادعاءات SIRA تلقائيًا.
- **BASILLIO:** فرز المهام، ترتيب الأولويات، وضمان بوابات الموافقة.
- **BIXO:** تنفيذ الإصلاحات والتحسينات داخل sandbox مع اختبارات regression. لا نشر أو تغيير إنتاج أو صلاحيات حساسة دون موافقة المالك.

## مجالات التعلم
1. OWASP Top 10, ASVS, API Security Top 10, Cheat Sheet Series.
2. NIST CSF 2.0, SSDF, SP 800-53/61 وCISA advisories.
3. CVE, CVSS, CWE, MITRE ATT&CK وKEV catalog.
4. Fedora/Linux hardening, SSH, firewall, systemd isolation.
5. Network, DNS, TLS, reverse proxy, API authentication/authorization.
6. Python/FastAPI, Node.js, PostgreSQL, Docker/Compose supply-chain security.
7. Secrets management, least privilege, audit logging, backup/restore security.
8. LLM/agent security: prompt injection, tool poisoning, data exfiltration, SSRF, MCP trust boundaries, insecure output handling.
9. Incident response, vulnerability triage, patch verification, dependency lifecycle.

## مصادر أولية مفضلة
- OWASP: https://owasp.org/ و https://cheatsheetseries.owasp.org/
- NIST: https://www.nist.gov/cyberframework و https://csrc.nist.gov/
- CISA: https://www.cisa.gov/known-exploited-vulnerabilities-catalog
- MITRE: https://cve.mitre.org/ و https://cwe.mitre.org/ و https://attack.mitre.org/
- Fedora: https://docs.fedoraproject.org/ و https://fedoraproject.org/wiki/
- Red Hat: https://access.redhat.com/security/
- Python: https://docs.python.org/3/library/security_warnings.html
- PostgreSQL: https://www.postgresql.org/docs/current/runtime-config-connection.html
- Docker: https://docs.docker.com/engine/security/
- GitHub: https://docs.github.com/en/code-security/
- OWASP LLM: https://genai.owasp.org/

## دورة التطوير والتحقق
1. SIRA تجمع المصدر الرسمي وتوثق الرابط والإصدار وتاريخ النشر/التحديث والنطاق.
2. لا تتحول المادة إلى معرفة مؤكدة تلقائيًا؛ تبقى provisional/unreviewed حتى المراجعة المطلوبة.
3. SIRA تفتح مهمة داخلية إلى BIXO فقط، مع الدليل والأثر والمعالجة واختبار القبول.
4. BASILLIO يفرز المهمة ويحدد الأولوية والنطاق.
5. BIXO ينفذ داخل sandbox فقط، ويشغل الاختبارات ويسجل diff ونتائجها.
6. VIRA تعيد الفحص الأمني المستقل، وNIRO يراجع المنهج والنتيجة بصورة مستقلة.
7. أي تغيير إنتاج أو نشر أو وصول لأسرار أو تعديل صلاحيات حساسة يحتاج موافقة صريحة من المالك.
8. تُعاد النتائج والفجوات إلى SIRA لتحديث المعرفة وتحسين دورة التعلم.

## مؤشرات القياس
- عدد المصادر الرسمية التي تم فحصها وتاريخ آخر تحديث لكل مصدر.
- عدد المواد التي اجتازت مراجعة الجودة، وعدد المواد المرفوضة وأسبابها.
- نسبة الادعاءات الأمنية المرتبطة بمصادر أولية مباشرة.
- عدد مهام BIXO التي اجتازت اختبارات القبول وإعادة فحص VIRA ومراجعة NIRO.
- عدد النتائج الكاذبة في VIRA ومعدل إعادة فتح العيوب.
- لا يُستخدم عدد المقالات أو عدد الـchunks وحده كمقياس لجودة التعلم.

## الوضع الحالي عند بدء المسار
- VIRA مسجلة بالفعل كوكيل متخصص نشط، ولديها ست أدوات قراءة/تدقيق/تسجيل نتائج موثقة في `core/agent-orchestrator/app/vira_security.py`.
- SIRA لديها جمع مصادر، تعلم مستندات بموافقة المالك، RAG، واسترجاع المعرفة، لكنها لم تكن تملك مسارًا منفصلًا واضحًا لأبحاث الأمن السيبراني ولا أداة مخصصة لفتح مهام تطوير VIRA.
- أضيف نطاق توجيه `security_research` إلى SIRA، مع أداة محدودة لفتح مهام BIXO داخل sandbox.
- هذا لا يثبت أن دورة تنفيذ تلقائية مستمرة تعمل؛ تظل المهام في قائمة العمل حتى يلتقطها مسار BASILLIO/BIXO المعتمد.
