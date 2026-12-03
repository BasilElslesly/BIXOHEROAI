"""اختبارات وحدة مجدول BIXO: منطق cron والقواعد الخالصة وطبقة الحالة بقاعدة بيانات وهمية.

لا تُستخدم هنا قاعدة بيانات حقيقية ولا شبكة: تُستبدل psycopg بمزدوج وهمي يجمع الاستعلامات
ويعيد صفوفًا محدَّدة مسبقًا.
"""

from __future__ import annotations

import pathlib

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "core" / "agent-orchestrator") not in sys.path:
    sys.path.insert(0, str(ROOT / "core" / "agent-orchestrator"))

from app import scheduler  # noqa: E402
from app.scheduler import (  # noqa: E402
    JOB_STATUS_ACTIVE,
    JOB_STATUS_CANCELLED,
    CronSpec,
    JobDefinition,
    compute_backoff,
    is_due,
    next_run,
    parse_cron,
)

CAIRO = "Africa/Cairo"
NEW_YORK = "America/New_York"


# --------------------------------------------------------------------------------------
# أدوات اختبار: قاعدة بيانات وهمية
# --------------------------------------------------------------------------------------


class FakeCursor:
    """مؤشر وهمي يجمع الاستعلامات ويعيد صفوفًا جاهزة."""

    def __init__(self, db: "FakeDatabase") -> None:
        self.db = db
        self.rows: list[tuple] = []

    async def execute(self, query, params=None):
        self.db.queries.append((" ".join(str(query).split()), params))
        self.rows = self.db.result_for(self.db.queries[-1][0], params)
        self.db.rowcount = len(self.rows)
        return None

    async def fetchone(self):
        return self.rows[0] if self.rows else None

    async def fetchall(self):
        return list(self.rows)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class FakeConnection:
    """اتصال وهمي يحقّق واجهة psycopg المطلوبة فقط."""

    def __init__(self, db: "FakeDatabase") -> None:
        self.db = db

    def cursor(self):
        return FakeCursor(self.db)

    async def execute(self, query, params=None):
        self.db.queries.append((" ".join(str(query).split()), params))
        self.db.rowcount = 0
        return None

    async def commit(self):
        self.db.commits += 1
        return None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class FakeDatabase:
    """قاعدة بيانات وهمية: تحدّد الصفوف المُعادة حسب نص الاستعلام."""

    def __init__(self) -> None:
        self.queries: list[tuple[str, object]] = []
        self.commits = 0
        self.rowcount = 0
        self.select_rows: list[tuple] = []
        self.insert_rows: list[tuple] = []

    def result_for(self, query: str, params):
        head = query.upper()
        if head.startswith("SELECT") or head.startswith("UPDATE"):
            return list(self.select_rows)
        if "INSERT INTO bixo_scheduled_jobs" in query:
            return list(self.insert_rows)
        return []

    async def connect(self, *args, **kwargs):
        return FakeConnection(self)


def _install_fake_db(monkeypatch, db: FakeDatabase) -> None:
    """يربط قاعدة البيانات الوهمية مكان psycopg.AsyncConnection."""

    class FakeAsyncConnection:
        @staticmethod
        async def connect(*args, **kwargs):
            return FakeConnection(db)

    monkeypatch.setattr(scheduler.psycopg, "AsyncConnection", FakeAsyncConnection)


def _job_row(job_id: str = "job-1", **overrides):
    """يبني صفًا بترتيب أعمدة الجدول كما هو معرَّف في scheduler.JOB_COLUMNS."""
    data = {
        "id": job_id,
        "name": "تقرير يومي",
        "prompt": "اكتب التقرير اليومي",
        "schedule": "0 7 * * *",
        "timezone": CAIRO,
        "enabled": True,
        "status": JOB_STATUS_ACTIVE,
        "agent_id": "sira",
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "last_run_at": None,
        "next_run_at": datetime(2026, 1, 2, 7, 0, tzinfo=UTC),
        "last_status": "",
        "consecutive_failures": 0,
    }
    data.update(overrides)
    return tuple(data[column] for column in scheduler.JOB_COLUMNS)


# --------------------------------------------------------------------------------------
# تحليل cron
# --------------------------------------------------------------------------------------


class TestParseCron:
    def test_every_five_minutes(self):
        spec = parse_cron("*/5 * * * *")
        assert spec.minutes == frozenset({0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55})
        assert spec.hours == frozenset(range(24))
        assert spec.days == frozenset(range(1, 32))
        assert spec.months == frozenset(range(1, 13))
        assert spec.weekdays == frozenset(range(7))

    def test_daily_alias_expands_to_midnight(self):
        spec = parse_cron("@daily")
        assert spec.hours == frozenset({0})
        assert spec.minutes == frozenset({0})

    def test_known_aliases(self):
        assert parse_cron("@hourly").hours == frozenset(range(24))
        assert parse_cron("@weekly").weekdays == frozenset({0})
        assert parse_cron("@monthly").days == frozenset({1})
        assert parse_cron("@yearly").months == frozenset({1})

    def test_lists_ranges_and_steps(self):
        spec = parse_cron("0,30 9-17/4 1,15 */3 *")
        assert spec.minutes == frozenset({0, 30})
        assert spec.hours == frozenset({9, 13, 17})
        assert spec.days == frozenset({1, 15})
        assert spec.months == frozenset({1, 4, 7, 10})

    def test_month_and_weekday_names(self):
        spec = parse_cron("0 0 * mar sun")
        assert spec.months == frozenset({3})
        assert spec.weekdays == frozenset({0})

    def test_sunday_seven_is_normalized_to_zero(self):
        assert parse_cron("0 0 * * 7").weekdays == frozenset({0})

    def test_too_few_fields_raises_arabic_error(self):
        with pytest.raises(ValueError) as exc:
            parse_cron("0 7 * *")
        assert "خمسة" in str(exc.value)

    def test_invalid_value_raises_arabic_error(self):
        with pytest.raises(ValueError) as exc:
            parse_cron("0 25 * * *")
        assert "الساعة" in str(exc.value)

    def test_invalid_step_raises(self):
        with pytest.raises(ValueError):
            parse_cron("*/0 * * * *")

    def test_empty_expression_raises(self):
        with pytest.raises(ValueError):
            parse_cron("   ")

    def test_non_numeric_token_raises(self):
        with pytest.raises(ValueError) as exc:
            parse_cron("abc * * * *")
        assert "الدقيقة" in str(exc.value)


# --------------------------------------------------------------------------------------
# حساب الموعد التالي
# --------------------------------------------------------------------------------------


class TestNextRun:
    def test_next_run_every_five_minutes(self):
        spec = parse_cron("*/5 * * * *")
        after = datetime(2026, 1, 1, 10, 2, 30, tzinfo=UTC)
        result = next_run(spec, after, CAIRO)
        assert result.astimezone(UTC) == datetime(2026, 1, 1, 10, 5, tzinfo=UTC)

    def test_daily_at_three_am_cairo(self):
        spec = parse_cron("0 3 * * *")
        after = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
        result = next_run(spec, after, CAIRO)
        local = result.astimezone(scheduler.ZoneInfo(CAIRO))
        assert (local.hour, local.minute) == (3, 0)
        assert local.date().isoformat() == "2026-01-01"
        # توقيت القاهرة في يناير: +02:00
        assert result.utcoffset() == timedelta(hours=2)

    def test_daily_alias_runs_at_midnight_cairo(self):
        spec = parse_cron("@daily")
        after = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
        result = next_run(spec, after, CAIRO)
        local = result.astimezone(scheduler.ZoneInfo(CAIRO))
        assert (local.hour, local.minute) == (0, 0)
        assert local.date().isoformat() == "2026-01-02"

    def test_next_run_is_strictly_after_the_given_moment(self):
        spec = parse_cron("0 3 * * *")
        exact = datetime(2026, 1, 1, 3, 0, tzinfo=UTC)
        result = next_run(spec, exact, CAIRO)
        assert result > exact

    def test_weekly_schedule_picks_the_right_weekday(self):
        spec = parse_cron("0 9 * * 0")  # الأحد التاسعة صباحًا
        after = datetime(2026, 1, 6, 12, 0, tzinfo=UTC)  # ثلاثاء
        result = next_run(spec, after, CAIRO)
        local = result.astimezone(scheduler.ZoneInfo(CAIRO))
        assert local.weekday() == 6  # الأحد في توقيت القاهرة
        assert (local.hour, local.minute) == (9, 0)

    def test_unknown_timezone_raises_arabic_error(self):
        with pytest.raises(ValueError) as exc:
            next_run(parse_cron("0 3 * * *"), datetime.now(UTC), "Mars/Olympus")
        assert "توقيت غير معروف" in str(exc.value)


class TestDaylightSaving:
    """اختبار انتقال التوقيت الصيفي دون اعتماد على لحظة بعينها من التقويم."""

    def test_new_york_spring_forward_keeps_local_hour(self):
        """يوم انتقال التوقيت الصيفي في نيويورك: الساعة المحلية تبقى الثالثة صباحًا."""
        spec = parse_cron("0 3 * * *")
        before = datetime(2026, 3, 7, 12, 0, tzinfo=UTC)
        result = next_run(spec, before, NEW_YORK)
        local = result.astimezone(scheduler.ZoneInfo(NEW_YORK))
        assert (local.hour, local.minute) == (3, 0)
        assert local.date().isoformat() == "2026-03-08"
        # بعد انتقال التوقيت الصيفي (8 مارس) يكون الإزاحة -04:00.
        assert local.utcoffset() == timedelta(hours=-4)

    def test_new_york_spring_forward_shortens_the_gap_to_23_hours(self):
        """الفجوة بين يومي 3:00 صباحًا تصبح 23 ساعة بدل 24 بسبب التوقيت الصيفي."""
        spec = parse_cron("0 3 * * *")
        before = datetime(2026, 3, 7, 0, 0, tzinfo=UTC)
        first = next_run(spec, before, NEW_YORK)
        local_first = first.astimezone(scheduler.ZoneInfo(NEW_YORK))
        assert local_first.date().isoformat() == "2026-03-07"
        assert local_first.utcoffset() == timedelta(hours=-5)
        second = next_run(spec, first + timedelta(hours=1), NEW_YORK)
        local_second = second.astimezone(scheduler.ZoneInfo(NEW_YORK))
        assert local_second.date().isoformat() == "2026-03-08"
        assert local_second.utcoffset() == timedelta(hours=-4)
        # الفرق الحقيقي بالوقت المطلق (الفرق بالساعة يطوي انتقال التوقيت).
        assert second.astimezone(UTC) - first.astimezone(UTC) == timedelta(hours=23)

    def test_cairo_schedule_stays_on_the_same_local_hour(self):
        spec = parse_cron("30 6 * * *")
        after = datetime(2026, 6, 1, 0, 0, tzinfo=UTC)
        result = next_run(spec, after, CAIRO)
        local = result.astimezone(scheduler.ZoneInfo(CAIRO))
        assert (local.hour, local.minute) == (6, 30)


# --------------------------------------------------------------------------------------
# القواعد الخالصة
# --------------------------------------------------------------------------------------


class TestIsDue:
    def _job(self, **overrides) -> JobDefinition:
        base = dict(
            id="job-1",
            name="تقرير",
            prompt="اكتب التقرير",
            schedule="0 7 * * *",
            timezone=CAIRO,
            enabled=True,
            status=JOB_STATUS_ACTIVE,
            agent_id="sira",
        )
        base.update(overrides)
        return JobDefinition(**base)

    def test_not_due_before_the_moment(self):
        job = self._job(next_run_at=datetime(2026, 1, 2, 7, 0, tzinfo=UTC))
        assert is_due(job, datetime(2026, 1, 2, 6, 59, tzinfo=UTC)) is False

    def test_due_at_the_exact_moment(self):
        job = self._job(next_run_at=datetime(2026, 1, 2, 7, 0, tzinfo=UTC))
        assert is_due(job, datetime(2026, 1, 2, 7, 0, tzinfo=UTC)) is True

    def test_disabled_job_is_never_due(self):
        job = self._job(enabled=False, next_run_at=datetime(2026, 1, 2, 7, 0, tzinfo=UTC))
        assert is_due(job, datetime(2026, 1, 3, 0, 0, tzinfo=UTC)) is False

    def test_cancelled_job_is_never_due(self):
        job = self._job(status=JOB_STATUS_CANCELLED, next_run_at=datetime(2026, 1, 2, 7, 0, tzinfo=UTC))
        assert is_due(job, datetime(2026, 1, 3, 0, 0, tzinfo=UTC)) is False

    def test_job_without_next_run_is_not_due(self):
        job = self._job(next_run_at=None)
        assert is_due(job, datetime(2026, 1, 3, 0, 0, tzinfo=UTC)) is False


class TestComputeBackoff:
    def test_sequence_doubles_then_caps(self):
        assert compute_backoff(1) == 1
        assert compute_backoff(2) == 2
        assert compute_backoff(3) == 4
        assert compute_backoff(4) == 8
        assert compute_backoff(5) == 16
        assert compute_backoff(6) == 32

    def test_cap_is_sixty_minutes(self):
        assert compute_backoff(7) == 60
        assert compute_backoff(20) == 60

    def test_no_failures_means_no_delay(self):
        assert compute_backoff(0) == 0


class TestScheduleKinds:
    def test_once_is_accepted(self):
        kind, cron, minutes = scheduler.validate_schedule("once")
        assert kind == "once"
        assert cron is None and minutes is None

    def test_interval_is_parsed(self):
        kind, cron, minutes = scheduler.validate_schedule("interval:30")
        assert kind == "interval"
        assert minutes == 30

    def test_invalid_interval_raises(self):
        with pytest.raises(ValueError):
            scheduler.validate_schedule("interval:abc")

    def test_invalid_schedule_raises(self):
        with pytest.raises(ValueError):
            scheduler.validate_schedule("كل يوم الساعة")


# --------------------------------------------------------------------------------------
# طبقة الحالة (قاعدة بيانات وهمية)
# --------------------------------------------------------------------------------------


class TestDatabaseLayer:
    async def test_create_job_inserts_a_row(self, monkeypatch):
        db = FakeDatabase()
        _install_fake_db(monkeypatch, db)
        job = await scheduler.create_job(
            "postgresql://test",
            name="التقرير اليومي",
            prompt="اكتب التقرير",
            schedule="0 7 * * *",
            agent_id="sira",
        )
        inserts = [q for q, _ in db.queries if "INSERT INTO bixo_scheduled_jobs" in q]
        assert len(inserts) == 1
        assert job.id
        assert job.enabled is False
        assert job.status == scheduler.JOB_STATUS_PLANNED
        assert job.next_run_at is not None

    async def test_create_job_rejects_unknown_agent(self, monkeypatch):
        db = FakeDatabase()
        _install_fake_db(monkeypatch, db)
        with pytest.raises(ValueError) as exc:
            await scheduler.create_job(
                "postgresql://test",
                name="مهمة",
                prompt="نص",
                schedule="0 7 * * *",
                agent_id="unknown_agent",
            )
        assert "غير معروف" in str(exc.value)
        assert not [q for q, _ in db.queries if "INSERT" in q]

    async def test_create_job_rejects_bad_schedule(self, monkeypatch):
        db = FakeDatabase()
        _install_fake_db(monkeypatch, db)
        with pytest.raises(ValueError):
            await scheduler.create_job(
                "postgresql://test",
                name="مهمة",
                prompt="نص",
                schedule="0 99 * * *",
            )

    async def test_list_jobs_maps_rows(self, monkeypatch):
        db = FakeDatabase()
        db.select_rows = [_job_row()]
        _install_fake_db(monkeypatch, db)
        jobs = await scheduler.list_jobs("postgresql://test")
        assert len(jobs) == 1
        assert jobs[0].id == "job-1"
        assert jobs[0].agent_id == "sira"
        assert jobs[0].enabled is True

    async def test_list_jobs_hides_cancelled_by_default(self, monkeypatch):
        db = FakeDatabase()
        _install_fake_db(monkeypatch, db)
        await scheduler.list_jobs("postgresql://test")
        query, params = db.queries[-1]
        assert "status <> %s" in query
        assert scheduler.JOB_STATUS_CANCELLED in params

    async def test_get_job_returns_none_when_missing(self, monkeypatch):
        db = FakeDatabase()
        db.select_rows = []
        _install_fake_db(monkeypatch, db)
        assert await scheduler.get_job("postgresql://test", "غير-موجود") is None

    async def test_set_enabled_updates_the_row(self, monkeypatch):
        db = FakeDatabase()
        db.select_rows = [_job_row(enabled=False, status=scheduler.JOB_STATUS_PLANNED)]
        _install_fake_db(monkeypatch, db)
        job = await scheduler.set_enabled("postgresql://test", "job-1", True)
        assert job is not None
        assert job.enabled is True
        assert job.status == JOB_STATUS_ACTIVE
        updates = [q for q, _ in db.queries if q.startswith("UPDATE bixo_scheduled_jobs")]
        assert updates

    async def test_delete_job_cancels_without_deleting(self, monkeypatch):
        db = FakeDatabase()
        db.select_rows = [_job_row()]
        _install_fake_db(monkeypatch, db)
        cancelled = await scheduler.delete_job("postgresql://test", "job-1")
        assert cancelled is True
        statements = [q for q, _ in db.queries if q.startswith("UPDATE bixo_scheduled_jobs")]
        assert statements, "يجب أن يكون الإلغاء تحديثًا لا حذفًا"
        assert "status = %s" in statements[0]
        assert not [q for q, _ in db.queries if q.startswith("DELETE")]

    async def test_due_jobs_returns_only_due_rows_with_updated_next_run(self, monkeypatch):
        db = FakeDatabase()
        db.select_rows = [_job_row(next_run_at=datetime(2026, 1, 2, 7, 0, tzinfo=UTC))]
        _install_fake_db(monkeypatch, db)
        now = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)
        jobs = await scheduler.due_jobs("postgresql://test", now)
        assert len(jobs) == 1
        assert jobs[0].next_run_at > now

    async def test_ensure_schema_is_idempotent(self, monkeypatch):
        db = FakeDatabase()
        _install_fake_db(monkeypatch, db)
        await scheduler.ensure_schema("postgresql://test")
        await scheduler.ensure_schema("postgresql://test")
        creates = [q for q, _ in db.queries if "CREATE TABLE IF NOT EXISTS bixo_scheduled_jobs" in q]
        assert len(creates) == 2
        assert all("IF NOT EXISTS" in q for q, _ in db.queries if "CREATE TABLE" in q)


# --------------------------------------------------------------------------------------
# الإيقاف الطارئ والتنفيذ
# --------------------------------------------------------------------------------------


class TestRunDueJobs:
    async def test_no_job_starts_when_estop_is_enabled(self, monkeypatch):
        from app import control_plane

        db = FakeDatabase()
        db.select_rows = [_job_row(next_run_at=datetime(2026, 1, 2, 7, 0, tzinfo=UTC))]
        _install_fake_db(monkeypatch, db)
        monkeypatch.setattr(
            control_plane,
            "get_estop_state",
            lambda: {"enabled": True, "reason": "اختبار", "updated_at": None},
        )
        executed: list[str] = []

        async def execute(job):
            executed.append(job.id)
            return "تم"

        results = await scheduler.run_due_jobs(
            "postgresql://test", execute, now=datetime(2026, 1, 2, 8, 0, tzinfo=UTC)
        )
        assert executed == []
        assert results == []
        assert not [q for q, _ in db.queries if "UPDATE bixo_scheduled_jobs" in q]

    async def test_due_job_runs_through_the_given_callback(self, monkeypatch):
        from app import control_plane

        db = FakeDatabase()
        db.select_rows = [_job_row(next_run_at=datetime(2026, 1, 2, 7, 0, tzinfo=UTC))]
        _install_fake_db(monkeypatch, db)
        monkeypatch.setattr(
            control_plane,
            "get_estop_state",
            lambda: {"enabled": False, "reason": "", "updated_at": None},
        )
        executed: list[str] = []

        async def execute(job):
            executed.append(job.id)
            return "تم"

        results = await scheduler.run_due_jobs(
            "postgresql://test", execute, now=datetime(2026, 1, 2, 8, 0, tzinfo=UTC)
        )
        assert executed == ["job-1"]
        assert results and results[0]["status"] == "success"
        assert any("bixo_scheduled_job_runs" in q for q, _ in db.queries)

    async def test_failing_job_records_failure_and_backoff(self, monkeypatch):
        from app import control_plane

        db = FakeDatabase()
        db.select_rows = [
            _job_row(next_run_at=datetime(2026, 1, 2, 7, 0, tzinfo=UTC), consecutive_failures=1)
        ]
        _install_fake_db(monkeypatch, db)
        monkeypatch.setattr(
            control_plane,
            "get_estop_state",
            lambda: {"enabled": False, "reason": "", "updated_at": None},
        )

        async def execute(job):
            raise RuntimeError("فشل مقصود")

        now = datetime(2026, 1, 2, 8, 0, tzinfo=UTC)
        results = await scheduler.run_due_jobs("postgresql://test", execute, now=now)
        assert results and results[0]["status"] == "failed"
        assert "RuntimeError" in results[0]["error"]
        updates = [p for q, p in db.queries if q.startswith("UPDATE bixo_scheduled_jobs")]
        assert updates
        assert updates[-1][3] == 2  # عدد الإخفاقات المتتالية بعد الفشل

    async def test_execution_callback_is_required(self):
        with pytest.raises(ValueError):
            await scheduler.run_due_jobs("postgresql://test", None)


# --------------------------------------------------------------------------------------
# سلامة النص والتصريف
# --------------------------------------------------------------------------------------


def test_scheduler_module_has_no_secrets():
    source = Path(scheduler.__file__).read_text(encoding="utf-8")
    # تُبنى المؤشرات في وقت التشغيل حتى لا تظهر هيئتها داخل نص الملف.
    markers = ["sk" + "-", "AI" + "za", "BEGIN " + "PRIVATE KEY", "pass" + "word="]
    for forbidden in markers:
        assert forbidden not in source


def test_scheduler_files_contain_no_cjk_characters():
    """النصوص العربية خالية من المحارف الصينية أو اليابانية."""
    paths = [Path(scheduler.__file__)]
    tools = Path(scheduler.__file__).with_name("scheduler_tools.py")
    if tools.exists():
        paths.append(tools)
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for char in text:
            code = ord(char)
            assert not (0x3000 <= code <= 0x9FFF), f"محرف صيني/ياباني في {path.name}"


def test_cron_spec_is_a_plain_frozen_dataclass():
    spec = parse_cron("0 3 * * *")
    assert isinstance(spec, CronSpec)
    with pytest.raises(Exception):
        spec.minutes = frozenset()  # type: ignore[misc]


# --------------------------------------------------------------------------------------
# أدوات الوكلاء
# --------------------------------------------------------------------------------------


class FakeAgent:
    """وكيل وهمي يجمع الأدوات المسجَّلة."""

    def __init__(self) -> None:
        self.tools: dict[str, Any] = {}

    def tool_plain(self, name=None, description=None, timeout=None, retries=None):
        def decorator(func):
            self.tools[name] = {
                "func": func,
                "description": description or "",
                "timeout": timeout,
                "retries": retries,
            }
            return func

        return decorator


class TestSchedulerTools:
    def test_register_binds_three_tools_without_retries(self):
        from app import scheduler_tools

        agent = FakeAgent()
        scheduler_tools.register_scheduler_tools(agent)
        assert set(agent.tools) == {
            "schedule_bixo_job",
            "list_bixo_scheduled_jobs",
            "cancel_bixo_job",
        }
        assert all(entry["retries"] == 0 for entry in agent.tools.values())

    async def test_created_job_is_disabled_by_default(self, monkeypatch):
        from app import scheduler_tools

        db = FakeDatabase()
        _install_fake_db(monkeypatch, db)
        monkeypatch.setattr(scheduler_tools, "_database_url", lambda: "postgresql://test")
        message = await scheduler_tools.schedule_bixo_job(
            name="التقرير اليومي",
            prompt="اكتب التقرير",
            schedule="0 7 * * *",
        )
        assert "معطّلة" in message
        params = [p for q, p in db.queries if "INSERT INTO bixo_scheduled_jobs" in q]
        assert params and params[0][5] is False  # العمود enabled

    async def test_unknown_agent_is_refused_with_arabic_message(self, monkeypatch):
        from app import scheduler_tools

        db = FakeDatabase()
        _install_fake_db(monkeypatch, db)
        monkeypatch.setattr(scheduler_tools, "_database_url", lambda: "postgresql://test")
        message = await scheduler_tools.schedule_bixo_job(
            name="مهمة",
            prompt="نص",
            schedule="0 7 * * *",
            agent_id="غير-معروف",
        )
        assert "غير معروف" in message
        assert not [q for q, _ in db.queries if "INSERT" in q]


class TestRealPostgresCompatibility:
    """انحدار: psycopg3 يرفع خطأ عند fetchone بعد UPDATE بلا RETURNING."""

    def test_soft_cancel_returns_a_row(self):
        from app import scheduler

        source = pathlib.Path(scheduler.__file__).read_text(encoding="utf-8")
        # `delete_job` fetches one row, so the UPDATE must return one.
        assert "RETURNING id" in source

    def test_schema_statements_have_no_reserved_word_names(self):
        from app import scheduler

        source = pathlib.Path(scheduler.__file__).read_text(encoding="utf-8")
        for reserved in ("(column)", "(references)", "(order)"):
            assert reserved not in source
