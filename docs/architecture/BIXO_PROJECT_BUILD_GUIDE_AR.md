# دليل بناء المشاريع لـ BIXO (مساحة projects/)

**التاريخ:** 2026-11-18
**الحالة:** معتمد — يوسّع قدرة وكيل البرمجة دون تغيير صلاحيات المالك أو بنية الذاكرة.

## 1. ما الذي تغيّر
BIXO كان يستطيع تعديل مصدر BIXO فقط عبر `apply_bixo_code_patch`، ولم يكن يستطيع إنشاء مشروع مستقل أو تثبيت مكتبة أو تشغيل اختبار مشروع. الآن يملك **مساحة مشاريع معزولة** في `projects/` مع أدوات تنفيذ حقيقية.

## 2. الحدود (ثابتة)
- الكتابة والتنفيذ داخل `projects/<اسم-المشروع>/` فقط.
- لا shell: الأوامر تُمرَّر كـ argv، وقائمة تنفيذية محدودة: `python`, `pytest`, `pip`, `uv`, `node`, `npm`, `sqlite3`.
- لا تثبيت في النظام أو في بيئة BIXO: كل مشروع له `.venv` داخلية.
- لا `.env` ولا مفاتيح ولا `.git` ولا `node_modules` في مسارات القراءة/الكتابة.
- كل أمر: مهلة (5–600 ثانية)، سقف ذاكرة 3GB، سقف ملفات 256MB، `HOME` معزول داخل المشروع، وسجل تدقيق `data/audit/projects.jsonl` بصلاحية 0600.
- ممنوع: حذف/نقل ملفات النظام، تغيير الخدمات أو الأمان، Git metadata، نشر، معاملات مالية.

## 3. دورة العمل الإلزامية
1. `list_projects` أو `project_status` لمعرفة الحالة.
2. `create_project(name, template)` — `python-cli` أو `python-api` أو `blank`.
3. `write_project_file` لكل ملف (كود، إعدادات، توثيق، اختبارات).
4. `install_project_dependencies` (ينشئ `.venv` ويثبّت `requirements.txt` أو حزمًا محددة).
5. `run_project_tests` حتى `tests=PASSED`.
6. عند فشل: `read_project_file` + مخرجات الاختبار، ثم تعديل محدود وإعادة التشغيل (3 محاولات كحد أقصى ثم BLOCKED).

## 4. المكتبات المتاحة
**مثبتة مسبقًا في بيئة BIXO (وليس في المشاريع):** `fastapi`, `pydantic`, `httpx`, `pytest`, `uvicorn`, `langgraph`, `psycopg`, `pydantic-ai`.
**المشاريع:** تبدأ فارغة، وتُثبَّت الحزم المطلوبة داخل `.venv` عبر `install_project_dependencies`.

مكتبات موصى بها:
| الغرض | المكتبة |
|---|---|
| CLI | `typer` أو `argparse` (stdlib) |
| HTTP API | `fastapi` + `uvicorn` |
| HTTP client | `httpx` أو `requests` |
| بيانات | `pandas`, `polars`, `openpyxl` |
| قواعد بيانات | `sqlite3` (stdlib), `SQLAlchemy` |
| اختبارات | `pytest` (+ `pytest-cov`) |
| نصوص عربية | `arabic-reshaper`, `python-bidi` |
| ويب/قوالب | `jinja2`, `markdown` |
| JS/Node | `express`, `vitest` (عبر npm) |

قاعدة: استخدم stdlib أولًا، وأضف حزمة فقط إذا قلّلت العمل فعليًا. لا حزم غير مشهورة أو من روابط مباشرة.

## 5. أمثلة
```
create_project("sales-report", "python-cli")
write_project_file("sales-report", "sales_report/main.py", "...")
write_project_file("sales-report", "tests/test_main.py", "...")
install_project_dependencies("sales-report")
run_project_tests("sales-report")        # tests=PASSED مطلوب
run_project_command("sales-report", ["python", "-m", "sales_report.main", "--help"])
```

## 6. التحقق والصدق
- لا يُعلن النجاح إلا بـ`tests=PASSED` أو `exit=0` من أداة.
- أي فشل يُنقل حرفيًا (exit code + آخر 12 ألف حرف).
- المشاريع الناتجة وعاء تسليم للمالك، وليست مصدر BIXO؛ `.gitignore` يستثني `/projects/`.

## 7. القدرات الموسّعة (2026-11-19)
- **تخطيط دائم:** `project_plan` (هدف + خطوات + إنجاز)، `project_note` (قرارات)، `project_resume` (استعادة السياق والخطة وآخر اختبار).
- **تحرير جراحي:** `edit_project_file` (استبدال فريد)، `append_project_file`، `patch_project_file` (unified diff بعد فحص)، `delete_project_file`، `move_project_file`، `search_project` (regex)، `list_project_tree`.
- **نقاط رجوع:** `git_project` داخل المشروع فقط (init/status/diff/add/commit/log) — لا remotes ولا push.
- **تشغيل نظام فعلي:** `start_project_service` (منافذ 8100–8199، سجل + pidfile، حد 3 خدمات، `{port}` يُستبدل تلقائيًا)، `check_project_service` (HTTP)، `project_service_logs`، `stop_project_service`.
- **قوالب للمشاريع الكبيرة:** `python-service` (FastAPI + SQLite + CRUD + اختبارات) و`agent-app` (خدمة وكيل `/chat` مع مزود قابل للتبديل واختبارات بلا شبكة).
- **قاعدة السلوك:** خطة أولًا ⇒ أصغر خطوة ⇒ تعديل ⇒ اختبار ⇒ ملاحظة ⇒ إتمام الخطوة ⇒ نقطة git. لا نجاح بدون `tests=PASSED` أو `exit=0` أو استجابة HTTP حقيقية.
