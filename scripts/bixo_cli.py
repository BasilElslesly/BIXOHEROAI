"""bixo — واجهة سطر أوامر خفيفة لخدمات BASILLIO.

هذه الأداة **ليست وكيلًا ولا بيئة تشغيل جديدة**: هي عميل HTTP رفيع يتكلم
مع المنسّق (agent-orchestrator) والخدمات التي يشرف عليها BASILLIO. لا
نموذج فيها، ولا حلقة تفكير، ولا ذاكرة خاصة بها، ولا حالة محفوظة.

كل أمر يقابل نقطة endpoint موجودة في `core/agent-orchestrator/app/main.py`،
فالإضافة إلى BASILLIO لا تحتاج تعديل هذا الملف إلا في حالات استثنائية.

الاستخدام:
    bixo agents
    bixo ask "افحص مشروع BIXO"
    bixo run "اشرح مسار الذاكرة" --domain general
    bixo approve <thread_id> --yes
    bixo memory add preference "لغة الرد" "العربية"
    bixo profile
    bixo estop on
    bixo health

رمز الخروج:
    0 نجاح، 1 خطأ من الخدمة، 2 خطأ في الاستخدام، 3 بانتظار موافقة المالك.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = "http://127.0.0.1:8034"
TOKEN_ENV = "BIXOHEROAI_OWNER_API_TOKEN"
TOKEN_FILE = Path("/home/basil/.config/bixoheroai/owner-api.env")
URL_ENV = "BIXOHEROAI_CLI_URL"

EXIT_OK = 0
EXIT_SERVICE_ERROR = 1
EXIT_USAGE = 2
EXIT_AWAITING_APPROVAL = 3


class CliError(RuntimeError):
    """خطأ متوقع يُعرض للمستخدم برمز خروج واضح."""


def _read_token() -> str:
    """يقرأ توكن المالك من البيئة أو من ملف خدمة BASILLIO."""
    token = (os.environ.get(TOKEN_ENV) or "").strip()
    if token:
        return token
    try:
        for line in TOKEN_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            if key.strip() == TOKEN_ENV:
                return value.strip().strip('"').strip("'")
    except OSError:
        pass
    raise CliError(
        f"توكن المالك غير موجود. ضع {TOKEN_ENV} في البيئة أو في {TOKEN_FILE}."
    )


def _base_url() -> str:
    return (os.environ.get(URL_ENV) or DEFAULT_BASE_URL).rstrip("/")


def _request(
    method: str,
    path: str,
    payload: dict | None = None,
    *,
    timeout: float = 300.0,
) -> Any:
    """طلب واحد إلى المنسّق مع توكن المالك."""
    url = f"{_base_url()}{path}"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=body, method=method)
    request.add_header("X-BIXOHEROAI-Owner-Token", _read_token())
    request.add_header("Accept", "application/json")
    if body is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(detail).get("detail", detail)
        except (TypeError, ValueError):
            pass
        raise CliError(f"الخدمة ردّت {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise CliError(f"تعذّر الاتصال بالمنسّق على {url}: {exc.reason}") from exc
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        return {"raw": raw}


def _print(payload: Any, as_text: bool = False) -> None:
    if as_text and isinstance(payload, dict):
        print(_human(payload))
        return
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _human(payload: dict) -> str:
    """عرض عربي مختصر للاستجابة."""
    if "result" in payload and isinstance(payload["result"], dict):
        result = payload["result"]
        answer = result.get("answer") or ""
        status = result.get("status", "")
        head = f"[{status}] thread={result.get('thread_id','')}"
        if result.get("requires_approval"):
            head += f" — يحتاج موافقة: {result.get('approval_reason','')}"
        return f"{head}\n{answer}".strip()
    if "agents" in payload:
        agents = payload["agents"]
        lines = [f"المشرف: {payload.get('supervisor','BASILLIO')}", f"الوكلاء ({len(agents)}):"]
        for agent in agents:
            if isinstance(agent, dict):
                domains = ",".join(agent.get("assigned_domains", []))
                lines.append(
                    f"  - {agent.get('agent_id','')} ({agent.get('kind','')}): {agent.get('purpose','')[:120]}"
                )
                if domains:
                    lines.append(f"      المجالات: {domains}")
            else:
                lines.append(f"  - {agent}")
        return "\n".join(lines)
    return json.dumps(payload, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- أوامر


def cmd_agents(args: argparse.Namespace) -> int:
    _print(_request("GET", "/v1/basillio/agents"), args.text)
    return EXIT_OK


def cmd_ask(args: argparse.Namespace) -> int:
    payload: dict[str, Any] = {"message": args.task}
    if args.domain:
        payload["domain"] = args.domain
    if args.thread:
        payload["thread_id"] = args.thread
    if args.entry:
        payload["entry_agent"] = args.entry
    response = _request("POST", "/v1/basillio/run", payload)
    _print(response, args.text)
    result = response.get("result") if isinstance(response, dict) else None
    if isinstance(result, dict) and result.get("status") == "awaiting_approval":
        return EXIT_AWAITING_APPROVAL
    return EXIT_OK


def cmd_run(args: argparse.Namespace) -> int:
    payload: dict[str, Any] = {"message": args.task}
    if args.domain:
        payload["domain"] = args.domain
    if args.thread:
        payload["thread_id"] = args.thread
    response = _request("POST", "/v1/agent/run", payload)
    _print(response, args.text)
    if isinstance(response, dict) and response.get("status") == "awaiting_approval":
        return EXIT_AWAITING_APPROVAL
    return EXIT_OK


def cmd_approve(args: argparse.Namespace) -> int:
    response = _request(
        "POST",
        "/v1/agent/approve",
        {"thread_id": args.thread_id, "approved": bool(args.yes)},
    )
    _print(response, args.text)
    return EXIT_OK


def cmd_memory(args: argparse.Namespace) -> int:
    payload = {
        "memory_type": args.memory_type,
        "title": args.title,
        "content": args.content,
        "source_label": args.source_label,
        "confidence": args.confidence,
    }
    _print(_request("POST", "/v1/memory", payload), args.text)
    return EXIT_OK


def cmd_profile(args: argparse.Namespace) -> int:
    path = "/v1/memory/profile" + ("?refresh=true" if args.refresh else "")
    _print(_request("GET", path), args.text)
    return EXIT_OK


def cmd_estop(args: argparse.Namespace) -> int:
    if args.state is None:
        _print(_request("GET", "/v1/system/estop"), args.text)
        return EXIT_OK
    payload = {"enabled": args.state == "on", "reason": args.reason or ""}
    _print(_request("POST", "/v1/system/estop", payload), args.text)
    return EXIT_OK


def cmd_health(args: argparse.Namespace) -> int:
    _print(_request("GET", "/health"), args.text)
    return EXIT_OK


def cmd_mcp_health(args: argparse.Namespace) -> int:
    _print(_request("GET", "/v1/mcp/health"), args.text)
    return EXIT_OK


def cmd_usage(args: argparse.Namespace) -> int:
    _print(_request("GET", "/v1/usage/summary"), args.text)
    return EXIT_OK


def cmd_knowledge_index(args: argparse.Namespace) -> int:
    _print(_request("POST", "/v1/knowledge/index-workspace", {}), args.text)
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bixo",
        description="واجهة سطر أوامر خفيفة لأوامر BASILLIO (عميل HTTP فقط).",
    )
    parser.add_argument("--url", default=None, help=f"عنوان المنسّق (افتراضي {DEFAULT_BASE_URL}).")
    parser.add_argument("--text", action="store_true", help="عرض عربي مختصر بدل JSON.")
    sub = parser.add_subparsers(dest="command", required=True)

    agents = sub.add_parser("agents", help="اعرض المشرف والوكلاء المسجلين.")
    agents.set_defaults(func=cmd_agents)

    ask = sub.add_parser("ask", help="مهمة للمالك عبر BASILLIO (المشرف يوزّعها).")
    ask.add_argument("task")
    ask.add_argument("--domain", default="")
    ask.add_argument("--thread", default="")
    ask.add_argument("--entry", choices=["bixo", "diva"], default="")
    ask.set_defaults(func=cmd_ask)

    run = sub.add_parser("run", help="مهمة لوكيل محدد مباشرة.")
    run.add_argument("task")
    run.add_argument("--domain", default="")
    run.add_argument("--thread", default="")
    run.set_defaults(func=cmd_run)

    approve = sub.add_parser("approve", help="وافق على (أو ارفض) تشغيل بانتظار موافقة.")
    approve.add_argument("thread_id")
    approve.add_argument("--yes", action="store_true", help="الموافقة بدل الرفض.")
    approve.set_defaults(func=cmd_approve)

    memory = sub.add_parser("memory", help="اكتب ذاكرة في Basil Memories.")
    memory_sub = memory.add_subparsers(dest="memory_command", required=True)
    memory_add = memory_sub.add_parser("add", help="اكتب ذاكرة جديدة.")
    memory_add.add_argument("memory_type")
    memory_add.add_argument("title")
    memory_add.add_argument("content")
    memory_add.add_argument("--source-label", default="BIXO CLI")
    memory_add.add_argument(
        "--confidence", default="unreviewed", choices=["verified", "provisional", "unreviewed"]
    )
    memory.set_defaults(func=cmd_memory)

    profile = sub.add_parser("profile", help="اعرض ملف المستخدم المشتق من Basil Memories.")
    profile.add_argument("--refresh", action="store_true", help="أعد بناء الملف من الذاكرة.")
    profile.set_defaults(func=cmd_profile)

    estop = sub.add_parser("estop", help="حالة الإيقاف الطارئ أو تشغيله.")
    estop.add_argument("state", nargs="?", choices=["on", "off"], default=None)
    estop.add_argument("--reason", default="")
    estop.set_defaults(func=cmd_estop)

    health = sub.add_parser("health", help="حالة المنسّق.")
    health.set_defaults(func=cmd_health)

    mcp = sub.add_parser("mcp-health", help="حالة خوادم MCP.")
    mcp.set_defaults(func=cmd_mcp_health)

    usage = sub.add_parser("usage", help="ملخص استهلاك الرموز والتكلفة.")
    usage.set_defaults(func=cmd_usage)

    knowledge = sub.add_parser("knowledge", help="أوامر المعرفة.")
    knowledge_sub = knowledge.add_subparsers(dest="knowledge_command", required=True)
    knowledge_index = knowledge_sub.add_parser("index", help="افهرس ملفات المشروع المسموح بها.")
    knowledge_index.set_defaults(func=cmd_knowledge_index)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "url", None):
        os.environ[URL_ENV] = args.url
    try:
        return int(args.func(args))
    except CliError as exc:
        print(f"خطأ: {exc}", file=sys.stderr)
        return EXIT_SERVICE_ERROR
    except KeyboardInterrupt:
        print("أُلغي الأمر.", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
