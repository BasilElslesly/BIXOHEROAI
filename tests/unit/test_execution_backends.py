"""اختبارات واجهة مزوّدي التنفيذ الموحّدة.

الهدف إثبات أن إضافة مزوّد جديد (SSH / Modal لاحقًا) لا تحتاج تغييرًا في
الوكلاء ولا في توقيع الأدوات.
"""

from __future__ import annotations

import subprocess

import pytest

from app.execution_backends import (
    ExecutionBackend,
    ExecutionBackendUnavailable,
    ExecutionRequest,
    LocalProcessBackend,
    DryRunBackend,
    SshBackend,
    build_registry,
)


class TestLocalBackend:
    def test_runs_command_and_returns_output(self):
        result = LocalProcessBackend().run(ExecutionRequest(argv=["echo", "bixo"], timeout=15))
        assert result.exit_code == 0
        assert "bixo" in result.output
        assert result.ok is True
        assert result.backend == "local"

    def test_failing_command_reports_exit_code(self):
        result = LocalProcessBackend().run(
            ExecutionRequest(argv=["python3", "-c", "raise SystemExit(3)"], timeout=15)
        )
        assert result.exit_code == 3
        assert result.ok is False

    def test_timeout_is_flagged_and_process_is_killed(self):
        result = LocalProcessBackend().run(
            ExecutionRequest(argv=["python3", "-c", "import time; time.sleep(30)"], timeout=1)
        )
        assert result.timed_out is True
        assert result.exit_code == -9
        assert result.ok is False

    def test_empty_argv_is_rejected(self):
        with pytest.raises(ValueError):
            LocalProcessBackend().run(ExecutionRequest(argv=[], timeout=5))

    def test_timeout_out_of_range_is_rejected(self):
        with pytest.raises(ValueError):
            LocalProcessBackend().run(ExecutionRequest(argv=["echo"], timeout=0))
        with pytest.raises(ValueError):
            LocalProcessBackend().run(ExecutionRequest(argv=["echo"], timeout=100000))

    def test_summary_keeps_head_and_tail(self):
        result = LocalProcessBackend().run(
            ExecutionRequest(argv=["python3", "-c", "print('A'*200)"], timeout=15)
        )
        summary = result.summary(max_chars=100)
        assert "backend=local" in summary
        assert "تم الاختصار" in summary


class TestDryRunBackend:
    def test_dry_run_never_executes(self, tmp_path):
        marker = tmp_path / "marker"
        result = DryRunBackend().run(
            ExecutionRequest(argv=["touch", str(marker)], timeout=5)
        )
        assert not marker.exists()
        assert result.exit_code == 0
        assert "معاينة" in result.output


class TestRegistry:
    def test_default_backend_is_registered(self):
        registry = build_registry()
        assert registry.get(None).name == "local"
        assert registry.get().name == "local"

    def test_unknown_backend_raises_with_available_names(self):
        registry = build_registry()
        with pytest.raises(ExecutionBackendUnavailable) as excinfo:
            registry.get("modal")
        assert "modal" in str(excinfo.value)
        assert "local" in str(excinfo.value)

    def test_new_backend_is_added_without_touching_agents(self):
        class MarkerBackend(ExecutionBackend):
            name = "marker"

            def available(self) -> bool:
                return True

            def run(self, request):
                return super().run(request) if False else _marker_result(self.name)

        def _marker_result(name):
            from app.execution_backends import ExecutionResult

            return ExecutionResult(exit_code=0, output="marker", duration_ms=0, backend=name)

        registry = build_registry()
        registry.register(MarkerBackend())
        assert "marker" in registry.available_names()
        assert registry.get("marker").name == "marker"

    def test_describe_lists_backends(self):
        described = build_registry().describe()
        names = {item["name"] for item in described}
        assert {"local", "dry-run", "ssh"} <= names


class TestSshBackend:
    def test_ssh_is_unavailable_without_allowed_hosts(self):
        backend = SshBackend(())
        if backend.available():
            pytest.skip("ssh مثبّت على الجهاز")
        with pytest.raises(ExecutionBackendUnavailable):
            backend.run(ExecutionRequest(argv=["ls"], timeout=5, host="example"))

    def test_host_outside_allowlist_is_refused(self):
        backend = SshBackend(("allowed-host",))
        with pytest.raises(ExecutionBackendUnavailable):
            backend.run(ExecutionRequest(argv=["ls"], timeout=5, host="other-host"))

    def test_allowed_host_builds_non_interactive_command(self, monkeypatch):
        captured: dict = {}

        class Completed:
            returncode = 0
            stdout = "ok"
            stderr = ""

        def fake_run(argv, **kwargs):
            captured["argv"] = argv
            captured["kwargs"] = kwargs
            return Completed()

        monkeypatch.setattr(subprocess, "run", fake_run)
        backend = SshBackend(("build-box",))
        result = backend.run(ExecutionRequest(argv=["pytest", "-q"], timeout=20, host="build-box"))
        assert result.exit_code == 0
        assert captured["argv"][:2] == ["ssh", "-o"]
        assert "BatchMode=yes" in captured["argv"]
        assert captured["argv"][-3:] == ["--", "pytest", "-q"]

    def test_ssh_never_uses_a_shell(self, monkeypatch):
        captured: dict = {}

        class Completed:
            returncode = 0
            stdout = ""
            stderr = ""

        def fake_run(argv, **kwargs):
            captured["argv"] = argv
            captured["kwargs"] = kwargs
            return Completed()

        monkeypatch.setattr(subprocess, "run", fake_run)
        backend = SshBackend(("build-box",))
        backend.run(ExecutionRequest(argv=["echo", "a; rm -rf /"], timeout=20, host="build-box"))
        assert "shell=True" not in captured["kwargs"]
        assert captured["argv"][-2:] == ["echo", "a; rm -rf /"]


class TestProjectWorkspaceIntegration:
    def test_run_project_command_uses_the_registry(self, monkeypatch, tmp_path):
        from app import project_workspace

        monkeypatch.setattr(project_workspace, "_existing_project", lambda name: tmp_path)
        monkeypatch.setattr(project_workspace, "_sandbox_env", lambda root, venv=None: {"PATH": "/bin"})
        monkeypatch.setattr(project_workspace, "_venv", lambda root: None)
        monkeypatch.setattr(
            project_workspace,
            "_validate_argv",
            lambda argv, root: argv,
        )
        result = project_workspace.run_project_command("demo", "echo hello", backend="dry-run")
        assert "معاينة" in result
        assert "hello" in result

    def test_local_backend_still_runs_the_command(self, monkeypatch, tmp_path):
        from app import project_workspace

        monkeypatch.setattr(project_workspace, "_existing_project", lambda name: tmp_path)
        monkeypatch.setattr(project_workspace, "_sandbox_env", lambda root, venv=None: {"PATH": "/bin"})
        monkeypatch.setattr(project_workspace, "_venv", lambda root: None)
        monkeypatch.setattr(project_workspace, "_validate_argv", lambda argv, root: argv)
        result = project_workspace.run_project_command("demo", "echo hello")
        assert "exit=0" in result
        assert "hello" in result
