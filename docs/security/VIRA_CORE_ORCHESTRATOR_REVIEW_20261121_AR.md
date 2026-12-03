# تقرير VIRA — فحص Core Orchestrator

**التاريخ:** 21 نوفمبر 2026  
**النطاق:** `core/agent-orchestrator`  
**المنهج:** VIRA static rules + Hermes-derived Python/JS rules + Bandit 1.9.4. قراءة فقط، دون تنفيذ المشروع أو استغلاله.

## النتيجة

- الملفات المفحوصة: 76
- Critical: 0
- High: 0
- Medium: 4
- Bandit: 46 Low، و0 Medium، و0 High.

## التحذيرات الأربعة

كل التحذيرات الأربعة من قاعدة `SQL-STRING-FORMAT` في `memory.py` و`identity.py`. المراجعة اليدوية أظهرت أن الأجزاء الديناميكية هي SQL fragments ثابتة داخليًا أو قائمة أعمدة ثابتة (`_ACCOUNT_COLUMNS`)، بينما قيم المستخدم والبريد والمعرفات والحدود تمر عبر parameters. لذلك لم يظهر دليل على SQL injection في هذه المواضع، لكن التحذيرات ظلت ظاهرة حتى لا يتم إخفاء مراجعة تركيب SQL الديناميكي.

## إصلاحات مرتبطة بالفحص

1. `project_workspace.py`: استبدال `urllib.request.urlopen` بطلب HTTP مباشر إلى `127.0.0.1`، مع منع مسارات CR/LF ورفض redirects تلقائيًا.
2. `self_development.py`: استبدال `HOME=/tmp` بمجلد Git خاص بالمستخدم بصلاحية 0700، وتعطيل global Git config.
3. `content_guard.py`: كتابة علامة RTL بصيغة Unicode escape لتجنب Bandit B613 مع الحفاظ على النص المعروض.
4. `vira_security.py`: منع ماسح القواعد من اعتبار regex literals الخاصة به كأنها استخدام فعلي لـ`exec` أو `shell=True` أو تعطيل TLS؛ Bandit ما زال يفحص الكود التنفيذي.
5. إضافة Bandit إلى `core/agent-orchestrator/requirements.txt`، وتوسيع نطاق VIRA ليشمل `core/`.

## الملفات

التقرير الآلي المنقح: `data/security/vira-core-orchestrator-scan-20261121.json`  
الأداة: `core/agent-orchestrator/app/vira_security.py`  

## حدود الفحص

الفحص الثابت لا يثبت خلو النظام من الثغرات، ولا يغني عن مراجعة منطق الصلاحيات، واختبارات التكامل، وفحص اعتماديات البيئة الفعلية. ملاحظات Bandit من مستوى Low تحتاج فرزًا دوريًا، ولا تعني تلقائيًا وجود ثغرة قابلة للاستغلال.
