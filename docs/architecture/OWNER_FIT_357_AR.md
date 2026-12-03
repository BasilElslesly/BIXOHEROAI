# مراجعة توافق المالك على 357 بندًا + قرار الوكلاء

**التاريخ:** 2026-11-22 · **الطريقة:** قياس آلي (فئة العنصر → نطاق الوكيل المعلن في `agent_registry.py`؛ وللأدوات جدول توجيه `agents.py`) ثم مراجعة يدوية لكل انحراف.
**لم يُغيَّر أي مالك بهذه المراجعة.**

## 1) الحكم العام
| الحكم | العدد |
|---|---:|
| مطابق لنطاق المالك | 310 |
| غير مطابق (يُنصح بالتغيير) | 13 |
| مقبول بتبرير (يُبقى) | 10 |
| بلا نطاق معروف (قرار مالك) | 11 |
| مستبعد بقرار المالك | 2 |
| أدوات: فجوة توثيق/توجيه | 5 |

## 2) غير مطابق — يُنصح بالتغيير
| seq | العنصر | المالك | الأنسب |
|---|---|---|---|
| 30 | chroma | SIRA | NIRO |
| 49 | dogfood | NIRO | BIXO |
| 57 | evaluating-llms-harness | SIRA | NIRO |
| 61 | faiss | SIRA | NIRO |
| 62 | fastmcp | BIXO | XIRA/NIRO |
| 77 | hermes-agent-skill-authoring | NIRO | SIRA |
| 85 | inspecting-hermes-desktop-dom | NIRO | BIXO |
| 87 | jupyter-notebook | NIRO | SIRA |
| 108 | node-inspect-debugger | NIRO | BIXO |
| 109 | obliteratus | VIRA | NIRO |
| 127 | pptx-author | TIRO | DIVA |
| 204 | semantic-memory | SIRA | BASILLIO |
| 212 | writing-style | WAVICA | DIVA |

## 3) مقبول بتبرير (يُبقى كما هو)
archify→BIXO (مخططات معمارية) · canvas→SIRA (تعلّم) · claude-code/codex/grok/computer-use→BIXO (بيئات برمجة، وهي نطاق BIXO التنفيذي) · darwinian-evolver→BIXO · polymarket/stocks→TIRO (أسواق) · stripe-projects→BIXO (تجهيز بنية لا دفع).

## 4) أدوات: التوثيق يخالف التوجيه (5)
219 browse_page_readonly→SIRA · 222 check_project_service→NIRO · 229 create_sira_security_improvement_task→VIRA · 231 curate_agent_skill_package→BIXO · 240 get_recent_trajectory_evaluations→NIRO

## 5) بلا نطاق — قرار مالك مطلوب
health: fitness-nutrition (63)، neuroskill-bci (107) · smart-home: openhue (114) · plugins: disk-cleanup (192)، hermes-achievements (196) · 6 مهارات متعلَّمة (تبقى لمالكها).

## 6) الوكلاء: لا إضافة، وتقليص واحد
- الحمل: BASILLIO 92 · BIXO 86 · NIRO 49 · DIVA 46 · SIRA 40 · TIRO 13 · FINO 12 · VIRA 11 · WAVICA 4 · XIRA 4.
- **دمج WAVICA في BASILLIO** (نطاقاتها الأربعة ⊂ نطاقات BASILLIO، 4 بنود، غير منفَّذة) ⇒ 9 وكلاء.
- **لا دمج ثلاثي**: NIRO/BASILLIO فصل واجبات (تدقيق بلا تنفيذ)، TIRO/FINO فصل أفعال مالية غير قابلة للعكس، VIRA/SIRA فصل مراجعة عن بحث.
- لا حاجة لوكلاء جدد: لا يوجد نطاق بلا مالك إلا health/smart-home وهما خارج نطاق المنتج.

## 7) ملاءمة المهام (نطاقات الوكلاء)
- BASILLIO: 11 نطاقًا أوسع من اللازم (يشمل coding/trading/content_design) ⇒ يُقصّ إلى إشراف + communications + general + business/marketing.
- SIRA: `security_research` + `cybersecurity_research` يتقاطعان مع VIRA ⇒ يُبقى `research` و`learning` فقط.
- VIRA: أربعة مرادفات أمنية ⇒ `security` + `appsec`.
- NIRO: `automation` صحيح، ويجب نقل بنود software-dev إليه؟ لا — تُنقل إلى BIXO.
- DIVA/FINO/TIRO/BIXO: مناسبة كما هي.
