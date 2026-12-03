"""سجل العمليات الخلفية: تشغيل أمر طويل في الخلفية ومتابعته بلا تعليق الدورة.

من Hermes: `process_manage` + `process_registry`. مُعاد بناؤه داخل حدود BIXO:

- **نفس القائمة المسموح بها** التي يحرس بها `project_workspace` أوامر المشروع؛
  لا صلاحية جديدة ولا تنفيذ خارج صندوق المشروع.
- **سجل على القرص** (JSON لكل عملية + ملف سجل) لا قاعدة بيانات: بسيط، قابل
  للتدقيق، ولا يحتاج ترحيلًا.
- **لا حذف للسجل**: العملية المنتهية تبقى حتى يُنظَّف السجل صراحةً.
- **توقّف طارئ**: لا تبدأ أي عملية خلفية إذا كان ESTOP مفعّلًا.

الغرض العملي: تثبيت حزم أو تشغيل اختبارات طويلة في الخلفية بينما يواصل
الوكيل عمله، مع إمكانية قراءة المخرجات والانتظار أو الإيقاف.
"""

from __future__ import annotations

import json
import logging
import os
import re
import signal
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from app.project_workspace import (
    _existing_project,
    _limit_prefix,
    _sandbox_env,
    _validate_argv,
    _venv,
)

logger = logging.getLogger("bixo.processes")

#: جذر سجل العمليات.
PROCESS_ROOT = Path("/home/basil/BIXOHEROAI/data/processes")

#: أقصى عدد عمليات متزامنة؛ أكثر من ذلك يعني أن الوكيل لا يدير عمله.
MAX_CONCURRENT = 5

#: أقصى حجم لملف سجل العملية قبل أن يُقتطع طرفه.
MAX_LOG_BYTES = 1_000_000

#: أقصى مدة انتظار في `wait_process`.
MAX_WAIT_SECONDS = 600

#: حالات العملية.
STATUS_RUNNING = "running"
STATUS_EXITED = "exited"
STATUS_FAILED = "failed"
STATUS_KILLED = "killed"

STATUSES = (STATUS_RUNNING, STATUS_EXITED, STATUS_FAILED, STATUS_KILLED)


class ProcessRegistryError(RuntimeError):
    """خطأ متوقع في إدارة العمليات الخلفية."""


@dataclass
class ProcessRecord:
    """عملية خلفية واحدة مع حالة قابلة للاستعلام."""

    id: str
    name: str
    project: str
    argv: list[str]
    backend: str = "local"
    started_at: str = ""
    finished_at: str = ""
    pid: int = 0
    exit_code: int | None = None
    status: str = STATUS_RUNNING
    log_path: str = ""
    note: str = ""
    tags: list[str] = field(default_factory=list)
    #: الوكيل الذي بدأ العملية؛ وحده يملك صلاحية إيقافها.
    owner: str = "bixo"

    @property
    def alive(self) -> bool:
        return self.status == STATUS_RUNNING and _alive(self.pid)


def _now() -> str:
    return datetime.now(UTC).isoformat()


#: مقابض العمليات التي بدأتها هذه العملية، لقراءة رمز الخروج بدقة ومنع الزومبي.
_HANDLES: dict[str, subprocess.Popen] = {}


def _alive(pid: int) -> bool:
    """هل العملية ما زالت حيّة؟"""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # A zombie still answers kill(0) but is finished; do not report it as alive.
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        if stat.rsplit(")", 1)[-1].split()[0] == "Z":
            return False
    except (OSError, IndexError):
        pass
    return True


def _slug(value: str, fallback: str = "process") -> str:
    cleaned = re.sub(r"[^a-z0-9_-]+", "-", str(value or "").strip().casefold()).strip("-")
    return (cleaned or fallback)[:40]


def _ensure_root() -> None:
    PROCESS_ROOT.mkdir(parents=True, exist_ok=True)
    try:
        PROCESS_ROOT.chmod(0o700)
    except OSError:
        pass


def _record_path(process_id: str) -> Path:
    return PROCESS_ROOT / f"{process_id}.json"


def _log_path(process_id: str) -> Path:
    _ensure_root()
    return PROCESS_ROOT / f"{process_id}.log"


def _estop_enabled() -> bool:
    """هل الإيقاف الشامل مفعّل؟ الفشل في القراءة يعني المنع (fail closed)."""
    try:
        from app.control_plane import get_estop_state

        return bool(get_estop_state().get("enabled"))
    except Exception:  # noqa: BLE001 - لا يجوز أن تبدأ عملية عند الشك
        return True


def _audit(event: dict) -> None:
    try:
        _ensure_root()
        with (PROCESS_ROOT / "audit.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"at": _now(), **event}, ensure_ascii=False) + "\n")
    except OSError:
        logger.warning("process audit write failed", exc_info=False)


def _save(record: ProcessRecord) -> None:
    _ensure_root()
    path = _record_path(record.id)
    path.write_text(json.dumps(asdict(record), ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _load(process_id: str) -> ProcessRecord:
    path = _record_path(process_id)
    if not path.is_file():
        raise ProcessRegistryError(f"لا توجد عملية بالمعرّف «{process_id}».")
    data = json.loads(path.read_text(encoding="utf-8"))
    return ProcessRecord(**data)


def refresh(record: ProcessRecord) -> ProcessRecord:
    """يحدّث حالة العملية من الواقع: حيّة، أم انتهت، وبأي رمز خروج."""
    if record.status != STATUS_RUNNING:
        return record
    if record.pid <= 0:
        return record
    exit_code: int | None = None
    handle = _HANDLES.get(record.id)
    if handle is not None:
        # Exact: this process started it, so poll() reaps it and reports the code.
        # Liveness is never consulted here: a finished-but-unreaped child is a
        # zombie, and polling is the only correct way to settle it.
        exit_code = handle.poll()
        if exit_code is None:
            return record
    elif _alive(record.pid):
        return record
    record.finished_at = _now()
    if exit_code is None:
        # Started by an earlier service run: the code is gone, only the fact is known.
        record.status = STATUS_EXITED
    else:
        record.exit_code = exit_code
        record.status = STATUS_EXITED if exit_code == 0 else STATUS_FAILED
    _save(record)
    return record


def all_records() -> list[ProcessRecord]:
    """كل العمليات المسجَّلة، الأحدث أولًا، بعد تحديث حالتها."""
    if not PROCESS_ROOT.is_dir():
        return []
    records: list[ProcessRecord] = []
    for path in sorted(PROCESS_ROOT.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            records.append(refresh(ProcessRecord(**data)))
        except (OSError, ValueError, TypeError):
            continue
    records.sort(key=lambda item: item.started_at, reverse=True)
    return records


def running_records() -> list[ProcessRecord]:
    return [item for item in all_records() if item.status == STATUS_RUNNING and item.alive]


def start_background(
    project: str,
    command: str,
    name: str = "",
    note: str = "",
    owner: str = "bixo",
) -> ProcessRecord:
    """يشغّل أمرًا مسموحًا في الخلفية داخل صندوق المشروع ويعيد سجلّه.

    الأمان: نفس قائمة `project_workspace` المسموح بها، نفس بيئة الصندوق، نفس
    سقف الموارد (prlimit)، وبيانات الاعتماد لا تُمرَّر.
    """
    if _estop_enabled():
        raise ProcessRegistryError("الإيقاف الشامل مفعّل؛ لا تبدأ عمليات خلفية جديدة.")
    root = _existing_project(project)
    import shlex

    argv = _validate_argv(shlex.split(command), root)
    active = running_records()
    if len(active) >= MAX_CONCURRENT:
        raise ProcessRegistryError(
            f"الحد الأقصى {MAX_CONCURRENT} عمليات متزامنة؛ أوقف واحدة أولًا."
        )
    slug = _slug(name or Path(argv[0]).name)
    if any(item.name == slug and item.project == root.name for item in active):
        raise ProcessRegistryError("اسم العملية مستخدم بالفعل وهي تعمل الآن.")
    process_id = uuid.uuid4().hex[:12]
    log = _log_path(process_id)
    venv = _venv(root)
    env = _sandbox_env(root, venv)
    env["PYTHONUNBUFFERED"] = "1"
    record = ProcessRecord(
        id=process_id,
        name=slug,
        project=root.name,
        argv=list(argv),
        started_at=_now(),
        log_path=str(log),
        note=str(note or "")[:500],
        owner=str(owner or "bixo")[:40],
    )
    try:
        with log.open("wb") as handle:
            process = subprocess.Popen(
                [*_limit_prefix(1800, argv), *argv],
                cwd=str(root),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
    except FileNotFoundError as exc:
        raise ProcessRegistryError(f"الأمر غير موجود: {argv[0]}") from exc
    record.pid = process.pid
    _HANDLES[process_id] = process
    _save(record)
    _audit({"event": "start", "id": process_id, "project": root.name, "argv": argv,
            "pid": process.pid, "owner": record.owner})
    return record


def read_output(process_id: str, lines: int = 60) -> str:
    """يقرأ آخر أسطر من سجل العملية (سقف 400 سطر)."""
    record = refresh(_load(process_id))
    if not 1 <= int(lines) <= 400:
        raise ProcessRegistryError("عدد الأسطر بين 1 و400.")
    path = Path(record.log_path)
    if not path.is_file():
        return "(لا يوجد سجل بعد)"
    text = path.read_text(encoding="utf-8", errors="replace")
    if len(text) > MAX_LOG_BYTES:
        text = text[-MAX_LOG_BYTES:]
    return "\n".join(text.splitlines()[-int(lines):]) or "(لا مخرجات بعد)"


def wait_process(process_id: str, timeout: int = 60) -> ProcessRecord:
    """ينتظر انتهاء العملية حتى المهلة ثم يعيد حالتها."""
    limit = max(1, min(int(timeout), MAX_WAIT_SECONDS))
    deadline = time.monotonic() + limit
    record = refresh(_load(process_id))
    while record.status == STATUS_RUNNING and time.monotonic() < deadline:
        time.sleep(0.1)
        record = refresh(_load(process_id))
    return record


def terminate(process_id: str, force: bool = False) -> ProcessRecord:
    """يوقف العملية (SIGTERM ثم SIGKILL عند الحاجة). الإيقاف لا يحذف السجل."""
    record = refresh(_load(process_id))
    if record.status != STATUS_RUNNING:
        return record
    if record.pid > 0 and record.alive:
        try:
            os.killpg(record.pid, signal.SIGKILL if force else signal.SIGTERM)
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and record.alive:
            time.sleep(0.1)
        if record.alive:
            try:
                os.killpg(record.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    handle = _HANDLES.get(record.id)
    if handle is not None:
        try:
            handle.poll()
        except Exception:  # noqa: BLE001
            pass
    record.status = STATUS_KILLED
    record.finished_at = _now()
    _save(record)
    _audit({"event": "terminate", "id": record.id, "force": bool(force)})
    return record


def terminate_scoped(process_id: str, requester: str, force: bool = False) -> ProcessRecord:
    """يوقف عملية **بدأها نفس الوكيل الطالب** فقط.

    حدود التحكم: لا إيقاف بالـpid، ولا عملية بدأها وكيل آخر، ولا عملية خارج
    سجل العمليات. الطلب المرفوض لا يغيّر شيئًا ويُسجَّل في التدقيق.
    """
    record = refresh(_load(process_id))
    owner = str(record.owner or "bixo")
    asker = str(requester or "").strip().lower()
    if owner != asker:
        _audit({"event": "terminate_denied", "id": record.id, "owner": owner, "requester": asker})
        raise ProcessRegistryError(f"العملية {record.id} مملوكة لـ{owner}؛ لا يوقفها {asker}.")
    return terminate(process_id, force=force)


def kill_all(reason: str = "") -> int:
    """يوقف كل العمليات الجارية. يُستخدم مع الإيقاف الشامل."""
    stopped = 0
    for record in running_records():
        terminate(record.id, force=True)
        stopped += 1
    if stopped:
        _audit({"event": "kill_all", "count": stopped, "reason": str(reason or "")[:200]})
    return stopped


def summary() -> dict:
    """ملخص السجل: العدد لكل حالة، والجاري الآن."""
    records = all_records()
    counts = {status: 0 for status in STATUSES}
    for record in records:
        counts[record.status] = counts.get(record.status, 0) + 1
    return {
        "total": len(records),
        "by_status": counts,
        "running": [
            {
                "id": item.id,
                "name": item.name,
                "project": item.project,
                "pid": item.pid,
                "started_at": item.started_at,
            }
            for item in records
            if item.status == STATUS_RUNNING and item.alive
        ],
        "max_concurrent": MAX_CONCURRENT,
    }


def render(record: ProcessRecord, lines: int = 12) -> str:
    """عرض عربي مختصر لعملية واحدة مع طرف سجلها."""
    labels = {
        STATUS_RUNNING: "تعمل",
        STATUS_EXITED: "انتهت بنجاح",
        STATUS_FAILED: "فشلت",
        STATUS_KILLED: "أُوقفت",
    }
    head = (
        f"العملية {record.name} ({record.id})\n"
        f"الحالة: {labels.get(record.status, record.status)}"
        + (f" | رمز الخروج: {record.exit_code}" if record.exit_code is not None else "")
        + f"\nالمشروع: {record.project} | pid: {record.pid or '-'}\n"
        f"الأمر: {' '.join(record.argv)}"
    )
    return head + "\n\nآخر المخرجات:\n" + read_output(record.id, lines=lines)
