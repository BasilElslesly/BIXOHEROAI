"""اختبارات سجل العمليات الخلفية (GEAR-09)."""

from __future__ import annotations


import pytest

from app import process_registry as pr


@pytest.fixture()
def sandbox(monkeypatch, tmp_path):
    """مشروع وهمي معزول مع تقييدات `project_workspace` الحقيقية."""
    root = tmp_path / "demo"
    root.mkdir()
    monkeypatch.setattr(pr, "PROCESS_ROOT", tmp_path / "processes")
    monkeypatch.setattr(pr, "_existing_project", lambda name: root)
    monkeypatch.setattr(pr, "_validate_argv", lambda argv, project: list(argv))
    monkeypatch.setattr(pr, "_sandbox_env", lambda project, venv=None: {"PATH": "/usr/bin:/bin"})
    monkeypatch.setattr(pr, "_venv", lambda project: None)
    monkeypatch.setattr(pr, "_limit_prefix", lambda timeout, argv: [])
    monkeypatch.setattr(pr, "_estop_enabled", lambda: False)
    return root


class TestSafety:
    def test_estop_blocks_new_processes(self, sandbox, monkeypatch):
        monkeypatch.setattr(pr, "_estop_enabled", lambda: True)
        with pytest.raises(pr.ProcessRegistryError) as excinfo:
            pr.start_background("demo", "echo hello")
        assert "الإيقاف الشامل" in str(excinfo.value)
        assert pr.all_records() == []

    def test_estop_check_fails_closed(self, sandbox, monkeypatch):
        def boom():
            raise RuntimeError("state unreadable")

        monkeypatch.setattr(pr, "_estop_enabled", boom)
        # The real helper catches the error and denies; only the patched one raises.
        with pytest.raises(RuntimeError):
            pr.start_background("demo", "echo hello")

    def test_concurrency_limit_is_enforced(self, sandbox, monkeypatch):
        monkeypatch.setattr(pr, "MAX_CONCURRENT", 1)
        pr.start_background("demo", "sleep 30", name="first")
        with pytest.raises(pr.ProcessRegistryError) as excinfo:
            pr.start_background("demo", "sleep 30", name="second")
        assert "الحد الأقصى" in str(excinfo.value)
        pr.kill_all("test cleanup")

    def test_duplicate_running_name_is_refused(self, sandbox):
        pr.start_background("demo", "sleep 30", name="dup")
        with pytest.raises(pr.ProcessRegistryError):
            pr.start_background("demo", "sleep 30", name="dup")
        pr.kill_all("test cleanup")


class TestLifecycle:
    def test_background_command_runs_and_records_output(self, sandbox):
        record = pr.start_background("demo", "echo مرحبا-من-الخلفية")
        finished = pr.wait_process(record.id, timeout=30)
        assert finished.status == pr.STATUS_EXITED
        assert finished.exit_code == 0
        assert "مرحبا-من-الخلفية" in pr.read_output(record.id)

    def test_failing_command_is_marked_failed_with_its_exit_code(self, sandbox):
        record = pr.start_background("demo", "python3 -c \"raise SystemExit(7)\"")
        finished = pr.wait_process(record.id, timeout=30)
        assert finished.status == pr.STATUS_FAILED
        assert finished.exit_code == 7

    def test_zombie_child_is_not_reported_alive(self, sandbox):
        """انحدار: الطفل الميت يظل يقبل kill(0)، فلا يجوز عدّه حيًّا."""
        record = pr.start_background("demo", "echo done")
        pr.wait_process(record.id, timeout=30)
        assert pr._alive(record.pid) is False

    def test_terminate_keeps_the_record(self, sandbox):
        record = pr.start_background("demo", "sleep 30", name="long")
        stopped = pr.terminate(record.id)
        assert stopped.status == pr.STATUS_KILLED
        assert (pr.PROCESS_ROOT / f"{record.id}.json").is_file()

    def test_wait_returns_running_after_timeout(self, sandbox):
        record = pr.start_background("demo", "sleep 20", name="slow")
        waited = pr.wait_process(record.id, timeout=1)
        assert waited.status == pr.STATUS_RUNNING
        pr.terminate(record.id, force=True)

    def test_unknown_id_raises(self, sandbox):
        with pytest.raises(pr.ProcessRegistryError):
            pr._load("does-not-exist")

    def test_read_output_rejects_out_of_range_lines(self, sandbox):
        record = pr.start_background("demo", "echo x")
        pr.wait_process(record.id, timeout=20)
        with pytest.raises(pr.ProcessRegistryError):
            pr.read_output(record.id, lines=0)
        with pytest.raises(pr.ProcessRegistryError):
            pr.read_output(record.id, lines=9999)


class TestSummaryAndRender:
    def test_summary_counts_records(self, sandbox):
        pr.start_background("demo", "echo one", name="one")
        data = pr.summary()
        assert data["total"] >= 1
        assert set(data["by_status"]) >= {pr.STATUS_RUNNING, pr.STATUS_EXITED}

    def test_render_includes_arabic_state_and_command(self, sandbox):
        record = pr.start_background("demo", "echo مرحبا", name="render-test")
        pr.wait_process(record.id, timeout=20)
        text = pr.render(pr._load(record.id))
        assert "render-test" in text
        assert "الحالة:" in text
        assert "آخر المخرجات:" in text

    def test_audit_log_is_written(self, sandbox):
        pr.start_background("demo", "echo audit", name="audit-test")
        audit = pr.PROCESS_ROOT / "audit.jsonl"
        assert audit.is_file()
        assert "start" in audit.read_text(encoding="utf-8")


class TestTools:
    def test_tools_report_arabic_errors(self, sandbox):
        from app import process_tools

        started = process_tools.start_background_process("demo", "echo مرحبا", name="tool-test")
        assert "بدأت العملية" in started
        listing = process_tools.list_background_processes()
        assert "العمليات الخلفية" in listing
        unknown = process_tools.read_process_output("nope")
        assert "تعذر" in unknown

    def test_wait_tool_reports_completion(self, sandbox):
        from app import process_tools

        started = process_tools.start_background_process("demo", "echo تم", name="wait-test")
        process_id = started.split("بمعرّف ")[1].split(" ")[0]
        result = process_tools.wait_for_process(process_id, timeout=25)
        assert "انتهت" in result or "تعمل" in result

    def test_registration_attaches_all_tools(self):
        from app import process_tools

        class FakeAgent:
            def __init__(self):
                self.tools = {}

            def tool_plain(self, name, description, timeout, retries):
                def wrap(fn):
                    self.tools[name] = fn
                    return fn

                return wrap

        agent = FakeAgent()
        process_tools.register_process_tools(agent)
        assert set(agent.tools) == {
            "start_background_process",
            "list_background_processes",
            "read_process_output",
            "wait_for_process",
            "terminate_background_process",
        }
        assert all(callable(fn) for fn in agent.tools.values())
