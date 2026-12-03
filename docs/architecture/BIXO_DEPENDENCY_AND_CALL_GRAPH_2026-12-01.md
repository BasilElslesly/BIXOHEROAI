# خريطة الاعتماديات ومسارات التنفيذ — BIXO Hero AI (2026-12-01)

**المرحلة A — تحليل AST كامل + تحقق يدوي للمرشحين. السكربتات: deps4.py / reach.py (تحليل ثابت) + فحص حي للخدمات.**

## نقاط الدخول المعتمدة (من systemd والاستيراد)

| نقطة الدخول | الخدمة | مسار التشغيل |
|---|---|---|
| `app.main:app` (uvicorn) | bixoheroai-agent-orchestrator | main.py → استيراد ~100 وحدة app/ |
| 8035 واجهة الويب | نفس الخدمة | main.py (HTML مبني داخليًا) |
| بوت BIXO | bixoheroai-telegram | apps/assistant/telegram_bot.py → المنسق 8034 |
| بوت DIVA | bixoheroai-diva-telegram | apps/assistant/diva_telegram_bot.py → 8034 |
| `app.main:app` على 8001 | bixoheroai-fino | apps/fino/backend (FastAPI) |
| n8n | bixoheroai-n8n | حاوية خارجية (5680) |
| tino-telegram (TIRO backup) | **inactive** | apps/trading + tino_telegram_bot.py |

## الوصول من main.py (transitive closure ثابت)

- من 112 وحدة في `app/`: **100 وحدة** تصل إليها main.py ساكنًا.
- 12 وحدة غير تامة الوصول ساكنًا، تحققها اليدوي:
  - `bixo_accounting/*` (6): تُستورد داخل الدوال (lazy) من `project_workspace.py:490` — **مستخدمة** (توليد مشاريع محاسبية).
  - `niro_tools`: يُستورد lazy من `agents.py:337` — **مستخدم**.
  - `skill_publisher`: **صفر مراجع في كل المشروع — مرشح DEAD حقيقي** (تحقق: grep على core/apps/tests = لا شيء).
  - `composite_detector`: **غير موصول بالإنتاج إطلاقًا** — يستدعيه اختبار AC-R فقط؛ و`config.taskplan_composite_enabled` موجود بلا نقطة استدعاء. **اكتشاف جوهري: كشف المركب غير مدمج في مسار التشغيل (البوابة True لن تفعل شيئًا).**
  - `arabic_words`, `text_utils`: يستوردهما الاختباران فقط — مرشحا TEST_ONLY/DEAD.
  - `trajectory_compression`: يستورده اختباره المستثنى فقط — مرشح DEAD في الإنتاج.

## الوحدات "غير المستوردة" التي تحقق يدويًا وسُحبت من قائمة الحذف

أغلب مرشحي deps الأوليين (33 مرشحًا) ثبت استخدامهم بآليات ديناميكية/متأخرة (استيراد داخل دالة، ترتيب pymodule، alembic autodiscovery، pytest discovery):
- FINO alembic env/versions → إطار alembic يكتشفها تلقائيًا (ACTIVE_SUPPORT).
- `apps/sira/{analysis,verification,config}` → تُستخدم عبر حزمة `shared/` (استيراد wildcard من `shared.sira.verification`).
- وحدات trading الفارغة → لا كود فيها أصلًا (انظر الجرد).

## مسار الطلب الرئيسي (مثبت بالكود)

```
مالك (Telegram/Web OTP/Owner Token)
  → main.py FastAPI (auth: owner/agent/DIVA principals + OTP elevation)
  → /v1/basillio/run → basillio_runtime (قفل تسلسلي، سقف 5)
  → graph.py (langgraph) → agent dispatch (agent_registry + capability_claims)
  → chain المزود: model_router → Gemini → OpenRouter → Ollama (provider timeouts)
  → أدوات الوكيل (كل مسجل عبر register_*_tools + content_guard بعد كل أداة)
  → سجل التفويض delegation_ledger (Postgres, مصدر الحقيقة)
  → طبقة التحقق verification_tools → delegation_verification (أدلة sha256)
  → تركيب رد واحد → استرجاع بعد restart (bind_run_id)
```

## مسار المحادثة والنماذج (منفصل)

```
Web chat (8035) → web_chat session auth → graph chat loop → model_router → provider stream → UI
```

## الحلقات الدائرية

فحص SCC على رسم الاستيراد الثابت: **صفر حلقات دائرية على مستوى الوحدات** (إشارة قوية لسلامة البنية). التفاصيل الدقيقة (استيراد داخل دالة لتجنب حلقة) موثقة كسلوك مقصود لا دين.

## ديناميكية التحميل (ما يمنع الحذف الأعمى)

- 19 ملفًا تستخدم importlib/`__import__` (تحميل lazy للأدوات والوكلاء).
- تسجيل الأدوات عبر `register_*_tools(agent)` — أنماط إطار pydantic-ai (تُستدعى باسم السمة).
- pytest discovery + alembic discovery + Telegram callback routing بالنص.
- كل دالة توصيف `tool()` في pydantic-ai تُكتشف بالانعكاس — لا يثبت عدم استخدامها بالفحص النصي وحده.
