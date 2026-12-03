"""واجهة موحدة لمزوّدي التنفيذ (Execution Backends).

Remote Execution في Hermes ينفّذ الأمر على جهاز بعيد. في BIXO كل تنفيذ يمر
من `project_workspace` داخل صندوق رمل محلي. هذه الوحدة تفصل "أين يُنفَّذ"
عن "ما الأمر" حتى تُضاف SSH أو Modal لاحقًا بلا تغيير في الوكلاء أو في
توقيع الأدوات.

المبادئ:
- الواجهة واحدة: `ExecutionRequest` داخل، `ExecutionResult` خارج.
- الوكلاء لا يتغيرون: اختيار المزوّد يتم بالمعطى الاختياري `backend`.
- الافتراضي محلي. كل مزوّد بعيد يبقى معطّلًا حتى يُسمح به صراحةً
  (قائمة مضيفين مسموح بها) فلا يفتح بابًا جديدًا بصمت.
"""

from __future__ import annotations

import logging
import os
import shutil
import signal
import subprocess
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

#: اسم المزوّد الافتراضي: التنفيذ المحلي داخل صندوق المشروع.
DEFAULT_BACKEND = "local"

#: الحد الأعلى لوقت التنفيذ بالدقائق لكل مزوّد.
MAX_TIMEOUT_SECONDS = 1800


class ExecutionBackendUnavailable(RuntimeError):
    """المزوّد المطلوب غير متاح (غير مسجّل، أو معطّل، أو غير مثبَّت)."""


@dataclass(frozen=True)
class ExecutionRequest:
    """طلب تنفيذ: argv فقط، بلا shell."""

    argv: list[str]
    cwd: Path | None = None
    env: dict[str, str] | None = None
    timeout: int = 120
    input_text: str | None = None
    host: str = ""

    def validated(self) -> "ExecutionRequest":
        if not self.argv:
            raise ValueError("أمر التنفيذ فارغ.")
        timeout = int(self.timeout)
        if timeout < 1 or timeout > MAX_TIMEOUT_SECONDS:
            raise ValueError(f"مدة التنفيذ بين 1 و{MAX_TIMEOUT_SECONDS} ثانية.")
        return ExecutionRequest(
            argv=list(self.argv),
            cwd=self.cwd,
            env=dict(self.env) if self.env else None,
            timeout=timeout,
            input_text=self.input_text,
            host=self.host,
        )


@dataclass(frozen=True)
class ExecutionResult:
    """نتيجة تنفيذ موحّدة لكل المزوّدين."""

    exit_code: int
    output: str
    duration_ms: int
    backend: str
    timed_out: bool = False
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and self.error is None

    def summary(self, max_chars: int = 20000) -> str:
        """نص جاهز للعرض أمام الوكيل."""
        head = f"[backend={self.backend} exit={self.exit_code}"
        if self.timed_out:
            head += " timeout=yes"
        if self.error:
            head += f" error={self.error}"
        head += "]"
        body = self.output or "(بدون مخرجات)"
        if len(body) > max_chars:
            body = body[: max_chars // 2] + "\n...[تم الاختصار]...\n" + body[-max_chars // 2 :]
        return f"{head}\n{body}"


class ExecutionBackend(ABC):
    """مزوّد تنفيذ. الإضافة = subclass + register، بلا لمس الوكلاء."""

    name: str = "unnamed"

    @abstractmethod
    def available(self) -> bool:
        """هل المزوّد جاهز للاستخدام الآن؟"""

    @abstractmethod
    def run(self, request: ExecutionRequest) -> ExecutionResult:
        """ينفّذ الطلب ويعيد نتيجة موحّدة."""

    def describe(self) -> dict[str, object]:
        return {"name": self.name, "available": self.available()}


def _limit_prefix(timeout: int, argv: list[str]) -> list[str]:
    """سقف موارد النظام (prlimit) إن توفر."""
    prlimit = shutil.which("prlimit")
    if not prlimit:
        return []
    binary = Path(argv[0]).name if argv else ""
    limits = [f"--cpu={timeout + 15}", "--fsize=268435456"]
    if binary not in {"node", "npm", "npx"}:
        # RLIMIT_NPROC يحسب كل جلسة سطح المكتب، فيكسر إنشاء الخيوط بدل أن
        # يعزل شيئًا؛ لذلك نحدّ الذاكرة فقط.
        limits.insert(0, "--as=3221225472")
    return [prlimit, *limits, "--"]


class LocalProcessBackend(ExecutionBackend):
    """تنفيذ محلي: عملية فرعية بمجموعة عمليات مستقلة وسقف موارد."""

    name = DEFAULT_BACKEND

    def available(self) -> bool:
        return True

    def run(self, request: ExecutionRequest) -> ExecutionResult:
        request = request.validated()
        started = time.monotonic()
        argv = [*_limit_prefix(request.timeout, request.argv), *request.argv]
        process = subprocess.Popen(
            argv,
            cwd=str(request.cwd) if request.cwd else None,
            env=dict(request.env) if request.env else None,
            stdin=subprocess.PIPE if request.input_text is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        timed_out = False
        try:
            output, _ = process.communicate(input=request.input_text, timeout=request.timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            output, _ = process.communicate()
            output = (output or "") + f"\n[انتهت المهلة {request.timeout}s وتم إيقاف العملية]"
        duration_ms = int((time.monotonic() - started) * 1000)
        exit_code = -9 if timed_out else process.returncode
        return ExecutionResult(
            exit_code=exit_code,
            output=output or "",
            duration_ms=duration_ms,
            backend=self.name,
            timed_out=timed_out,
        )


class DryRunBackend(ExecutionBackend):
    """مزوّد معاينة: لا ينفّذ شيئًا، يعرض ما كان سيُنفَّذ."""

    name = "dry-run"

    def available(self) -> bool:
        return True

    def run(self, request: ExecutionRequest) -> ExecutionResult:
        request = request.validated()
        cwd = f" (في {request.cwd})" if request.cwd else ""
        return ExecutionResult(
            exit_code=0,
            output=f"$ {' '.join(request.argv)}{cwd}\n[معاينة: لم يُنفَّذ شيء]",
            duration_ms=0,
            backend=self.name,
        )


class SshBackend(ExecutionBackend):
    """تنفيذ على مضيف بعيد عبر ssh.

    معطّل افتراضيًا: لا يعمل إلا إذا كانت قائمة المضيفين المسموح بها غير
    فارغة. الأمر يُمرَّر كـ argv بعد `--` بلا shell، و`BatchMode=yes` يمنع
    أي تفاعل، فلا تُطلب كلمة مرور ولا تُفتح جلسة تفاعلية.
    """

    name = "ssh"

    def __init__(self, hosts: tuple[str, ...] = (), user: str = "") -> None:
        self.hosts = tuple(h.strip() for h in hosts if h and h.strip())
        self.user = user.strip()

    def available(self) -> bool:
        return bool(self.hosts) and shutil.which("ssh") is not None

    def _resolve_host(self, host: str) -> str:
        target = (host or "").strip()
        if not target:
            raise ExecutionBackendUnavailable("لم يُحدَّد المضيف البعيد.")
        if target not in self.hosts:
            raise ExecutionBackendUnavailable(
                f"المضيف '{target}' ليس في قائمة المضيفين المسموح بها."
            )
        if self.user:
            return f"{self.user}@{target}"
        return target

    def run(self, request: ExecutionRequest) -> ExecutionResult:
        request = request.validated()
        if not self.hosts:
            raise ExecutionBackendUnavailable(
                "تنفيذ SSH معطّل: قائمة المضيفين المسموح بها فارغة."
            )
        host = self._resolve_host(request.host)
        started = time.monotonic()
        argv = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=accept-new",
            host,
            "--",
            *request.argv,
        ]
        try:
            completed = subprocess.run(
                argv,
                cwd=str(request.cwd) if request.cwd else None,
                env=None,
                input=request.input_text,
                capture_output=True,
                text=True,
                timeout=request.timeout,
            )
            output = (completed.stdout or "") + (completed.stderr or "")
            exit_code = completed.returncode
            timed_out = False
        except subprocess.TimeoutExpired as exc:
            output = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
            output += f"\n[انتهت المهلة {request.timeout}s على المضيف {host}]"
            exit_code = -9
            timed_out = True
        except FileNotFoundError:
            return ExecutionResult(
                exit_code=-1,
                output="",
                duration_ms=int((time.monotonic() - started) * 1000),
                backend=self.name,
                error="ssh غير مثبّت.",
            )
        duration_ms = int((time.monotonic() - started) * 1000)
        return ExecutionResult(
            exit_code=exit_code,
            output=output,
            duration_ms=duration_ms,
            backend=self.name,
            timed_out=timed_out,
        )


class ExecutionBackendRegistry:
    """سجل المزوّدين: الاسم → مزوّد. إضافة مزوّد لا تمسّ الوكلاء."""

    def __init__(self) -> None:
        self._backends: dict[str, ExecutionBackend] = {}

    def register(self, backend: ExecutionBackend) -> None:
        self._backends[backend.name] = backend

    def get(self, name: str | None = None) -> ExecutionBackend:
        """يعيد المزوّد المطلوب، أو الافتراضي، أو يرفع خطأ واضحًا."""
        key = (name or DEFAULT_BACKEND).strip().lower()
        if key not in self._backends:
            raise ExecutionBackendUnavailable(
                f"مزوّد التنفيذ '{key}' غير مسجّل. المتاح: {', '.join(sorted(self._backends))}"
            )
        backend = self._backends[key]
        if not backend.available():
            raise ExecutionBackendUnavailable(
                f"مزوّد التنفيذ '{key}' غير متاح حاليًا."
            )
        return backend

    def available_names(self) -> list[str]:
        return sorted(name for name, backend in self._backends.items() if backend.available())

    def describe(self) -> list[dict[str, object]]:
        return [backend.describe() for _, backend in sorted(self._backends.items())]


_registry: ExecutionBackendRegistry | None = None


def build_registry(ssh_hosts: tuple[str, ...] = (), ssh_user: str = "") -> ExecutionBackendRegistry:
    """يبني سجلًا جديدًا: محلي + معاينة + SSH معطّل افتراضيًا."""
    registry = ExecutionBackendRegistry()
    registry.register(LocalProcessBackend())
    registry.register(DryRunBackend())
    registry.register(SshBackend(ssh_hosts, ssh_user))
    return registry


def _settings_backends() -> tuple[tuple[str, ...], str]:
    """يقرأ قائمة المضيفين المسموح بها من الإعدادات (فارغة = التنفيذ البعيد معطّل)."""
    try:
        from app.config import get_settings

        settings = get_settings()
    except Exception:  # noqa: BLE001 - غياب الإعدادات لا يجب أن يمنع التنفيذ المحلي
        return (), ""
    hosts = tuple(h.strip() for h in str(settings.execution_ssh_hosts or "").split(",") if h.strip())
    return hosts, str(settings.execution_ssh_user or "").strip()


def get_registry() -> ExecutionBackendRegistry:
    """السجل العام. يُبنى مرة واحدة من إعدادات BASILLIO."""
    global _registry
    if _registry is None:
        hosts, user = _settings_backends()
        _registry = build_registry(hosts, user)
    return _registry


def reset_registry() -> None:
    """يعيد بناء السجل (للاختبارات والإعدادات الجديدة)."""
    global _registry
    _registry = None
