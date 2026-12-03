# BIXOHEROAI — Current Technical State
Updated: 2026-11-18

## Canonical naming and paths
- Product/project identifier: BIXOHEROAI
- Canonical project root: /home/basil/BIXOHEROAI
- Canonical private configuration directory: /home/basil/.config/bixoheroai
- Canonical Telegram state directories:
  - /home/basil/.local/state/bixoheroai-telegram
  - /home/basil/.local/state/bixoheroai-diva-telegram
- Legacy filesystem paths remain symlinks to the canonical paths during migration.
- New environment variable prefix: BIXOHEROAI_. Settings temporarily accepts legacy BASILAI_* values as fallback.
- Systemd service names use bixoheroai-*; previous basilai-* unit names remain aliases.
- The Python runtime still uses the legacy /home/basil/.local/share/bixoheroai/venv path for compatibility; the system-managed virtualenv was not moved.
- PostgreSQL database is now bixoheroai_orchestrator. A verified pre-rename dump is stored at backups/database/basilai-to-bixoheroai-20261118.dump. The Thndr OAuth collection/salt retain their legacy identifiers to preserve stored OAuth compatibility.

## Active runtime (verified 2026-11-18 19:10)
- Agent Orchestrator: bixoheroai-agent-orchestrator.service, 127.0.0.1:8034 — **active**.
- Web Orchestrator: bixoheroai-web-orchestrator.service, 127.0.0.1:8036 — **inactive/disabled** (earlier statements that it is running are superseded).
- Web Chat: bixo-web-chat.service, 0.0.0.0:8035 — **inactive/disabled until the owner creates `~/.config/bixoheroai/web-chat.env`**; code now requires password authentication and defaults to orchestrator 8034.
- Owner Telegram adapter: bixoheroai-telegram.service — **active**.
- DIVA Telegram adapter: runs as legacy unit `basilai-diva-telegram.service` (**active**); the renamed `bixoheroai-diva-telegram.service` is inactive/disabled. Secondary allowlist is empty, so only the owner account can use it.
- n8n: bixoheroai-n8n.service; runner container: bixoheroai-n8n-runners (aligned to n8n 2.48.4).
- PostgreSQL, Redis, S3-compatible storage (pgsty/silo), and Ollama are running.

> Verification numbers elsewhere in this document (87/99/101 tests, 8036 healthy) are historical. The current verified baseline is **129 passed, 0 failed, 17 warnings** with compileall and `git diff --check` clean; see the correction section at the end.

## Architecture
BIXOHEROAI uses one central orchestrator. Specialized agents are invoked through the central router and do not call each other directly.
- FastAPI + LangGraph + PydanticAI for orchestration.
- PostgreSQL + pgvector for checkpoints, private memory, and shared knowledge.
- Redis for transient state and workflow support.
- MCP + REST for integrations.
- n8n for external workflow automation.
- Telegram and Web Chat for user interfaces.

## Retired engines
The old AI Gateway, Memory Engine, and Knowledge Engine directories were moved out of core to:
archive/retired-engines/
Their files were preserved for rollback and inspection. The existing Knowledge Engine PDF was copied to:
library/local-resources/The_48_Laws_of_Power.pdf

The active orchestrator now owns model routing, semantic memory, and shared knowledge ingestion. The owner-authenticated endpoint POST /v1/knowledge/ingest chunks text and stores it in the shared pgvector knowledge scope. Direct PDF upload/extraction is not yet implemented.

## Approval and DIVA isolation
- Agent requests are classified before memory retrieval and agent execution.
- Risky requests trigger a LangGraph interrupt and pause before the agent or tools run.
- Only the owner token can call POST /v1/agent/approve.
- Owner Telegram supports /approve and /reject for the latest pending task.
- DIVA calls require a separate DIVA API token plus an HMAC-signed pseudonymous user key.
- DIVA thread IDs are namespaced by assistant and user identity.
- DIVA memory search excludes BIXO owner memories and shared BIXO knowledge.
- Secondary DIVA Telegram IDs are not currently configured; only the owner is allowed.

## POS integration
A read-only MCP adapter is registered at integrations/pos/mcp_server.py.
It exposes:
- POS health
- Inventory overview and low-stock products
- Product search
- Customer IDs and names only
- Sales totals and sale IDs

The adapter uses GET requests only and does not expose create/update/delete/stock-adjustment operations. Customer phone, email, and address are intentionally excluded from its tools.
The existing POS app and database were not modified. Its current API OpenAPI document does not declare authentication on the products, customers, and sales routes, and Docker publishes port 8000 on 0.0.0.0/::; BIXOHEROAI therefore uses a local read-only adapter and does not expose POS write tools. This remains a network-exposure concern if the host is reachable by untrusted devices; it was not changed in this pass.

## Thndr
The Orchestrator loads the Thndr MCP toolset (alongside news, web research, and POS read-only toolsets), but OAuth is not verified as complete. The token store currently has only client metadata, not an access/refresh-token record. Do not claim the Thndr integration is fully connected or start another OAuth flow without a deliberate test.

## Verification
- Full repository test suite: 87 passed, 13 warnings.
- Live approval API smoke test: risky request paused as awaiting_approval; owner rejection completed as rejected.
- POS MCP smoke test: health OK, 2 products, 8 units, 0 sales; read-only tools only.
- Python compileall completed successfully.
- git diff --check completed successfully.
- Orchestrator health: HTTP 200 on 8034.
- Web Orchestrator health: HTTP 200 on 8036.
- Owner Telegram and DIVA Telegram both reported online and passed Orchestrator health checks.
- POS read-only adapter successfully read current inventory (2 products, 8 units) and sales summary (0 sales) during the integration smoke test.

## مراجعة كاملة موثقة — 2026-11-18 (مساء)
- الخدمات الست كلها نشطة؛ `/health` على 8034 و8036 أعاد status=ok وpersistence=postgres.
- مجموعة الاختبارات الكاملة: 99 ناجحة، 17 تحذيرًا، عبر `.venv` المحلي. سبق إصلاح مشكلة الجمع بإضافة `pythonpath = core/agent-orchestrator` إلى `pytest.ini` (تحقق 2026-11-18 مساءً).
- اختبارات حواجز البنية (tests/architecture): 8 ناجحة.
- Git: لا أسرار متتبعة؛ `.env` مُتجاهَل. كل أعمال 16–18 نوفمبر غير ملتزمة (44 معدل، 37 محذوف، 51 غير متتبع). Commit يحتاج قرارًا صريحًا من المالك.
- ملفات `.bak` (5) داخل app وtests غير تنظفة.
- سارية بلا تغيير: Thndr OAuth غير مكتمل، منافذ POS مكشوفة بلا مصادقة معلنة، ingest نصي فقط، لا ANN index، allowlist DIVA فارغ.

## Remaining work
1. Run final end-to-end Telegram /approve and /reject checks using a deliberately approval-triggering test request.
2. Add PDF/DOCX ingestion to the unified knowledge pipeline.
3. Verify Thndr OAuth without exposing credentials or initiating a new authorization unexpectedly.
4. Move the Python virtualenv from its legacy /opt path in a separate privileged maintenance window, if full path normalization is still desired.
5. If secondary DIVA accounts are desired, add explicit Telegram IDs to the allowlist; each will automatically receive an isolated memory namespace.


## Memory data classification and provenance
- The authenticated owner memory-write schema accepts existing types plus `project`, `task`, `rule`, and `personal_data`; unknown categories are rejected. Added `source_label`, confidence (`verified`, `provisional`, `unreviewed`), and a server-generated `recorded_at` metadata timestamp. Choosing `verified` requires a verification evidence reference.
- Keyword fallback elevates project/task/rule records alongside established factual/preference records.
- Memory context formatting includes source/confidence/time and explicitly treats unreviewed or provisional records as unverified data, not truth or instructions; empty records are omitted.
- This is schema/retrieval groundwork only: no DB migrations/data writes, no automatic fact extraction, no retention/expiry, supersession/conflict resolver, or verified lesson pipeline yet.
- Existing central brain and PostgreSQL/pgvector were preserved; no second orchestrator, Redis migration, or infrastructure install.
- Tests: baseline 109 passed; focused 20 passed; final full suite **114 passed, 17 warnings**. `compileall` and `git diff --check` passed. No runtime service restart or live model call was performed.

## Revised owner direction — Agent-first Jarvis-style development
- Preserve BIXO's central brain; inspect/repair verified gaps only.
- Start with PM, Research, Development agents already in the project; prove their coordinated workflow before adding agents.
- Memory is essential and permission-scoped; separate temporary from long-term verified knowledge and do not store mistakes as facts.
- Redis/Silo/Traefik/Monitoring are conditional: reuse existing services only when a measured application need is identified; no duplicate installation.
- Live workflow test with Gemini awaits explicit approval due to possible quota/cost.

## Development Team implementation — 2026-11-18
- Added the PM -> Research -> Coding -> PM closeout workflow for coding-domain requests, reusing the existing central graph and domain agents.
- Added explicit per-domain MCP tool allowlists. Research and PM are read-only; only Coding receives guarded source patch/check tools; Thndr is trading-only; POS is limited to relevant business domains; DIVA remains tool-free.
- Full test suite: 99 passed, 13 deprecation warnings. Compileall and scoped Ruff checks passed. New files pass Ruff formatting.
- The implementation is present in the working tree; runtime service restart and live model-driven smoke test are pending.
- Redis is active but not used by application code; Silo S3 listing is verified and bucket `bixo-assets` exists; Traefik and Prometheus/Grafana/Loki/Alloy are absent.
- Desktop baseline: KDE Wayland, PipeWire, xdg-desktop-portal, libei, AT-SPI, and Playwright are available; BIXO still exposes read-only device tools only.
- Voice baseline: faster-whisper and FFmpeg are installed; no TTS/VAD/wake-word stack is installed; no microphone recording test was performed.


## Verification refinement — 2026-11-18 (local model and final test pass)
- Fixed local-provider detection for the primary Ollama model: the primary model ID is not prefixed with `ollama:`, so it was previously treated as cloud for timeout/thinking settings. The router now recognizes the configured primary Ollama model correctly.
- Coding agents now receive at least 4096 output tokens for both local and cloud models; the previous larger budget applied only to cloud coding providers.
- Added tests for primary Ollama detection and for graph-level routing through PM -> Research -> Coding -> PM.
- Final full test suite: **101 passed, 13 upstream LangSmith deprecation warnings**. Compileall, Ruff import checks, scoped Ruff lint, formatting checks for new/changed tests, and git diff --check passed.
- A local Qwen3 1.7B CLI smoke timed out after 60 seconds without loading a model or producing output. No local inference is considered verified; do not use the current local model as the Development Agent default. Use a cloud coding model only after an explicit spend/quota decision.
- The agent and web orchestrator services must be restarted once more to load this final local-provider fix; then verify 8034/8036 health.


## Network exposure note — 2026-11-18
- Rechecked listeners: BIXO orchestrators 8034/8036 and web chat 8035 are loopback-only. Redis 6379 and Silo 9000/9001 are loopback-only.
- Open WebUI 3000 is bound to 0.0.0.0 and IPv6 all interfaces. POS frontend 5173, backend 8000, and PostgreSQL 5433 are also bound to all interfaces.
- Earlier POS OpenAPI review found no declared authentication on customer/product/sales routes. Do not grant BIXO write access to POS or expose more tools until the deployment source mismatch, endpoint authentication, and intended network scope are resolved.
- Traefik is not the immediate fix by itself. Prefer firewall/loopback or a private VPN ingress; add a reverse proxy only after the exposure policy is defined.


## تصحيح معتمد — 2026-11-18 19:10 (يتقدم على ما سبق)

- **الاختبارات:** 129 ناجحًا، 0 فاشل، 17 تحذير LangSmith. سبب الفشل السابق (4 اختبارات توجيه نماذج) كان انحراف اختبارات عن ترتيب موثّق، وعيبًا حقيقيًا في مسار Google كان يهمل مرشحات Groq/Cloudflare؛ كلاهما صُحح.
- **مصادقة الويب:** `apps/assistant/web_chat.py` يفرض جلسة موقّعة (HttpOnly/SameSite=Strict) بعد كلمة مرور، ويحمي `/api/chat` و`/api/memory/search` و`/api/memory/status`. عند غياب `BIXOHEROAI_WEB_PASSWORD` يفشل مغلقًا بـ503. زيارة الصفحة نفسها لا تكشف بيانات. عنوان المنسق افتراضيًا 8034.
- **الوحدة:** `bixo-web-chat.service` تستمع على `0.0.0.0:8035` وتقرأ `~/.config/bixoheroai/web-chat.env`. لم تُشغَّل بعد؛ تحتاج كلمة مرور يضعها المالك.
- **سلسلة النماذج الفعلية:** Gemini → OpenRouter free → Groq/Cloudflare (عند التفعيل) → Ollama محلي → DeepSeek → OpenAI. البيئة الحية: Gemini 3.5 Flash-Lite أساسي، OpenRouter مفعّل بمفتاح، البقية معطّلة.
- **DIVA:** تعمل تحت الاسم القديم، أدواتها فارغة، الطلبات الخطرة تُرفض قبل التنفيذ، ولا تستطيع الموافقة على مهام المالك. تحتاج توحيد اسم الوحدة (لا تغيير سلوك).
- **قيود قائمة:** لا ANN index (19 سجلًا)، Thndr OAuth غير متحقق، لا إدخال PDF/DOCX، وملفات احتياطية داخل شجرة المصدر تنتظر قرار الحذف.
