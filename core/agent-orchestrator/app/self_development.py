"""Owner-scoped self-development tools for BIXO.

BIXO may create and update source/documentation files in its own workspace,
apply validated unified diffs, and run a fixed set of project checks. It
cannot delete files, change Git metadata, read/write secrets, touch runtime
data, or execute arbitrary shell commands through this module.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path, PurePosixPath
from typing import Literal

from app.config import Settings
from app.trajectory_eval import recent_trajectory_lessons

WORKSPACE = Path("/home/basil/BIXOHEROAI").resolve()
MAX_PATCH_BYTES = 80_000
MAX_OUTPUT_CHARS = 12_000


def _isolated_git_home() -> str:
    """Return a private, non-world-writable HOME for allowlisted Git checks."""
    path = Path.home() / ".local/state/bixoheroai/git-home"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path, 0o700)
    return str(path)
PROTECTED_PARTS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".opencode",
    "backups", "data", "models", "logs", "secrets", "credentials", "private",
}
PROTECTED_NAMES = {
    ".env", ".env.local", ".env.production", "auth.json", "credentials.json",
    "id_rsa", "id_ed25519", "agents.md", "opencode.json", "opencode.jsonc", "mcp_servers.json",
}
PROTECTED_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".sqlite", ".db", ".dump"}
PROTECTED_PATHS = {
    "core/agent-orchestrator/app/self_development.py",
    "core/agent-orchestrator/app/coding_agent.py",
    "core/agent-orchestrator/app/agents.py",
    "core/agent-orchestrator/app/config.py",
    "core/agent-orchestrator/app/mcp_auth.py",
    "core/agent-orchestrator/app/device_tools.py",
    "apps/programming/mcp_server.py",
}
ALLOWED_SUFFIXES = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".json", ".jsonc",
    ".yaml", ".yml", ".toml", ".md", ".rst", ".html", ".css", ".scss",
    ".sh", ".sql", ".ini", ".cfg", ".txt", ".xml", ".svg",
}
PYTHON = "/home/basil/BIXOHEROAI/core/agent-orchestrator/venv/bin/python"

CHECKS: dict[str, list[str]] = {
    "git_status": ["git", "status", "--short", "--branch"],
    "git_diff_check": ["git", "diff", "--check"],
    "unit_tests": [PYTHON, "-m", "pytest", "-q", "tests/unit"],
    "compile_orchestrator": [PYTHON, "-m", "compileall", "-q", "core/agent-orchestrator/app"],
}


def _validate_relative_path(raw: str) -> Path:
    value = raw.strip().replace("\\", "/")
    candidate = PurePosixPath(value)
    if not value or candidate.is_absolute() or any(part in {"", ".", ".."} for part in candidate.parts):
        raise ValueError("المسار لازم يكون نسبيًا وواضحًا داخل مشروع BIXO.")
    if any(part in PROTECTED_PARTS for part in candidate.parts):
        raise ValueError("المسار ده محمي ولا يمكن تعديله بأداة التطوير الذاتي.")
    normalized = candidate.as_posix().casefold()
    if normalized in PROTECTED_PATHS:
        raise ValueError("ملف تحكم أمني/تشغيلي محمي ولا يمكن تعديله بأداة التطوير الذاتي.")
    name = candidate.name.casefold()
    suffix = Path(name).suffix
    if name in PROTECTED_NAMES or name.startswith(".env"):
        raise ValueError("ملفات الأسرار والإعدادات الحساسة محمية.")
    if suffix in PROTECTED_SUFFIXES or suffix not in ALLOWED_SUFFIXES:
        raise ValueError("نوع الملف غير مسموح تعديله من أداة التطوير الذاتي.")
    target = WORKSPACE.joinpath(*candidate.parts)
    resolved = target.resolve(strict=False)
    if not resolved.is_relative_to(WORKSPACE):
        raise ValueError("المسار خرج خارج مساحة عمل BIXO.")
    current = WORKSPACE
    for part in candidate.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("تعديل المسارات الرمزية غير مسموح.")
    return target


def _patch_paths(patch: str) -> list[str]:
    if len(patch.encode("utf-8")) > MAX_PATCH_BYTES:
        raise ValueError(f"حجم التعديل أكبر من الحد ({MAX_PATCH_BYTES} bytes).")
    if "GIT binary patch" in patch or "new file mode 120000" in patch or "old mode 120000" in patch:
        raise ValueError("التعديلات الثنائية والروابط الرمزية غير مسموحة.")
    paths: list[str] = []
    old_path: str | None = None
    new_path: str | None = None
    for line in patch.splitlines():
        if line.startswith(("rename from ", "rename to ", "copy from ", "copy to ", "*** Delete File:")):
            raise ValueError("حذف الملفات أو نقلها غير مسموح من أداة التطوير الذاتي.")
        if line.startswith("--- "):
            old_path = line[4:].split("\t", 1)[0].strip()
            old_path = old_path.removeprefix("a/")
            if old_path == "/dev/null":
                old_path = None
        elif line.startswith("+++ "):
            new_path = line[4:].split("\t", 1)[0].strip()
            new_path = new_path.removeprefix("b/")
            if new_path == "/dev/null":
                raise ValueError("حذف الملفات غير مسموح من أداة التطوير الذاتي.")
            if old_path:
                _validate_relative_path(old_path)
            _validate_relative_path(new_path)
            paths.append(new_path)
            old_path = None
            new_path = None
    if not paths:
        raise ValueError("لم أجد ملفات مستهدفة بصيغة unified diff.")
    return paths


BACKUP_ROOT = WORKSPACE / "backups" / "code"
LAST_MANIFEST = BACKUP_ROOT / "last_patch_manifest.json"


def _snapshot_targets(paths: list[str]) -> dict | None:
    """Copy pre-patch content of every target into backups/code/<run>/ for rollback."""
    run_id = time.strftime("%Y%m%d-%H%M%S")
    run_dir = BACKUP_ROOT / run_id
    files: list[dict] = []
    for rel in paths:
        target = WORKSPACE.joinpath(*PurePosixPath(rel).parts)
        if not target.is_file():
            continue  # newly created files need no snapshot; rollback removes them
        backup_path = run_dir / rel
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        backup_path.write_bytes(target.read_bytes())
        files.append({"path": rel, "backup": str(backup_path), "existed": True})
    for rel in paths:
        if not any(f["path"] == rel for f in files):
            files.append({"path": rel, "backup": None, "existed": False})
    if not files:
        return None
    run_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"run_id": run_id, "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "files": files}
    LAST_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    LAST_MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    return manifest


def rollback_bixo_last_patch() -> str:
    """Restore the pre-patch content of the most recent applied patch."""
    if not LAST_MANIFEST.is_file():
        return "لا يوجد تعديل سابق قابل للتراجع (لا يوجد manifest). لم يتم تغيير أي ملف."
    try:
        manifest = json.loads(LAST_MANIFEST.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        return f"manifest غير قابل للقراءة ({type(exc).__name__})؛ لم يتم تغيير أي ملف."
    restored, removed, missing = [], [], []
    for item in manifest.get("files", []):
        target = WORKSPACE.joinpath(*PurePosixPath(item["path"]).parts)
        backup = item.get("backup")
        if item.get("existed") and backup and Path(backup).is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(Path(backup).read_bytes())
            restored.append(item["path"])
        elif not item.get("existed") and target.is_file():
            target.unlink()
            removed.append(item["path"])
        else:
            missing.append(item["path"])
    LAST_MANIFEST.unlink(missing_ok=True)
    return (
        f"تراجع عن آخر تعديل: restored={restored} removed={removed}"
        + (f" missing={missing}" if missing else "")
        + ". شغّل compile_orchestrator وunit_tests للتحقق بعد التراجع."
    )


def apply_bixo_patch(patch: str) -> str:
    """Apply a validated, non-deleting unified diff inside the BIXO workspace."""
    if not patch.strip():
        raise ValueError("التعديل البرمجي فارغ.")
    paths = _patch_paths(patch)
    manifest = _snapshot_targets(paths)
    safe_env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": _isolated_git_home(),
        "LANG": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
    }
    check = subprocess.run(
        ["git", "apply", "--check", "--whitespace=nowarn", "-"],
        cwd=WORKSPACE, env=safe_env, input=patch, text=True,
        capture_output=True, timeout=20, check=False,
    )
    if check.returncode:
        detail = (check.stderr or check.stdout).strip()[-4000:]
        return f"لم يتم تطبيق أي تعديل. فشل التحقق المسبق:\n{detail}"
    result = subprocess.run(
        ["git", "apply", "--whitespace=nowarn", "-"],
        cwd=WORKSPACE, env=safe_env, input=patch, text=True,
        capture_output=True, timeout=30, check=False,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()[-4000:]
        return f"فشل تطبيق التعديل ولم يتم تأكيد نجاحه:\n{detail}"
    stat = subprocess.run(
        ["git", "diff", "--stat", "--", *paths],
        cwd=WORKSPACE, env=safe_env, capture_output=True, text=True, timeout=10, check=False,
    )
    return (
        "تم تطبيق التعديل داخل مساحة عمل BIXO فقط. لم يتم حذف أو نقل ملفات."
        + (f" نسخة احتياطية قبل التعديل: {manifest['run_id']} (rollback_bixo_last_patch للتراجع)." if manifest else "")
        + "\n" + (stat.stdout.strip() or "تم إنشاء/تحديث الملفات المطلوبة.")
    )


def run_bixo_project_check(check: Literal[
    "git_status", "git_diff_check", "unit_tests", "compile_orchestrator"
]) -> str:
    """Run one predefined project check; arbitrary shell commands are not accepted."""
    argv = CHECKS[check]
    safe_env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": _isolated_git_home(),
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": str(WORKSPACE / "core/agent-orchestrator"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
    }
    try:
        result = subprocess.run(
            argv, cwd=WORKSPACE, env=safe_env, capture_output=True,
            text=True, timeout=180, check=False,
        )
    except subprocess.TimeoutExpired:
        return f"انتهت مهلة الفحص {check}. لم يتم تشغيل أوامر أخرى."
    except OSError as exc:
        return f"تعذر تشغيل الفحص {check}: {type(exc).__name__}."
    output = (result.stdout + result.stderr).strip()
    output = output[-MAX_OUTPUT_CHARS:] if output else "(بدون مخرجات)"
    return f"check={check}\nexit_code={result.returncode}\n{output}"


def _recent_trajectory_summaries(records: list[dict]) -> str:
    """Render recent trajectory evaluations for the owner agent (read-only)."""
    if not records:
        return "لا توجد تقييمات مسار محفوظة بعد."
    lines = []
    for rec in records:
        meta = rec.get("metadata", {})
        flags = "، ".join(meta.get("flags", [])) or "لا ملاحظات"
        evidence = ", ".join(meta.get("evidence_kinds", [])) or "لا شيء"
        reviewed = meta.get("reviewed_report", "")
        lines.append(
            f"- [{str(rec.get('created_at', ''))[:16]}] درجة {meta.get('score')}/100 "
            f"({meta.get('verdict')}) | حالة {meta.get('status')} | محاولات {meta.get('attempts')} "
            f"| مراجعة {reviewed} | دليل: {evidence} "
            f"| ملاحظات: {flags} | المهمة: {str(rec.get('title', ''))[:130]}"
        )
    return f"أحدث {len(lines)} تقييم مسار:\n" + "\n".join(lines)


async def _recent_trajectory_evaluations_tool(limit: int) -> str:
    records = await recent_trajectory_lessons(Settings(), int(limit))
    return _recent_trajectory_summaries(records)


def register_self_development_tools(agent) -> None:
    """Expose bounded source editing and fixed checks to BIXO's owner agent."""
    agent.tool_plain(
        name="apply_bixo_code_patch",
        description=(
            "طبّق unified diff لإنشاء أو تعديل ملفات الكود والتوثيق داخل مشروع BIXO. "
            "مسموح تعديل المصدر فقط. الحذف والنقل والملفات الحساسة وقواعد البيانات وبيانات التشغيل وGit metadata محمية. "
            "افحص الملفات أولاً ثم أرسل patch كاملًا."
        ),
        timeout=45,
    )(apply_bixo_patch)
    agent.tool_plain(
        name="run_bixo_project_check",
        description=(
            "شغّل فحصًا محددًا فقط: git_status أو git_diff_check أو unit_tests أو compile_orchestrator. "
            "لا يقبل أوامر shell حرة."
        ),
        timeout=190,
    )(run_bixo_project_check)
    agent.tool_plain(
        name="rollback_bixo_last_patch",
        description=(
            "تراجع عن آخر تعديل ناجح طبّقته بأداة apply_bixo_code_patch، مستعيدًا المحتوى السابق "
            "من النسخة الاحتياطية. استخدمه فقط عند فشل الاختبارات بعد التعديل. ثم أعد الفحوص."
        ),
        timeout=30,
    )(rollback_bixo_last_patch)
    agent.tool_plain(
        name="get_recent_trajectory_evaluations",
        description=(
            "اقرأ أحدث تقييمات المسار (Trajectory Evaluation) لمهام البرمجة السابقة: الدرجة والحالة "
            "والمحاولات والملاحظات والأنماط المتكررة — للتعلم من التصحيحات قبل تنفيذ مهمة جديدة. قراءة فقط."
        ),
        timeout=15,
    )(_recent_trajectory_evaluations_tool)
