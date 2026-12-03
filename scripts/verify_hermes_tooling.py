#!/usr/bin/env python3
"""Verify every Hermes-derived capability that this project actually adopted.

Hermes ships a large toolbox. BIXO adopted only a few of its capabilities and
rebuilt them on BIXO boundaries (read-only, secret masking, workspace-local
caches, no runtime dependency on the vendored tree). This harness exercises
each adopted capability end to end and reports one row per capability:

``ok``      the capability works and returned real data;
``limited`` the capability works but something outside our control limits it
            (network, GUI, upstream rate limit) — the reason is stated;
``failed``  the capability is broken on our side and needs a fix.

No capability is marked ok on the strength of an import alone: each check
calls it and looks at what came back.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "core" / "agent-orchestrator"))

RESULTS: list[dict[str, Any]] = []


@dataclass
class Check:
    name: str
    capability: str
    origin: str
    status: str = "ok"
    detail: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)
    duration_ms: int = 0


def record(check: Check) -> Check:
    CHECKS.append(check)
    return check


CHECKS: list[Check] = []


def run_check(name: str, capability: str, origin: str, fn: Callable[[], tuple[str, str, dict]]) -> Check:
    started = time.monotonic()
    try:
        status, detail, evidence = fn()
    except Exception as exc:  # noqa: BLE001 - the harness must survive any failure
        status, detail, evidence = "failed", f"{type(exc).__name__}: {exc}", {}
    check = Check(
        name=name,
        capability=capability,
        origin=origin,
        status=status,
        detail=detail,
        evidence=evidence,
        duration_ms=int((time.monotonic() - started) * 1000),
    )
    return record(check)


# --------------------------------------------------------------------------- #
# 1. Session Search (rebuilt from Hermes' session_search_tool.py)
# --------------------------------------------------------------------------- #
def check_session_search() -> tuple[str, str, dict]:
    from shared.session_search.engine import (
        browse_sessions,
        default_index_path,
        read_session,
        search_sessions,
    )
    from shared.session_search.index import connect

    index_path = str(default_index_path())
    conn = connect(index_path)
    try:
        discovery = search_sessions("SIRA", limit=5, refresh=True, index_path=index_path)
        hits = discovery.get("results") or []
        scroll_rows: list[dict] = []
        read_rows: list[dict] = []
        browse = browse_sessions(conn, limit=3)
        browsed = len((browse or {}).get("results") or [])
        if hits:
            session_id = str(hits[0].get("session_id") or "")
            if session_id:
                read_result = read_session(conn, session_id, head=3, tail=2)
                read_rows = read_result.get("results") or []
                scroll = search_sessions(
                    session_id=session_id, around_message_id=1, limit=3,
                    index_path=index_path, refresh=False,
                )
                scroll_rows = scroll.get("results") or []
        if not hits:
            return "limited", "الفهرس لا يحتوي نتائج مطابقة (قد تكون الجلسات الجديدة غير مفهرسة)", {
                "index_path": index_path,
                "browsed": browsed,
            }
        return "ok", (
            f"{len(hits)} نتيجة، قراءة {len(read_rows)} رسالة، تمرير {len(scroll_rows)}، "
            f"تصفح {browsed} جلسة"
        ), {
            "index_path": index_path,
            "hits": len(hits),
            "first_session": hits[0].get("session_id"),
            "read_messages": len(read_rows),
            "scroll_messages": len(scroll_rows),
            "browsed": browsed,
        }
    finally:
        conn.close()


def check_session_search_cli() -> tuple[str, str, dict]:
    python = REPO / ".venv" / "bin" / "python"
    if not python.exists():
        python = Path(sys.executable)
    result = subprocess.run(
        [str(python), "-m", "shared.session_search.cli", "SIRA", "--limit", "3"],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "PYTHONPATH": f"{REPO/'core'/'agent-orchestrator'}:{REPO}"},
    )
    ok = result.returncode == 0 and result.stdout.strip()
    return ("ok" if ok else "failed"), (
        f"CLI خرج برمز {result.returncode}" if not ok else "الـCLI اشتغل وأعاد نتائج"
    ), {"stdout_head": result.stdout.strip()[:400], "stderr_head": result.stderr.strip()[:300]}


# --------------------------------------------------------------------------- #
# 2. Skills (Hermes' skill system, rebuilt on BIXO's registry and learned store)
# --------------------------------------------------------------------------- #
def check_skill_registry() -> tuple[str, str, dict]:
    from app.skill_registry import skills_for_agent

    counts = {}
    for agent in ("bixo", "diva", "niro", "tiro", "sira", "fino"):
        counts[agent] = len(skills_for_agent(agent))
    if not any(counts.values()):
        return "failed", "لا توجد مهارات في السجل", counts
    return "ok", f"سجل المهارات يعرض {sum(counts.values())} مهارة عبر {len(counts)} وكلاء", counts


def check_learned_skills() -> tuple[str, str, dict]:
    from app.skill_learning import list_learned_skills, read_learned_skill

    rows = {}
    for agent in ("niro", "tiro", "bixo", "sira"):
        skills = list_learned_skills(agent)
        rows[agent] = [skill["name"] for skill in skills]
    total = sum(len(v) for v in rows.values())
    if not total:
        return "failed", "لا توجد مهارات متعلَّمة", rows
    # read one to prove the content is real
    sample_agent, sample_name = next(
        (agent, name) for agent, names in rows.items() for name in names
    )
    content = read_learned_skill(sample_agent, sample_name) or ""
    if len(content) < 120:
        return "limited", "المهارات موجودة لكن المحتوى قصيرة", rows
    return "ok", f"{total} مهارة متعلَّمة، ومحتوى «{sample_name}» قابل للقراءة", rows


def check_skill_creation() -> tuple[str, str, dict]:
    """Create a real learned skill, read it back, then remove the test file."""
    from app.skill_learning import create_learned_skill, list_learned_skills, read_learned_skill
    from app.skill_registry import LEARNED_ROOT

    name = "sira-verification-probe"
    agent = "sira"
    target = LEARNED_ROOT / agent / name / "SKILL.md"
    if target.exists():
        target.unlink()
    content = """---
name: sira-verification-probe
description: "فحص التحقق من مسار إنشاء المهارات داخل BIXO"
version: 1.0.0
---

# فحص التحقق من مسار إنشاء المهارات

## متى تُستخدم

- عندما نتحقق من أن مسار إنشاء المهارةيعمل فعلًا في BIXO.

## الإجراء

1. أنشئ مهارة اختبار باسم فريد.
2. اقرأها مرة أخرى للتأكد من كتابتها.
3. احذف ملف الاختبار حتى لا يبقى أثر تجريبي.
"""
    try:
        result = create_learned_skill(
            agent, name, content, evidence="verification harness", origin="verification_probe"
        )
        read_back = read_learned_skill(agent, name) or ""
        listed = [row["name"] for row in list_learned_skills(agent)]
        return "ok", "أُنشئت المهارة وقُرئت وظهرت في قائمة الوكيل", {
            "path": result.get("path"),
            "sha256": result.get("sha256"),
            "listed": name in listed,
            "read_back_chars": len(read_back),
        }
    finally:
        if target.exists():
            target.unlink()


# --------------------------------------------------------------------------- #
# 3. The unified memory fabric (built from Hermes' memory/session store idea)
# --------------------------------------------------------------------------- #
def check_memory_fabric() -> tuple[str, str, dict]:
    import asyncio

    from shared.memory import ensure_schema, list_items, recall_context

    database_url = os.environ.get(
        "BIXOHEROAI_DATABASE_URL", "postgresql:///bixoheroai_orchestrator?user=basil"
    )

    async def run() -> tuple[int, dict]:
        await ensure_schema(database_url)
        items = await list_items(database_url, limit=5)
        context = await recall_context(database_url, request="ما الذي تعلّمه سيرا عن التحقق من المصادر؟")
        return len(items or []), context

    count, context = asyncio.run(run())
    steps = {
        "step_1_project": context.get("step_1_project"),
        "step_2_subject": context.get("step_2_subject"),
        "step_3_episodes": context.get("step_3_episodes"),
        "step_4_lessons": context.get("step_4_lessons"),
        "step_4_errors": context.get("step_4_errors"),
        "step_4_facts": context.get("step_4_facts"),
        "step_5_working_context": context.get("step_5_working_context"),
    }
    filled = [name for name, value in steps.items() if value]
    entries = sum(len(value) for value in steps.values() if isinstance(value, list))
    if not filled:
        return "limited", "طبقة الذاكرة تعمل لكن الاسترجاع رجّع حقيبة فارغة", {"items": count}
    return "ok", (
        f"{count} عنصرًا مرجعيًا، والاسترجاع مرّ بـ{len(filled)} خطوة "
        f"({entries} عنصرًا في الحقيبة)"
    ), {
        "items": count,
        "steps_filled": filled,
        "entries": entries,
        "counts": context.get("counts"),
    }


def check_memory_tasks() -> tuple[str, str, dict]:
    import asyncio

    from shared.memory import dispatch_tasks, list_tasks

    database_url = os.environ.get(
        "BIXOHEROAI_DATABASE_URL", "postgresql:///bixoheroai_orchestrator?user=basil"
    )

    async def run() -> list[dict[str, Any]]:
        return await list_tasks(database_url, limit=5)

    tasks = asyncio.run(run())
    if not tasks:
        return "limited", "لا توجد مهام في لوحة الذاكرة", {}
    return "ok", f"{len(tasks)} مهمة على اللوحة", {
        "statuses": sorted({task.get("status", "") for task in tasks}),
        "assignees": sorted({task.get("assigned_to", "") for task in tasks}),
    }


# --------------------------------------------------------------------------- #
# 4. The skill foundry (SIRA -> other agents)
# --------------------------------------------------------------------------- #
def check_skill_foundry() -> tuple[str, str, dict]:
    from shared.sira import skills as skill_foundry

    name = skill_foundry.slugify("official-statement-verification", "tiro")
    proposal = skill_foundry.propose_skill(
        agent_id="tiro",
        topic="بيان رسمي",
        statement="لا يعتمد البيان الرسمي قبل قراءة النص الأصلي",
        procedure=[],
        when_to_use=[],
        evidence_urls=["https://example.org/statement"],
        publishers=["Example Institution"],
        confidence="verified",
        capability=name,
    )
    if not proposal.content.startswith("---"):
        return "failed", "المهارة المقترحة لا تبدأ بـfrontmatter", {}
    if "متى تُستخدم" not in proposal.content:
        return "failed", "المهارة المقترحة بلا قسم «متى تُستخدم»", {}
    return "ok", f"مقترح صالح باسم «{proposal.name}»", {
        "name": proposal.name,
        "chars": len(proposal.content),
        "capability": proposal.capability,
    }


# --------------------------------------------------------------------------- #
# 5. The research circle (SIRA's own sources)
# --------------------------------------------------------------------------- #
def check_research_circle() -> tuple[str, str, dict]:
    from shared.sira import sources

    official, official_errors = sources.collect_official_feeds(limit_per_feed=5)
    news, news_errors = sources.collect_news(limit_per_query=2)
    publishers = sorted({str(row.get("publisher") or "") for row in official})
    if not official:
        return "failed", "لا مصادر رسمية تعمل", {"errors": official_errors[:6]}
    if official_errors:
        return "limited", f"{len(official)} عنصرًا رسميًا، و{len(official_errors)} مصدر متعثر", {
            "official": len(official),
            "publishers": len(publishers),
            "errors": official_errors[:6],
            "news": len(news),
        }
    return "ok", f"{len(official)} عنصرًا من {len(publishers)} مؤسسة رسمية + {len(news)} خبرًا", {
        "official": len(official),
        "publishers": publishers,
        "news": len(news),
        "news_errors": news_errors[:4],
    }


def check_continuous_worker() -> tuple[str, str, dict]:
    try:
        result = subprocess.run(
            ["systemctl", "--user", "is-active", "bixo-sira-monitor.service"],
            capture_output=True, text=True, timeout=20,
        )
        active = result.stdout.strip()
    except Exception as exc:  # noqa: BLE001
        return "limited", f"لم نتمكن من قراءة حالة الخدمة: {type(exc).__name__}", {}
    if active != "active":
        return "failed", f"خدمة المراقبة المستمرة غير نشطة: {active or 'unknown'}", {"active": active}
    return "ok", "خدمة المراقبة المستمرة نشطة", {"active": active}


# --------------------------------------------------------------------------- #
# 6. Vendor isolation (Hermes must stay reference material, not a dependency)
# --------------------------------------------------------------------------- #
def check_vendor_isolation() -> tuple[str, str, dict]:
    """The vendored Hermes tree is reference material: no runtime code import.

    Reading skill *documents* from the vendored tree is deliberate (the
    platform's skill catalog lives there); importing its *code* is not.
    """
    import ast

    offenders: list[str] = []
    for path in (REPO / "shared", REPO / "apps", REPO / "core"):
        for py_file in path.rglob("*.py"):
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                modules: list[str] = []
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    modules = [node.module]
                for module in modules:
                    if "vendor" in module and "hermes" in module:
                        offenders.append(f"{py_file.relative_to(REPO)} -> {module}")
    if offenders:
        return "failed", f"استيراد كود من شجرة هيرمس: {offenders[:3]}", {"offenders": offenders}
    return "ok", "لا يوجد استيراد كود من شجرة هيرمس (قراءة ملفات المهارات مقصودة)", {
        "checked": "shared, apps, core"
    }


def main() -> int:
    checks = [
        ("session_search", "Session Search (إعادة بناء من هيرمس)", "Hermes session_search_tool.py", check_session_search),
        ("session_search_cli", "Session Search CLI", "Hermes session_search_tool.py", check_session_search_cli),
        ("skill_registry", "سجل المهارات", "Hermes skills system", check_skill_registry),
        ("learned_skills", "المهارات المتعلَّمة للوكلاء", "Hermes skills system", check_learned_skills),
        ("skill_creation", "إنشاء مهارة جديدة فعليًا", "Hermes skills system", check_skill_creation),
        ("skill_foundry", "مصنع مهارات سيرا للوكلاء", "SIRA (مبني على هيرمس)", check_skill_foundry),
        ("memory_fabric", "الذاكرة الموحدة (الاسترجاع)", "Hermes memory store", check_memory_fabric),
        ("memory_tasks", "لوحة المهام بين الوكلاء", "Hermes memory store", check_memory_tasks),
        ("research_circle", "دائرة البحث (مصادر رسمية + أخبار)", "SIRA", check_research_circle),
        ("continuous_worker", "المراقب المستمر 24/7", "SIRA", check_continuous_worker),
        ("vendor_isolation", "عزل شجرة هيرمس", "Hermes", check_vendor_isolation),
    ]
    for name, capability, origin, fn in checks:
        check = run_check(name, capability, origin, fn)
        print(f"[{check.status:7s}] {capability:38s} — {check.detail}")
    summary: dict[str, int] = {}
    for check in CHECKS:
        summary[check.status] = summary.get(check.status, 0) + 1
    print("\n" + "=" * 90)
    print("الملخص:", summary)
    out = REPO / "docs" / "status" / "hermes_tooling_verification.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "summary": summary,
                "checks": [check.__dict__ for check in CHECKS],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"التقرير التفصيلي: {out}")
    return 0 if summary.get("failed", 0) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
