"""NIRO continuous R&D cycle worker (owner-mandated, 2026-11-23).

Runs NIRO's platform review around the clock with a rotating focus, then has
BASILLIO verify any pending gap findings. The governance chain is unchanged and
stays owner-controlled: NIRO detects gaps with tool evidence → BASILLIO
verifies (never auto-registered) → VIRA security review → BASILLIO execution
order → BIXO executes → NIRO independently verifies. External, financial, or
irreversible actions still require explicit auditable owner approval, and the
orchestrator's ESTOP cancels in-flight runs immediately.

This worker only TRIGGERS runs over loopback HTTP; it holds no write tools and
touches no production state. Its own cycle log goes to var/niro_rd/.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import time
from pathlib import Path
from typing import Any

import httpx

LOG = logging.getLogger("niro.rd_cycle")

ORCHESTRATOR_URL = os.getenv("BIXOHEROAI_ORCHESTRATOR_URL", "http://127.0.0.1:8034")
STATE_DIR = Path(os.getenv("BIXOHEROAI_VAR_DIR", "/home/basil/BIXOHEROAI/var")) / "niro_rd"
ENV_FILE = Path.home() / ".config" / "bixoheroai" / "owner-api.env"

#: Rotating focus areas: one per cycle so the whole platform gets covered
#: across a day without every run scanning everything.
FOCUS_AREAS: tuple[tuple[str, str], ...] = (
    ("services", "حالة خدمات المنصة (list_bixo_services) وأي خدمة متوقفة أو غير مستقرة مع دليلها"),
    ("providers", "أداء مزودي النماذج (probe_model_providers) وتغير زمن الاستجابة وتعثر السلاسل"),
    ("memory", "جودة الذاكرة والمعرفة المشتركة: تعارضات مفتوحة وتغطية دروس الترميز (قراءة فقط)"),
    ("security", "الوضع الأمني للقراءة فقط: أدوات بصلاحيات أوسع من مهمتها وأسرار مكشوفة في السجلات العامة"),
    ("board", "مراجعة لوحة FlowPlan (get_flowplan_plan/get_flowplan_feedback) وربط ملاحظات المالك بفجوات فنية"),
    ("code_quality", "مسح قراءة فقط لمناطق التعديل الحديثة في core/agent-orchestrator وتوثيق فجوات اختبار"),
    ("learning", "مخرجات التعلم الذاتي وقائمة المهام المفتوحة (list_bixo_improvement_tasks) وتقدمها"),
    ("governance", "سلامة سجل التغييرات var/change_requests: بلاغات بلا تحقق وطلبات متوقفة طويلًا"),
)

RUN_TIMEOUT_SECONDS = int(os.getenv("BIXOHEROAI_RD_RUN_TIMEOUT", "1500"))


def load_niro_token(env_file: Path = ENV_FILE) -> str:
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("BIXOHEROAI_NIRO_API_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def build_focus_prompt(cycle_index: int) -> str:
    area_name, area_task = FOCUS_AREAS[cycle_index % len(FOCUS_AREAS)]
    return (
        "أنت NIRO في دورة مراجعة مستمرة مجدولة لمنصة BIXO. ركّز هذه الدورة على محور واحد فقط:\n"
        f"المحور: {area_name} — {area_task}.\n\n"
        "قواعد صارمة:\n"
        "1) ابدأ بفحص ما هو مفتوح بالفعل: list_bixo_improvement_tasks وlist_change_requests "
        "لتجنب إعادة بلاغ فجوة مكررة أو محققة؛ ممنوع إعادة بلاغ قائم.\n"
        "2) استخدم أدوات القراءة فقط وابنِ كل فجوة بدليل: مخرج أداة حرفي وموضع محدد، عبر "
        "report_gap_finding (لا تنشئ Change Request بنفسك — التحقق والتسجيل لوظيفة BASILLIO).\n"
        "3) إن كان موضوع الفجوة يحتاج بحثًا خارجيًا أو من مصادر SIRA، استخدم request_sira_research "
        "بدل التخمين، واربط نتيجتها بالبلاغ لاحقًا.\n"
        "4) الملاحظات الأمنية تُرفق داخل البلاغ لتدقيق VIRA عند التسجيل؛ لا تحاول أي إصلاح بنفسك.\n"
        "5) إن لم تجد فجوة جديدة في هذا المحور، اذكر ذلك صراحة مع الفحص الذي أجريته — لا تختلق بلاغًا.\n"
        "6) إن رأيت فجوة تستحق اقتراح تحسين منصة، استخدم submit_niro_proposal بعد البلاغ."
    )


def verify_prompt() -> str:
    return (
        "أنت BASILLIO المشرف. دورك الآن تحقق بلاغات فجوات NIRO المعلقة فقط: "
        "1) استدعِ list_pending_gap_findings. 2) لكل بلاغ تحقق من الدليل بمفردك (أعد تشغيل أداة "
        "المصدر أو اقرأ الموضع المذكور) ثم استدعِ verify_and_register_gap للبلاغ الذي دليله كافٍ "
        "فقط؛ البلاغ الضعيف اتركه لرفضه بالأداة نفسها. 3) ممنوع إنشاء طلب من انطباع بلا دليل. "
        "4) لا تصدر أوامر تنفيذ في هذه الدورة؛ أوامر التنفيذ تحتاج موافقة VIRA ومراجعة المالك."
    )


async def call_agent_run(client: httpx.AsyncClient, path: str, message: str,
                         headers: dict[str, str]) -> dict[str, Any]:
    response = await client.post(
        ORCHESTRATOR_URL + path,
        json={"message": message, "domain": "niro" if path == "/v1/niro/run" else "general"},
        headers=headers,
        timeout=RUN_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    payload = response.json()
    return {
        "status": payload.get("status"),
        "provider": payload.get("provider"),
        "answer": (payload.get("answer") or "")[:2000],
    }


def append_cycle_log(record: dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = STATE_DIR / "cycles.jsonl"
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def load_cycle_index() -> int:
    path = STATE_DIR / "state.json"
    try:
        return int(json.loads(path.read_text(encoding="utf-8")).get("cycle", 0))
    except (OSError, ValueError, json.JSONDecodeError):
        return 0


def save_cycle_index(index: int) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    (STATE_DIR / "state.json").write_text(json.dumps({"cycle": index}), encoding="utf-8")


async def run_cycle(client: httpx.AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    cycle_index = load_cycle_index()
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    record: dict[str, Any] = {"started_at": started, "cycle": cycle_index,
                              "focus": FOCUS_AREAS[cycle_index % len(FOCUS_AREAS)][0]}
    try:
        record["niro"] = await call_agent_run(
            client, "/v1/niro/run", build_focus_prompt(cycle_index), headers)
        # BASILLIO verifies pending gap findings right after each NIRO cycle.
        record["basillio"] = await call_agent_run(
            client, "/v1/agent/run", verify_prompt(), headers)
        record["ok"] = True
    except Exception as exc:  # noqa: BLE001 - a failed cycle must not stop the worker
        record["ok"] = False
        record["error"] = f"{type(exc).__name__}: {exc}"[:300]
    append_cycle_log(record)
    save_cycle_index(cycle_index + 1)
    return record


async def main_async(interval_seconds: int) -> None:
    token = load_niro_token()
    headers = {"X-BIXOHEROAI-Niro-Token": token, "X-BIXOHEROAI-Agent": "niro"} if token else {}
    if not token:
        LOG.warning("NIRO token missing from %s; runs will rely on review-mode identity", ENV_FILE)
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        # asyncio's own handler mechanism: raw signal.signal() handlers can
        # deadlock the loop's epoll wait and delay graceful shutdown.
        loop.add_signal_handler(sig, stopping.set)
    LOG.info("NIRO R&D cycle worker started: interval=%ss focus_areas=%d",
             interval_seconds, len(FOCUS_AREAS))
    async with httpx.AsyncClient() as client:
        while not stopping.is_set():
            record = await run_cycle(client, headers)
            LOG.info("cycle %s focus=%s ok=%s", record["cycle"], record["focus"], record["ok"])
            # A failed cycle (provider outage, restart wave) retries quickly so
            # the all-day mandate never idles for a full interval after a blip.
            wait_seconds = interval_seconds if record.get("ok") else min(300, interval_seconds)
            try:
                await asyncio.wait_for(stopping.wait(), timeout=wait_seconds)
            except TimeoutError:
                pass
    LOG.info("NIRO R&D cycle worker stopped cleanly")


def main() -> None:
    parser = argparse.ArgumentParser(description="NIRO continuous R&D cycle worker")
    parser.add_argument("--interval-minutes", type=int, default=90)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    asyncio.run(main_async(args.interval_minutes * 60))


if __name__ == "__main__":
    main()
