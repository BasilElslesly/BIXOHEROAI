"""Owner-scoped BIXO workspace and guarded terminal tools.

Terminal execution is deliberately allowlisted, argument-vector based, and
confined to the project workspace. It is not a general-purpose remote shell.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Literal

WORKSPACE = Path("/home/basil/BIXOHEROAI").resolve()
MAX_READ_BYTES = 120_000
MAX_WRITE_BYTES = 50_000
MAX_LIST_ITEMS = 100
MAX_COMMAND_SECONDS = 180
EXCLUDED_PARTS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    "secrets", "credentials", "private", "backups",
}
EXCLUDED_NAMES = {".env", ".env.local", ".env.production", "id_rsa", "id_ed25519"}
EXCLUDED_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".sqlite", ".db", ".jsonl"}
SHELL_META = set(";|&><`$()\n\r")


def _safe_path(relative_path: str) -> Path:
    candidate = Path(relative_path)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("استخدم مسارًا نسبيًا داخل مجلد مشروع BIXO فقط.")
    resolved = (WORKSPACE / candidate).resolve(strict=True)
    if not resolved.is_relative_to(WORKSPACE):
        raise ValueError("المسار خارج مساحة عمل BIXO غير مسموح.")
    if any(part in EXCLUDED_PARTS for part in resolved.relative_to(WORKSPACE).parts):
        raise ValueError("الوصول للمجلد ده محظور من أدوات BIXO.")
    if resolved.name in EXCLUDED_NAMES or resolved.suffix.lower() in EXCLUDED_SUFFIXES:
        raise ValueError("نوع الملف ده مستبعد لحماية الأسرار والبيانات.")
    return resolved


def _safe_new_path(relative_path: str) -> Path:
    candidate = Path(relative_path)
    if candidate.is_absolute() or ".." in candidate.parts or not candidate.name:
        raise ValueError("استخدم اسم ومسارًا نسبيًا جديدًا داخل مساحة عمل BIXO.")
    parent = (WORKSPACE / candidate).parent.resolve(strict=True)
    if not parent.is_relative_to(WORKSPACE):
        raise ValueError("المسار خارج مساحة عمل BIXO غير مسموح.")
    parts = parent.relative_to(WORKSPACE).parts
    if any(part in EXCLUDED_PARTS for part in parts):
        raise ValueError("الكتابة داخل المجلد ده محظورة.")
    if candidate.name in EXCLUDED_NAMES or candidate.suffix.lower() in EXCLUDED_SUFFIXES:
        raise ValueError("نوع الملف ده مستبعد لحماية الأسرار والبيانات.")
    target = parent / candidate.name
    if target.exists() or target.is_symlink():
        raise FileExistsError("الملف موجود بالفعل؛ تعديل الملفات القائمة يتم عبر أداة patch المراجَعة.")
    return target


def list_workspace_files(relative_path: str = ".") -> str:
    """List files in a relative BIXO project directory; never follows symlinks."""
    path = _safe_path(relative_path)
    if not path.is_dir():
        raise ValueError("المسار المطلوب مش مجلد.")
    entries = []
    for item in sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold())):
        if item.is_symlink() or item.name in EXCLUDED_NAMES or item.name in EXCLUDED_PARTS:
            continue
        if item.suffix.lower() in EXCLUDED_SUFFIXES:
            continue
        entries.append(("DIR" if item.is_dir() else "FILE") + "  " + str(item.relative_to(WORKSPACE)))
        if len(entries) >= MAX_LIST_ITEMS:
            break
    return "\n".join(entries) if entries else "المجلد فاضي أو لا يحتوي عناصر مسموح بعرضها."


def read_workspace_file(relative_path: str) -> str:
    """Read a bounded, non-secret text file from the BIXO project workspace."""
    path = _safe_path(relative_path)
    if not path.is_file():
        raise ValueError("الملف المطلوب غير موجود.")
    size = path.stat().st_size
    if size > MAX_READ_BYTES:
        raise ValueError(f"الملف كبير ({size} bytes). الحد الأقصى {MAX_READ_BYTES} bytes.")
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("الملف مش نص UTF-8؛ القراءة دي غير مدعومة.") from exc


def create_workspace_file(relative_path: str, content: str) -> str:
    """Create a new UTF-8 file in the workspace without overwriting existing files."""
    if len(content.encode("utf-8")) > MAX_WRITE_BYTES:
        raise ValueError(f"حجم الملف أكبر من الحد المسموح ({MAX_WRITE_BYTES} bytes).")
    path = _safe_new_path(relative_path)
    with path.open("x", encoding="utf-8", newline="") as handle:
        handle.write(content)
    return f"تم إنشاء الملف: {path.relative_to(WORKSPACE)} ({path.stat().st_size} bytes)."



def _vscode_environment() -> dict[str, str]:
    """Pass GUI session variables only; never leak API keys into the editor process."""
    allowed = {
        "PATH", "HOME", "LANG", "DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR",
        "DBUS_SESSION_BUS_ADDRESS", "XAUTHORITY", "XDG_CURRENT_DESKTOP", "DESKTOP_SESSION",
        "GDK_BACKEND", "QT_QPA_PLATFORM", "ELECTRON_OZONE_PLATFORM_HINT",
    }
    return {key: value for key, value in os.environ.items() if key in allowed and value}


def open_bixo_workspace_in_vscode(relative_path: str = ".") -> str:
    """Open an allowlisted BIXO workspace folder in the existing VS Code session."""
    executable = shutil.which("code")
    if not executable:
        return "VS Code CLI غير موجود؛ لم يتم تشغيل أي شيء."
    path = _safe_path(relative_path)
    if not path.is_dir():
        raise ValueError("المسار المطلوب لازم يكون مجلدًا.")
    env = _vscode_environment()
    if not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
        return "VS Code مثبت، لكن خدمة BIXO لا ترى جلسة رسومية مفتوحة حاليًا."
    try:
        subprocess.Popen(
            [executable, "--reuse-window", str(path)],
            cwd=WORKSPACE, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        return f"تعذر فتح VS Code ({type(exc).__name__})."
    return f"تم إرسال طلب فتح مساحة العمل إلى VS Code: {path}."


def open_bixo_file_in_vscode(relative_path: str, line: int = 1) -> str:
    """Open a non-sensitive workspace file at a line in VS Code."""
    if line < 1 or line > 1_000_000:
        raise ValueError("رقم السطر خارج النطاق.")
    executable = shutil.which("code")
    if not executable:
        return "VS Code CLI غير موجود؛ لم يتم تشغيل أي شيء."
    path = _safe_path(relative_path)
    if not path.is_file():
        raise ValueError("الملف المطلوب غير موجود.")
    env = _vscode_environment()
    if not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
        return "VS Code مثبت، لكن خدمة BIXO لا ترى جلسة رسومية مفتوحة حاليًا."
    try:
        subprocess.Popen(
            [executable, "--reuse-window", "--goto", f"{path}:{line}"],
            cwd=WORKSPACE, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        return f"تعذر فتح الملف في VS Code ({type(exc).__name__})."
    return f"تم إرسال طلب فتح الملف في VS Code: {path}:{line}."

def _safe_relative_arg(value: str, *, must_exist: bool = True) -> str:
    if value.startswith("-"):
        raise ValueError("وسيط الأمر غير مسموح.")
    path = _safe_path(value) if must_exist else _safe_new_path(value)
    return str(path.relative_to(WORKSPACE))


def _build_allowed_command(parts: list[str]) -> list[str]:
    if not parts or len(parts) > 30:
        raise ValueError("الأمر فارغ أو يحتوي عدد وسائط غير مسموح.")
    if any(any(char in token for char in SHELL_META) for token in parts):
        raise ValueError("رموز shell والأنابيب وتشغيل أوامر متعددة محظورة.")
    command, args = parts[0], parts[1:]

    if command == "pwd" and not args:
        return ["pwd"]
    if command == "ls":
        if any(arg.startswith("-") and arg not in {"-a", "-l", "-la", "-al", "-h"} for arg in args):
            raise ValueError("خيارات ls دي مش مسموحة.")
        paths = [_safe_relative_arg(arg) for arg in args if not arg.startswith("-")]
        flags = [arg for arg in args if arg.startswith("-")]
        return ["ls", *flags, *(paths or ["."])]

    if command == "git":
        if not args:
            raise ValueError("حدد أمر git مسموح.")
        sub = args[0]
        if sub == "status" and args[1:] in ([], ["--short"], ["--short", "--branch"]):
            return ["git", "-C", str(WORKSPACE), "status", *args[1:]]
        if sub == "diff" and args[1:] in ([], ["--stat"]):
            return ["git", "-C", str(WORKSPACE), *args]
        if sub == "log" and len(args) == 3 and args[1] == "-n" and args[2].isdigit() and 1 <= int(args[2]) <= 20:
            return ["git", "-C", str(WORKSPACE), *args, "--oneline"]
        if sub == "show" and args[1:] == ["--stat", "HEAD"]:
            return ["git", "-C", str(WORKSPACE), *args]
        if sub == "branch" and args[1:] == ["--show-current"]:
            return ["git", "-C", str(WORKSPACE), *args]
        raise ValueError("المسموح من git حاليًا: status, diff, log, show --stat HEAD, branch --show-current.")

    if command == "pytest" or (command == "python" and args[:2] == ["-m", "pytest"]):
        pytest_args = args if command == "pytest" else args[2:]
        allowed_flags = {"-q", "-v", "-x", "--tb=short", "--disable-warnings", "--no-header", "--collect-only"}
        safe_args = []
        for arg in pytest_args:
            if arg in allowed_flags:
                safe_args.append(arg)
            elif arg.startswith("-"):
                raise ValueError("خيار pytest غير مسموح.")
            else:
                safe_args.append(_safe_relative_arg(arg))
        return ["pytest", *safe_args] if command == "pytest" else ["python", "-m", "pytest", *safe_args]

    if command == "ruff":
        if args[:1] == ["check"]:
            safe = ["ruff", "check"]
            for arg in args[1:]:
                if arg.startswith("-"):
                    if arg not in {"--output-format=concise", "--statistics"}:
                        raise ValueError("خيار ruff غير مسموح.")
                    safe.append(arg)
                else:
                    safe.append(_safe_relative_arg(arg))
            return safe
        if args[:2] == ["format", "--check"]:
            safe = ["ruff", "format", "--check"]
            safe.extend(_safe_relative_arg(arg) for arg in args[2:])
            return safe
        raise ValueError("المسموح: ruff check أو ruff format --check.")

    if command == "npm" and len(args) >= 4 and args[0] == "--prefix" and args[2] == "run":
        prefix = _safe_relative_arg(args[1])
        if args[3] not in {"build", "test", "lint", "typecheck"} or len(args) > 4:
            raise ValueError("المسموح عبر npm هو build/test/lint/typecheck داخل مجلد المشروع.")
        return ["npm", "--prefix", str(WORKSPACE / prefix), "run", args[3]]

    if command == "ollama" and args in (["list"], ["ps"]):
        return ["ollama", *args]
    if command == "docker" and args == ["ps"]:
        return ["docker", "ps", "--format", "table {{.Names}}\\t{{.Image}}\\t{{.Status}}"]
    if command == "systemctl" and len(args) == 3 and args[:2] == ["--user", "status"]:
        if args[2] not in {"bixoheroai-agent-orchestrator.service", "bixoheroai-telegram.service", "bixoheroai-n8n.service"}:
            raise ValueError("فحص الخدمات مسموح لخدمات BIXO المحددة فقط.")
        return ["systemctl", "--user", "status", "--no-pager", args[2]]
    raise ValueError(
        "الأمر غير موجود في القائمة الآمنة. المسموح: pwd, ls, git status/diff/log/show, "
        "pytest, ruff check/format --check, npm build/test/lint/typecheck, ollama list/ps, "
        "docker ps, وفحص خدمات BIXO المحددة."
    )


def run_bixo_terminal(command: str) -> str:
    """Run one allowlisted terminal command; no shell, sudo, deletion, or arbitrary execution."""
    if not command.strip() or len(command) > 1200:
        raise ValueError("الأمر فارغ أو أطول من الحد المسموح.")
    try:
        parts = shlex.split(command, posix=True)
        argv = _build_allowed_command(parts)
        result = subprocess.run(
            argv,
            cwd=WORKSPACE,
            env={
                "PATH": "/home/basil/.local/bin:/home/basil/Applications/node-v24.18.0/bin:/usr/local/bin:/usr/bin:/bin",
                "HOME": "/home/basil",
                "LANG": "C.UTF-8",
                "XDG_RUNTIME_DIR": os.getenv("XDG_RUNTIME_DIR", ""),
                "DBUS_SESSION_BUS_ADDRESS": os.getenv("DBUS_SESSION_BUS_ADDRESS", ""),
            },
            capture_output=True,
            text=True,
            timeout=MAX_COMMAND_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "انتهت مهلة تنفيذ الأمر؛ أوقفه النظام بعد الحد الزمني."
    except OSError as exc:
        return f"تعذر تشغيل الأمر ({type(exc).__name__})."
    output = (result.stdout + result.stderr).strip()
    return f"exit_code={result.returncode}\n{output[:12000]}" if output else f"exit_code={result.returncode}\n(بدون مخرجات)"


def run_device_check(check: Literal[
    "git_status", "system_resources", "ollama_models",
    "orchestrator_status", "telegram_status", "orchestrator_health",
]) -> str:
    """Run one predefined read-only diagnostic; arbitrary commands are impossible."""
    commands = {
        "git_status": (["git", "status", "--short", "--branch"], str(WORKSPACE)),
        "system_resources": (["free", "-h"], str(WORKSPACE)),
        "ollama_models": (["ollama", "list"], str(WORKSPACE)),
        "orchestrator_status": (["systemctl", "--user", "is-active", "bixoheroai-agent-orchestrator.service"], str(WORKSPACE)),
        "telegram_status": (["systemctl", "--user", "is-active", "bixoheroai-telegram.service"], str(WORKSPACE)),
        "orchestrator_health": (["curl", "--fail", "--silent", "--show-error", "--max-time", "4", "http://127.0.0.1:8034/health"], str(WORKSPACE)),
    }
    argv, cwd = commands[check]
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": "/home/basil",
        "LANG": "C.UTF-8",
        "XDG_RUNTIME_DIR": os.getenv("XDG_RUNTIME_DIR", ""),
        "DBUS_SESSION_BUS_ADDRESS": os.getenv("DBUS_SESSION_BUS_ADDRESS", ""),
    }
    try:
        result = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=8, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"تعذر تنفيذ الفحص ({type(exc).__name__})."
    output = (result.stdout + result.stderr).strip()
    return f"exit_code={result.returncode}\n{output[:8000]}" if output else f"exit_code={result.returncode}\n(بدون مخرجات)"


def register_niro_read_tools(agent) -> None:
    """Read-only workspace/diagnostic tools for NIRO (no writes, no terminal)."""
    agent.tool_plain(
        name="list_bixo_workspace",
        description="استعرض ملفات ومجلدات مشروع BIXO فقط (قراءة). استخدم مسارًا نسبيًا مثل apps/assistant.",
    )(list_workspace_files)
    agent.tool_plain(
        name="read_bixo_file",
        description="اقرأ ملفًا نصيًا غير حساس داخل مشروع BIXO فقط (قراءة). لا أسرار ولا قواعد بيانات.",
    )(read_workspace_file)
    agent.tool_plain(
        name="run_bixo_device_check",
        description="فحص تشخيصي قراءة فقط من القائمة الثابتة: git_status, system_resources, ollama_models, orchestrator_status, telegram_status, orchestrator_health.",
    )(run_device_check)


def register_device_tools(agent) -> None:
    """Attach owner-only, workspace-confined tools to BIXO agents."""
    agent.tool_plain(
        name="list_bixo_workspace",
        description="استعرض ملفات ومجلدات مشروع BIXO فقط. استخدم مسارًا نسبيًا مثل apps/assistant أو core/agent-orchestrator.",
    )(list_workspace_files)
    agent.tool_plain(
        name="read_bixo_file",
        description="اقرأ ملفًا نصيًا غير حساس داخل مشروع BIXO فقط. لا تستخدمه لملفات الأسرار أو قواعد البيانات.",
    )(read_workspace_file)
    agent.tool_plain(
        name="create_bixo_file",
        description="أنشئ ملف UTF-8 جديدًا داخل مشروع BIXO فقط. لا تستبدل ملفًا موجودًا؛ تعديل الملفات القائمة يتم عبر أداة patch المراجَعة. ممنوع الأسرار وقواعد البيانات والنسخ الاحتياطية.",
    )(create_workspace_file)
    agent.tool_plain(
        name="open_bixo_workspace_in_vscode",
        description="افتح مجلد مشروع BIXO أو مجلدًا فرعيًا مسموحًا داخل VS Code المثبت على الجهاز. هذا يفتح المحرر فقط؛ تعديلات الكود تظل عبر أدوات BIXO المراجَعة.",
    )(open_bixo_workspace_in_vscode)
    agent.tool_plain(
        name="open_bixo_file_in_vscode",
        description="افتح ملفًا نصيًا غير حساس داخل مشروع BIXO في VS Code عند سطر محدد. لا يقرأ أسرارًا ولا يكتب ملفات.",
    )(open_bixo_file_in_vscode)
    agent.tool_plain(
        name="run_bixo_terminal",
        description=(
            "نفّذ أمر Terminal واحدًا من القائمة الآمنة داخل مشروع BIXO فقط، بدون shell أو sudo أو أوامر حذف أو أوامر حرة. "
            "المسموح: pwd, ls, git status/diff/log/show, pytest, ruff check/format --check, "
            "npm build/test/lint/typecheck, ollama list/ps, docker ps, وفحص حالة خدمات BIXO. "
            "أي أمر خارج القائمة مرفوض. يجب أن يكون طلب التنفيذ صادرًا صراحة من المالك عبر Telegram أو واجهة BIXO."
        ),
        timeout=MAX_COMMAND_SECONDS + 5,
    )(run_bixo_terminal)
    agent.tool_plain(
        name="run_bixo_device_check",
        description="نفّذ فحصًا تشخيصيًا واحدًا من القائمة الثابتة: git_status أو system_resources أو ollama_models أو orchestrator_status أو telegram_status أو orchestrator_health.",
    )(run_device_check)
