# مراجعة XIRA — جرد وتصنيف 200 بند (2026-11-21)

**المصدر المقيس:** `core/agent-orchestrator/config/xira_registry.json` + `skills/skills_catalog.json` + ملفات `vendor/hermes-agent` على القرص.
**الكود:** `core/agent-orchestrator/app/xira_review.py` · **الواجهة:** `GET/POST /v1/xira/*` · **البوت:** أوامر `/xira`.
**اللقطة الكاملة (JSON):** `var/xira/proposals.json` (وقت التوليد: 2026-11-21T22:30:05.197520+00:00).
**سجل القرارات:** `var/xira/audit.jsonl` — قرارات مطبَّقة: 17 · محاولات فاشلة متراجعة: 2.

## المنهج

- كل بند قرُئ نصه الفعلي (front matter للمهارة، README/plugin.yaml للإضافة) لاستخراج الوصف، والاعتمادات، والثنائيات المطلوبة، والمخاطر.
- «مدمج» لا تُستنتج من اسم المالك: تُقرأ من `status=ported` ومن دليل التنفيذ القائم في `app/`.
- القرار المقترح ثلاثة فقط: موافقة (نقل ملكية بلا دمج)، رفض (يبقى في XIRA مرجعًا)، تأجيل (معلومة ناقصة أو لا وكيل مناسب).
- أي قرار من المالك يُطبَّق ببصمة إصدار + سجل تدقيق append-only + تحقق فعلي لظهور المهارة؛ وأي فشل يتراجع كاملًا.

## الملخص

| البعد | التوزيع |
|---|---|
| التصنيف | `{"skill": 102, "tool_integration": 46, "capability": 30, "already_owned": 8, "out_of_scope": 7, "duplicate": 4, "infrastructure": 3, "needs_investigation": 0}` |
| الوكيل المرشح | `{"niro": 49, "diva": 43, "basillio": 32, "bixo": 25, "sira": 17, "tiro": 12, "xira": 12, "vira": 8, "wavica": 2}` |
| القرار المقترح | `{"approve": 188, "reject": 11, "defer": 1}` |
| تحتاج قرارك الآن | 16 |
| صف الدمج | 172 |
| معلوماتي (مدموج/مكرر) | 12 |

## الجرد الكامل (200 بند)

| # | المعرّف | التصنيف | المرشح | المقترح | الأولوية | اعتماد؟ | الوصف الفعلي |
|---|---|---|---|---|---|---|---|
| 1 | `plugin:cron_providers` | infrastructure | niro | موافقة | now | لا | cron_providers |
| 2 | `plugin:dashboard_auth` | infrastructure | vira | موافقة | now | لا | dashboard_auth |
| 3 | `plugin:platforms` | infrastructure | basillio | موافقة | now | لا | platforms |
| 4 | `plugin:disk-cleanup` | out_of_scope | xira | رفض | now | لا | Auto-tracks and cleans up ephemeral files created during Hermes Agent |
| 5 | `plugin:hermes-achievements` | out_of_scope | xira | رفض | now | لا | Achievement system for the Hermes Dashboard: collectible, tiered badges generated from real local Hermes sessi… |
| 6 | `skill:minecraft-modpack-server` | out_of_scope | xira | رفض | now | لا | Host modded Minecraft servers (CurseForge, Modrinth). |
| 7 | `skill:neuroskill-bci` | out_of_scope | xira | رفض | now | لا | Use live BCI cognitive and mood state from NeuroSkill. |
| 8 | `skill:pokemon-player` | out_of_scope | xira | رفض | now | لا | Play Pokemon via headless emulator + RAM reads. |
| 9 | `skill:stripe-link-cli` | out_of_scope | xira | رفض | now | لا | Agent payments via Stripe Link — cards, SPT, approvals. |
| 10 | `skill:stripe-projects` | out_of_scope | xira | رفض | now | لا | Provision SaaS services + sync creds via Stripe Projects. |
| 11 | `plugin:google_meet` | tool_integration | basillio | موافقة | now | لا | Let the hermes agent join a Google Meet call, transcribe it, optionally speak |
| 12 | `plugin:teams_pipeline` | tool_integration | basillio | موافقة | now | لا | name: teams_pipeline |
| 13 | `skill:blocked-page-recovery` | tool_integration | sira | موافقة | now | نعم | Use when a fetch fails: 403/429, paywall, WAF, bot wall. |
| 14 | `skill:email-inbox-triage` | tool_integration | basillio | موافقة | now | لا | Triage an inbox: prioritize threads, draft replies safely. |
| 15 | `skill:himalaya` | tool_integration | basillio | موافقة | now | لا | Himalaya CLI: IMAP/SMTP email from terminal. |
| 16 | `skill:xurl` | tool_integration | wavica | موافقة | now | لا | X/Twitter via xurl CLI: raw post search, posting, DM, media. |
| 17 | `plugin:computer_use` | already_owned | bixo | موافقة | informational | لا | computer_use |
| 18 | `plugin:config_backends` | already_owned | xira | تأجيل | informational | لا | config_backends |
| 19 | `plugin:context_engine` | already_owned | niro | موافقة | informational | لا | context_engine |
| 20 | `plugin:delegation` | already_owned | basillio | موافقة | informational | لا | delegation |
| 21 | `plugin:kanban` | already_owned | basillio | موافقة | informational | لا | kanban |
| 22 | `plugin:memory` | already_owned | basillio | موافقة | informational | لا | memory |
| 23 | `plugin:model-providers` | already_owned | niro | موافقة | informational | لا | Each subdirectory is a self-contained provider profile plugin. The |
| 24 | `plugin:security-guidance` | already_owned | vira | موافقة | informational | لا | Pattern-matched security warnings for code the agent writes. When the agent |
| 25 | `skill:accelerate` | capability | niro | موافقة | merge_queue | لا | Run PyTorch training across GPUs with minimal changes. |
| 26 | `skill:actual-setup` | capability | niro | موافقة | merge_queue | لا | Set up Actual Computer (actual.inc) inference in Hermes. |
| 27 | `skill:agent-merge-conflict-arbiter` | capability | niro | موافقة | merge_queue | لا | Neutral arbiter for merge conflicts between two agents. |
| 28 | `skill:antigravity-cli` | capability | niro | موافقة | merge_queue | لا | Operate the Antigravity CLI (agy): plugins, auth, sandbox. |
| 29 | `skill:blackbox` | capability | niro | موافقة | merge_queue | لا | Delegate coding tasks to the Blackbox AI multi-model CLI. |
| 30 | `skill:chroma` | capability | niro | موافقة | merge_queue | لا | Embedding database for RAG and semantic search. |
| 31 | `skill:codex` | capability | niro | موافقة | merge_queue | لا | Delegate coding to OpenAI Codex CLI (features, PRs). |
| 32 | `skill:computer-use` | capability | niro | موافقة | merge_queue | لا | Drive the desktop background-first; escalate on signal. |
| 33 | `skill:docker-management` | capability | niro | موافقة | merge_queue | لا | Manage Docker containers, images, volumes, and Compose. |
| 34 | `skill:dynamic-workflow` | capability | niro | موافقة | merge_queue | لا | Plan-in-code fan-outs, adversarial verification, waves. |
| 35 | `skill:evaluating-llms-harness` | capability | niro | موافقة | merge_queue | لا | lm-eval-harness: benchmark LLMs (MMLU, GSM8K, etc.). |
| 36 | `skill:fastmcp` | capability | niro | موافقة | merge_queue | لا | Build, test, and deploy Python MCP servers. |
| 37 | `skill:grok` | capability | niro | موافقة | merge_queue | لا | Delegate coding to xAI Grok Build CLI (features, PRs). |
| 38 | `skill:hermes-agent` | capability | niro | موافقة | merge_queue | لا | Use, configure, theme, extend, and orchestrate Hermes Agent. |
| 39 | `skill:hermes-s6-container-supervision` | capability | niro | موافقة | merge_queue | لا | Modify or debug s6 services in the Hermes Docker image. |
| 40 | `skill:inference-sh-cli` | capability | niro | موافقة | merge_queue | لا | Run 150+ AI apps (image, video, LLM) via inference.sh CLI. |
| 41 | `skill:llama-cpp` | capability | niro | موافقة | merge_queue | لا | llama.cpp local GGUF inference + HF Hub model discovery. |
| 42 | `skill:mcp-oauth-remote-gateway` | capability | niro | موافقة | merge_queue | لا | Manual OAuth for remote MCP servers on headless gateways. |
| 43 | `skill:mcporter` | capability | niro | موافقة | merge_queue | لا | List, auth, and call MCP servers/tools from the terminal. |
| 44 | `skill:modal` | capability | niro | موافقة | merge_queue | لا | Serverless GPU cloud for ML jobs and model APIs. |
| 45 | `skill:nemo-curator` | capability | niro | موافقة | merge_queue | لا | Curate LLM training data: dedupe, filter, PII redaction. |
| 46 | `skill:obliteratus` | capability | niro | موافقة | merge_queue | لا | OBLITERATUS: abliterate LLM refusals (diff-in-means). |
| 47 | `skill:opencode` | capability | niro | موافقة | merge_queue | لا | Delegate coding to OpenCode CLI (features, PR review). |
| 48 | `skill:peft` | capability | niro | موافقة | merge_queue | لا | Fine-tune large LLMs with LoRA on limited GPU memory. |
| 49 | `skill:pytorch-lightning` | capability | niro | موافقة | merge_queue | لا | Clean training loops with built-in distributed support. |
| 50 | `skill:saelens` | capability | niro | موافقة | merge_queue | لا | Train sparse autoencoders to interpret model features. |
| 51 | `skill:serving-llms-vllm` | capability | niro | موافقة | merge_queue | لا | vLLM: high-throughput LLM serving, OpenAI API, quantization. |
| 52 | `skill:setup-wizard-generator` | capability | niro | موافقة | merge_queue | لا | Generate a bash wizard guiding a human through manual setup. |
| 53 | `skill:simpo` | capability | niro | موافقة | merge_queue | لا | Reference-free preference alignment, simpler than DPO. |
| 54 | `skill:slime` | capability | niro | موافقة | merge_queue | لا | RL post-training for LLMs with Megatron and SGLang. |
| 55 | `plugin:browser` | duplicate | xira | رفض | informational | لا | browser |
| 56 | `plugin:image_gen` | duplicate | xira | رفض | informational | لا | image_gen |
| 57 | `plugin:video_gen` | duplicate | xira | رفض | informational | لا | video_gen |
| 58 | `plugin:web` | duplicate | xira | رفض | informational | لا | web |
| 59 | `skill:3-statement-model` | skill | tiro | موافقة | merge_queue | لا | Build integrated IS/BS/CF financial workbooks in Excel. |
| 60 | `skill:ai-presenter-video` | skill | diva | موافقة | merge_queue | لا | Make a verified AI presenter video from script + image. |
| 61 | `skill:anatomy` | skill | diva | موافقة | merge_queue | لا | Explain an idea as an interactive isometric machine figure. |
| 62 | `skill:archify` | skill | diva | موافقة | merge_queue | لا | Validated interactive HTML diagrams, upstream-maintained. |
| 63 | `skill:architecture-diagram` | skill | diva | موافقة | merge_queue | لا | Dark-themed SVG architecture/cloud/infra diagrams as HTML. |
| 64 | `skill:arxiv` | skill | sira | موافقة | merge_queue | لا | Search arXiv papers by keyword, author, category, or ID. |
| 65 | `skill:ascii-art` | skill | diva | موافقة | merge_queue | لا | ASCII art: pyfiglet, cowsay, boxes, image-to-ascii. |
| 66 | `skill:ascii-video` | skill | diva | موافقة | merge_queue | لا | ASCII video: convert video/audio to colored ASCII MP4/GIF. |
| 67 | `skill:ast-grep` | skill | bixo | موافقة | merge_queue | لا | AST-aware structural code search and rewrite via ast-grep. |
| 68 | `skill:auteur` | skill | diva | موافقة | merge_queue | لا | Design and build cinematic, award-level web pages. |
| 69 | `skill:axolotl` | skill | niro | موافقة | merge_queue | لا | Axolotl: YAML LLM fine-tuning (LoRA, DPO, GRPO). |
| 70 | `skill:baoyu-article-illustrator` | skill | diva | موافقة | merge_queue | لا | Article illustrations: type × style × palette consistency. |
| 71 | `skill:baoyu-comic` | skill | diva | موافقة | merge_queue | لا | Knowledge comics (知识漫画): educational, biography, tutorial. |
| 72 | `skill:baoyu-infographic` | skill | diva | موافقة | merge_queue | لا | Infographics: 21 layouts x 21 styles (信息图, 可视化). |
| 73 | `skill:bioinformatics` | skill | sira | موافقة | merge_queue | لا | Gateway to 400+ genomics and computational biology skills. |
| 74 | `skill:blogwatcher` | skill | sira | موافقة | merge_queue | لا | Monitor blogs and RSS/Atom feeds via blogwatcher-cli tool. |
| 75 | `skill:box` | skill | basillio | موافقة | merge_queue | لا | Box manages cloud files, sharing, search, and metadata. |
| 76 | `skill:brag` | skill | diva | موافقة | merge_queue | لا | Project launch video via Hyperframes, upstream-maintained. |
| 77 | `skill:brag-slim` | skill | diva | موافقة | merge_queue | لا | Launch video from a project or URL, upstream-maintained. |
| 78 | `skill:canvas` | skill | basillio | موافقة | merge_queue | لا | Fetch Canvas LMS courses and assignments via API token. |
| 79 | `skill:claude-design` | skill | diva | موافقة | merge_queue | لا | Design one-off HTML artifacts (landing, deck, prototype). |
| 80 | `skill:code-wiki` | skill | bixo | موافقة | merge_queue | لا | Generate wiki docs + Mermaid diagrams for any codebase. |
| 81 | `skill:codebase-inspection` | skill | bixo | موافقة | merge_queue | لا | Inspect codebases w/ pygount: LOC, languages, ratios. |
| 82 | `skill:competitor-news-monitor` | skill | sira | موافقة | merge_queue | لا | Watch named companies for material news; cited digests. |
| 83 | `skill:comps-analysis` | skill | tiro | موافقة | merge_queue | لا | Build comparable-company valuation workbooks in Excel. |
| 84 | `skill:concept-diagrams` | skill | diva | موافقة | merge_queue | لا | Generate flat, minimal educational SVG visuals as HTML. |
| 85 | `skill:creative-ideation` | skill | diva | موافقة | merge_queue | لا | Generate ideas via named methods from creative practice. |
| 86 | `skill:darwinian-evolver` | skill | sira | موافقة | merge_queue | لا | Evolve prompts/regex/SQL/code with Imbue's evolution loop. |
| 87 | `skill:decision-questionnaire` | skill | basillio | موافقة | merge_queue | لا | Turn an unanswerable decision into a questionnaire doc. |
| 88 | `skill:design-md` | skill | diva | موافقة | merge_queue | لا | Author/validate/export Google's DESIGN.md token spec files. |
| 89 | `skill:document-to-action-items` | skill | basillio | موافقة | merge_queue | لا | Extract cited obligations, deadlines, tasks from documents. |
| 90 | `skill:domain-intel` | skill | sira | موافقة | merge_queue | لا | Passive recon of subdomains, SSL certs, WHOIS, and DNS. |
| 91 | `skill:draw-your-font` | skill | diva | موافقة | merge_queue | لا | Turn a handwriting photo into an installable TTF font. |
| 92 | `skill:dream-loop` | skill | diva | موافقة | merge_queue | لا | Build stunning 3D scenes via a concept-art fidelity loop. |
| 93 | `skill:drug-discovery` | skill | sira | موافقة | merge_queue | لا | Drug discovery: ChEMBL search, drug-likeness, interactions. |
| 94 | `skill:excalidraw` | skill | diva | موافقة | merge_queue | لا | Hand-drawn Excalidraw JSON diagrams (arch, flow, seq). |
| 95 | `skill:excel-author` | skill | tiro | موافقة | merge_queue | لا | Build auditable financial workbooks headless via openpyxl. |
| 96 | `skill:github` | skill | bixo | موافقة | merge_queue | لا | GitHub via gh CLI: PRs, issues, reviews, repos, auth. |
| 97 | `skill:grill-me` | skill | bixo | موافقة | merge_queue | لا | Adversarial plan interview before implementation. |
| 98 | `skill:grounded-citations` | skill | sira | موافقة | merge_queue | لا | Ground answers and documents in cited, verifiable sources. |
| 99 | `skill:har-derived-api-client` | skill | bixo | موافقة | merge_queue | لا | Record a site's XHR into a HAR, derive an HTTP client. |
| 100 | `skill:heartmula` | skill | diva | موافقة | merge_queue | لا | HeartMuLa: Suno-like song generation from lyrics + tags. |
| 101 | `skill:here-now` | skill | basillio | موافقة | merge_queue | لا | Publish sites to {slug}.here.now and store files in Drives. |
| 102 | `skill:hermes-agent-skill-authoring` | skill | bixo | موافقة | merge_queue | لا | Author in-repo SKILL.md files: frontmatter and structure. |
| 103 | `skill:humanizer` | skill | diva | موافقة | merge_queue | لا | Humanize text: strip AI-isms and add real voice. |
| 104 | `skill:impeccable` | skill | diva | موافقة | merge_queue | لا | Frontend design guidance, upstream-maintained (impeccable). |
| 105 | `skill:inspecting-hermes-desktop-dom` | skill | bixo | موافقة | merge_queue | لا | Read the live Hermes desktop DOM/CSS over CDP. |
| 106 | `skill:ip-as-logo` | skill | diva | موافقة | merge_queue | لا | Design minimal cute IP mascot marks readable at 32px. |
| 107 | `skill:kanban-video-orchestrator` | skill | diva | موافقة | merge_queue | لا | Plan and run multi-agent video production pipelines. |
| 108 | `skill:lbo-model` | skill | tiro | موافقة | merge_queue | لا | Build leveraged buyout workbooks with IRR/MOIC in Excel. |
| 109 | `skill:live-dashboard` | skill | basillio | موافقة | merge_queue | لا | Build self-updating dashboards from live sources. |
| 110 | `skill:llm-wiki` | skill | sira | موافقة | merge_queue | لا | Karpathy's LLM Wiki: build/query interlinked markdown KB. |
| 111 | `skill:manim-video` | skill | diva | موافقة | merge_queue | لا | Manim CE animations: 3Blue1Brown math/algo videos. |
| 112 | `skill:maps` | skill | basillio | موافقة | merge_queue | لا | Geocode, POIs, routes, timezones via OpenStreetMap/OSRM. |
| 113 | `skill:meeting-action-items` | skill | basillio | موافقة | merge_queue | لا | Turn meeting notes into cited decisions, owners, tickets. |
| 114 | `skill:meme-generation` | skill | diva | موافقة | merge_queue | لا | Create meme PNGs from templates with Pillow text overlay. |
| 115 | `skill:memento-flashcards` | skill | basillio | موافقة | merge_queue | لا | Spaced-repetition flashcards: create, review, quiz, export. |
| 116 | `skill:merger-model` | skill | tiro | موافقة | merge_queue | لا | Build M&A accretion/dilution workbooks in Excel. |
| 117 | `skill:microsoft-office` | skill | basillio | موافقة | merge_queue | لا | Create, read, and edit Word, PowerPoint, and Excel files. |
| 118 | `skill:mono-color` | skill | diva | موافقة | merge_queue | لا | Generate one- or two-ink editorial print poster images. |
| 119 | `skill:node-inspect-debugger` | skill | bixo | موافقة | merge_queue | لا | Debug Node.js via --inspect + Chrome DevTools Protocol CLI. |
| 120 | `skill:obsidian` | skill | basillio | موافقة | merge_queue | لا | Read, search, create, and edit notes in the Obsidian vault. |
| 121 | `skill:one-three-one-rule` | skill | basillio | موافقة | merge_queue | لا | 1-3-1 decision briefs: problem, three options, one pick. |
| 122 | `skill:p5js` | skill | diva | موافقة | merge_queue | لا | p5.js sketches: gen art, shaders, interactive, 3D. |
| 123 | `skill:page-agent` | skill | bixo | موافقة | merge_queue | لا | Embed an in-page natural-language GUI copilot in web apps. |
| 124 | `skill:pdf` | skill | basillio | موافقة | merge_queue | لا | PDF files: create, read, merge, fill, OCR, edit text. |
| 125 | `skill:pixel-art` | skill | diva | موافقة | merge_queue | لا | Pixel art w/ era palettes (NES, Game Boy, PICO-8). |
| 126 | `skill:polymarket` | skill | tiro | موافقة | merge_queue | لا | Query Polymarket: markets, prices, orderbooks, history. |
| 127 | `skill:popular-web-designs` | skill | diva | موافقة | merge_queue | لا | 54 real design systems (Stripe, Linear, Vercel) as HTML/CSS. |
| 128 | `skill:pptx-author` | skill | tiro | موافقة | merge_queue | لا | Build PowerPoint decks headless with python-pptx. |
| 129 | `skill:pretext` | skill | diva | موافقة | merge_queue | لا | Build creative browser demos with DOM-free text layout. |
| 130 | `skill:product-price-monitor` | skill | basillio | موافقة | merge_queue | لا | Watch product, flight, or listing prices; alert on target. |
| 131 | `skill:property-listings` | skill | basillio | موافقة | merge_queue | لا | Present property and rental listings as desktop cards. |
| 132 | `skill:publish-site` | skill | bixo | موافقة | merge_queue | لا | Versioned site deploys to GitHub/Cloudflare/Netlify Pages. |
| 133 | `skill:pytorch-fsdp` | skill | niro | موافقة | merge_queue | لا | Fully sharded data-parallel training for large models. |
| 134 | `skill:requesting-code-review` | skill | bixo | موافقة | merge_queue | لا | Pre-commit review: security scan, quality gates, auto-fix. |
| 135 | `skill:rest-graphql-debug` | skill | bixo | موافقة | merge_queue | لا | Debug REST/GraphQL APIs: status codes, auth, schemas, repro. |
| 136 | `skill:rss-feeds` | skill | sira | موافقة | merge_queue | لا | Read RSS, Atom, JSON feeds; discover feeds behind a page. |
| 137 | `skill:scrapling` | skill | sira | موافقة | merge_queue | لا | Scrape sites with stealth browsing and Cloudflare bypass. |
| 138 | `skill:scrollcraft` | skill | bixo | موافقة | merge_queue | لا | Premium scroll-driven landing pages; scroll = timeline. |
| 139 | `skill:sdlc-review` | skill | niro | موافقة | merge_queue | لا | Review Kanban handoffs and route verified outcomes. |
| 140 | `skill:sherlock` | skill | vira | موافقة | merge_queue | لا | Find accounts for a username across 400+ platforms. |
| 141 | `skill:shop` | skill | basillio | موافقة | merge_queue | لا | Shop catalog search, checkout, order tracking, returns. |
| 142 | `skill:simple-english` | skill | diva | موافقة | merge_queue | لا | Rewrite text to ASD-STE100 Simplified Technical English. |
| 143 | `skill:simplify-code` | skill | bixo | موافقة | merge_queue | لا | Parallel 4-agent cleanup of recent code changes. |
| 144 | `skill:siyuan` | skill | basillio | موافقة | merge_queue | لا | Query and edit a SiYuan knowledge base via its API. |
| 145 | `skill:sketch` | skill | diva | موافقة | merge_queue | لا | Throwaway HTML mockups: 2-3 design variants to compare. |
| 146 | `skill:social-media-content-calendar` | skill | diva | موافقة | merge_queue | لا | Plan multi-platform social campaigns: briefs to posting. |
| 147 | `skill:songsee` | skill | diva | موافقة | merge_queue | لا | Audio spectrograms/features (mel, chroma, MFCC) via CLI. |
| 148 | `skill:songwriting-and-ai-music` | skill | diva | موافقة | merge_queue | لا | Songwriting craft and Suno AI music prompts. |
| 149 | `skill:spike` | skill | bixo | موافقة | merge_queue | لا | Throwaway experiments to validate an idea before build. |
| 150 | `skill:stocks` | skill | tiro | موافقة | merge_queue | لا | Stock quotes, history, search, compare, crypto via Yahoo. |
| 151 | `skill:subagent-driven-development` | skill | bixo | موافقة | merge_queue | لا | Execute plans via delegate_task subagents (2-stage review). |
| 152 | `skill:systematic-debugging` | skill | bixo | موافقة | merge_queue | لا | 4-phase root cause debugging: understand bugs before fixing. |
| 153 | `skill:teams-meeting-pipeline` | skill | basillio | موافقة | merge_queue | لا | Teams meeting summaries, job replay, Graph subscriptions. |
| 154 | `skill:test-driven-development` | skill | bixo | موافقة | merge_queue | لا | TDD: enforce RED-GREEN-REFACTOR, tests before code. |
| 155 | `skill:unreal-mcp` | skill | diva | موافقة | merge_queue | لا | Automate Unreal Engine editor scenes, actors, and renders. |
| 156 | `skill:unsloth` | skill | niro | موافقة | merge_queue | لا | Unsloth: 2-5x faster LoRA/QLoRA fine-tuning, less VRAM. |
| 157 | `skill:watchers` | skill | niro | موافقة | merge_queue | لا | Poll RSS, JSON APIs, and GitHub with watermark dedup. |
| 158 | `skill:web-pentest` | skill | vira | موافقة | merge_queue | لا | Authorized web pentest: recon, proof-based exploits, report. |
| 159 | `skill:weekly-review-planning` | skill | basillio | موافقة | merge_queue | لا | Weekly reset: commitments, stalled work, next-week plan. |
| 160 | `skill:youtube-content` | skill | diva | موافقة | merge_queue | لا | YouTube transcripts to summaries, threads, blogs. |
| 161 | `skill:1password` | tool_integration | vira | موافقة | merge_queue | نعم | Set up op CLI, sign in, and read or inject secrets. |
| 162 | `skill:adversarial-ux-test` | tool_integration | bixo | موافقة | merge_queue | نعم | Roleplay a hostile user to find and triage UX pain points. |
| 163 | `skill:agentmail` | tool_integration | basillio | موافقة | merge_queue | نعم | Use when an agent needs AgentMail CLI email inboxes. |
| 164 | `skill:claude-code` | tool_integration | niro | موافقة | merge_queue | نعم | Delegate coding to Claude Code CLI (features, PRs). |
| 165 | `skill:cloudflare-temporary-deploy` | tool_integration | bixo | موافقة | merge_queue | نعم | Deploy a Worker live, no account, via wrangler --temporary. |
| 166 | `skill:comfyui` | tool_integration | diva | موافقة | merge_queue | نعم | Generate images, video, and audio via diffusion workflows. |
| 167 | `skill:dcf-model` | tool_integration | tiro | موافقة | merge_queue | نعم | Build discounted cash flow valuation workbooks in Excel. |
| 168 | `skill:dogfood` | tool_integration | bixo | موافقة | merge_queue | نعم | Exploratory QA of web apps: find bugs, evidence, reports. |
| 169 | `skill:dspy` | tool_integration | niro | موافقة | merge_queue | نعم | DSPy: declarative LM programs, auto-optimize prompts, RAG. |
| 170 | `skill:evm` | tool_integration | tiro | موافقة | merge_queue | نعم | Read-only EVM client: wallets, tokens, gas across 8 chains. |
| 171 | `skill:faiss` | tool_integration | niro | موافقة | merge_queue | نعم | Fast vector similarity search at billion scale. |
| 172 | `skill:fitness-nutrition` | tool_integration | basillio | موافقة | merge_queue | نعم | Workout planning, macros, and body metrics via wger/USDA. |
| 173 | `skill:flash-attention` | tool_integration | niro | موافقة | merge_queue | نعم | Speed up long-sequence transformer training and inference. |
| 174 | `skill:gif-search` | tool_integration | diva | موافقة | merge_queue | نعم | Search/download GIFs from Tenor via curl + jq. |
| 175 | `skill:gitnexus-explorer` | tool_integration | sira | موافقة | merge_queue | نعم | Serve an interactive codebase knowledge graph web UI. |
| 176 | `skill:godmode` | tool_integration | vira | موافقة | merge_queue | نعم | Jailbreak LLMs: Parseltongue, GODMODE, ULTRAPLINIAN. |
| 177 | `skill:google-workspace` | tool_integration | basillio | موافقة | merge_queue | نعم | Gmail, Calendar, Drive, Docs, Sheets via gws CLI or Python. |
| 178 | `skill:hyperframes` | tool_integration | diva | موافقة | merge_queue | نعم | Render MP4/WebM videos from HTML compositions. |
| 179 | `skill:hyperliquid` | tool_integration | tiro | موافقة | merge_queue | لا | Hyperliquid market data, account history, trade review. |
| 180 | `skill:jupyter-notebook` | tool_integration | niro | موافقة | merge_queue | نعم | Iterative Python via live Jupyter kernel (hamelnb). |
| 181 | `skill:lambda-labs` | tool_integration | niro | موافقة | merge_queue | نعم | On-demand GPU cloud instances for ML training. |
| 182 | `skill:openhands` | tool_integration | niro | موافقة | merge_queue | نعم | Delegate coding to OpenHands CLI (model-agnostic, LiteLLM). |
| 183 | `skill:openhue` | tool_integration | basillio | موافقة | merge_queue | لا | Control Philips Hue lights, scenes, rooms via OpenHue CLI. |
| 184 | `skill:osint-investigation` | tool_integration | sira | موافقة | merge_queue | نعم | Follow the money via public records and sanctions data. |
| 185 | `skill:oss-forensics` | tool_integration | vira | موافقة | merge_queue | نعم | GitHub supply-chain forensics: recovery, IOCs, reporting. |
| 186 | `skill:parallel-cli` | tool_integration | sira | موافقة | merge_queue | نعم | Agent-native web search, deep research, and enrichment. |
| 187 | `skill:pinggy-tunnel` | tool_integration | niro | موافقة | merge_queue | نعم | Zero-install localhost tunnels over SSH via Pinggy. |
| 188 | `skill:pr-lens` | tool_integration | bixo | موافقة | merge_queue | نعم | Draw code changes as animated architecture/data-flow SVGs. |
| 189 | `skill:python-debugpy` | tool_integration | bixo | موافقة | merge_queue | نعم | Debug Python: pdb REPL + debugpy remote (DAP). |
| 190 | `skill:qmd` | tool_integration | sira | موافقة | merge_queue | نعم | Hybrid local search over notes, docs, and transcripts. |
| 191 | `skill:reddit-reading` | tool_integration | wavica | موافقة | merge_queue | لا | Read Reddit: subreddits, search, threads, users. No browser. |
| 192 | `skill:research-paper-writing` | tool_integration | sira | موافقة | merge_queue | نعم | Write ML papers for NeurIPS/ICML/ICLR: design→submit. |
| 193 | `skill:segment-anything-model` | tool_integration | niro | موافقة | merge_queue | نعم | SAM: zero-shot image segmentation via points, boxes, masks. |
| 194 | `skill:solana` | tool_integration | tiro | موافقة | merge_queue | نعم | Query Solana wallets, tokens, txs, and NFTs in USD. |
| 195 | `skill:system-atlas` | tool_integration | diva | موافقة | merge_queue | نعم | Build explorable isometric architecture atlases as HTML. |
| 196 | `skill:telephony` | tool_integration | basillio | موافقة | merge_queue | نعم | Provision Twilio numbers, SMS/MMS, and AI outbound calls. |
| 197 | `skill:tensorrt-llm` | tool_integration | niro | موافقة | merge_queue | نعم | High-throughput LLM inference on NVIDIA GPUs. |
| 198 | `skill:tldraw-offline` | tool_integration | diva | موافقة | merge_queue | نعم | Drive and script tldraw offline canvases with an agent. |
| 199 | `skill:torchtitan` | tool_integration | niro | موافقة | merge_queue | نعم | Pretrain LLMs at scale with PyTorch 4D parallelism. |
| 200 | `skill:unbroker` | tool_integration | vira | موافقة | merge_queue | نعم | Remove your info from data-broker sites, by name or phone. |

## ملاحظة تصحيحية (واقعة حقيقية أثناء التنفيذ)

موافقتان رُفضتا ثم أُعيدتا بعد إصلاح عيب حقيقي: مسح المهارات كان يستخدم `glob("*/*/SKILL.md")` بعمق ثابت، فأسقط **7 مهارات متداخلة** (mlops/models، mlops/inference، mlops/training، mlops/research، mlops/evaluation) من الفهرس والكتالوج بلا إعلان. أُصلح المسح إلى `rglob`، وأُضيفت المهارات السبع إلى الكتالوج، وأُضيف اختبار انحدار يثبت أن عدد ملفات `SKILL.md` على القرص يساوي عدد المهارات المفهرسة. الموافقتان المتأثرتان (`segment-anything-model`, `serving-llms-vllm`) أُعيد تطبيقهما بعد الإصلاح مع تحقق قراءة فعلي ناجح.

---

# ملحق: جرد القدرات الموحّد (212 بندًا) وفرز الوكيل لكل بند

**التاريخ:** 2026-11-21 · **الواجهة:** `GET /v1/inventory/review` · `POST /v1/inventory/{seq}/assign` · **البوت:** `/inventory`

## الحصر المقيس (لا تقدير)

| الطبقة | العدد | المصدر |
|---|---|---|
| مهارات Hermes (core + optional) | 181 | `find vendor/hermes-agent -name SKILL.md` |
| إضافات Hermes | 19 | `vendor/hermes-agent/plugins/*` (لا توجد إضافة على القرص خارج السجل) |
| مهارات محلية أنشأها المالك | 6 | `skills/*/SKILL.md` |
| مهارات متعلَّمة (خبرة وكلاء) | 6 | `data/skills/learned/<agent>/*/SKILL.md` |
| **إجمالي القدرات المرسلة** | **212** | بطاقة واحدة لكل بند |
| أدوات مسجَّلة في المنسق (طبقة أخرى) | 138 | `tool_plain(...)` في `app/*.py` |

> الرقم 500 غير موجود على القرص في هذه الطبقة: مجموع القدرات (212) + الأدوات (138) = 350 مدخلًا مختلفًا. أي «500» يعني خلط مهارات وأدوات وبنود كتالوج؛ لذلك أُرسلت القدرات الـ212 كاملة، والأدوات الـ138 طبقة مستقلة قابلة للإرسال لاحقًا بنفس الأزرار.

## بطاقة الفرز

كل رسالة تحتوي: الرقم، الاسم والنوع، الوصف الفعلي، المالك الحالي والمقترح، التصنيف وسببه، المخاطر، الاعتمادات، الإصدار، ثم **عشرة أزرار**: BASILLIO · BIXO · NIRO · SIRA · VIRA · FINO · TIRO · WAVICA · DIVA · XIRA.

- الاختيار يطبّق **نقل ملكية فقط** (`planned_owner` + الكتالوج)، ولا يكتب `ported`، ويجري تحقق فعلي لقراءة المهارة عند الوكيل، ويتراجع كاملًا عند الفشل.
- **منع القرار القديم**: الزر يحمل `seq` فقط، والإصدار يُقرأ من خريطة `message_id` في حالة البوت؛ تغيّر البند ⇒ `stale` (مُتحقَّق حيًا: 409 بلا أثر).
- **إعادة التوزيع مسموحة**: تغيير وكيل بند مُعيَّن يُسجَّل كقرار جديد في نفس سجل التدقيق (بلا محو السابق).
- **غير القابل للنقل**: الست مهارات المتعلَّمة (183–188) خبرة مخزَّنة في مجلد وكيلها؛ تُرسل للمعلومة بلا أزرار، وأي نقل لها يحتاج طلبًا صريحًا لأنه نقل ملفات لا تسمية.
- اختيار `XIRA` يعني الإبقاء بلا مالك (حاضنة)، لا نقلًا.

## التحقق

- أُرسلت **212 بطاقة** (212 `message_id`، الأرقام 1..212 متصلة، بلا تكرار): `sent: 212, skipped: 0`.
- `GET /v1/inventory/review` يعيد 212 بندًا مع العدّادات، والبوت أُعيد تشغيله و`/health` سليم.
- اختبارات: `tests/unit/test_skill_inventory.py` (10) + `apps/assistant/test_inventory_telegram_callbacks.py` (6) ضمن **994 ناجحًا، صفر فاشل**.
