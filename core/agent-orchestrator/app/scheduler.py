"""مجدول مهام BIXO (GEAR-08): توصيف الوظائف المجدولة وحساب مواعيدها.

المبدأ: فصل حاسم بين المنطق والحالة.
- المنطق (تحليل cron، حساب الموعد التالي، التراجع الأسّي) دوال خالصة وحتمية بلا أي I/O،
  فيسهل اختبارها بدقة ويسهل تدقيقها.
- الحالة (جدول PostgreSQL) دوال async منفصلة تمامًا، فلا تختلط طبقة القرص بطبقة الحساب.

الأمان (قاعدة غير قابلة للتفاوض):
- المجدول لا يملك أي صلاحية تنفيذ مستقلة. هو يحدد «متى» يُمرَّر الطلب فقط، أما التنفيذ الفعلي
  فيمر عبر دالة التنفيذ التي يمرّرها المستدعي، وهي بدورها تمرّ عبر بوابة
  الموافقة نفسها التي تمرّ بها أوامر الوكلاء العادية. لا يوجد مسار في هذا الملف ينادي نموذجًا
  أو أداة خارجية أو ينفّذ أمرًا على الجهاز.
- حالة الإيقاف الطارئ تُقرأ من `app.control_plane` قبل بدء أي عمل جديد؛ وعند تعذّر
  القراءة يكون المنع هو السلوك الافتراضي (fail-closed).
- الإلغاء ناعم: تتحوّل حالة السجل إلى «cancelled» ولا يُحذف السجل، فيبقى الأثر الرقابي قائمًا.
- الوظائف المُنشأة معطّلة افتراضيًا؛ لأن الجدولة تعني تنفيذًا تلقائيًا لاحقًا بلا تفاعل
  لحظي مع المالك.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Callable, Sequence
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import psycopg

logger = logging.getLogger("bixo.scheduler")

# التوقيت الافتراضي لمن ينسى ذكره: توقيت القاهرة (توقيت المشروع المعتمد).
DEFAULT_TIMEZONE = "Africa/Cairo"

# وكلاء BIXO المسموح تفويضهم بتنفيذ مهمة مجدولة.
KNOWN_AGENT_IDS: tuple[str, ...] = (
    "basillio",
    "bixo",
    "diva",
    "vira",
    "niro",
    "sira",
    "tiro",
    "fino",
    "wavica",
)

# حالات الوظيفة المجدولة.
JOB_STATUS_PLANNED = "planned"
JOB_STATUS_ACTIVE = "active"
JOB_STATUS_CANCELLED = "cancelled"
JOB_STATUS_COMPLETED = "completed"

# أعمدة جدول الوظائف (ترتيبها يحدد ترتيب الصفوف المُعاد من قاعدة البيانات).
JOB_COLUMNS: tuple[str, ...] = (
    "id",
    "name",
    "prompt",
    "schedule",
    "timezone",
    "enabled",
    "status",
    "agent_id",
    "created_at",
    "last_run_at",
    "next_run_at",
    "last_status",
    "consecutive_failures",
)

_MONTH_NAMES = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
# يوم الأحد = 0 (كما في cron) ويوم السبت = 6.
_WEEKDAY_NAMES = {
    "sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6,
}

# الاختصارات المدعومة (= تعابير cron مكافئة).
_CRON_ALIASES: dict[str, str] = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

MAX_SEARCH_YEARS = 5


# --------------------------------------------------------------------------------------
# توصيف cron
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CronSpec:
    """توصيف cron محسوم: مجموعات القيم المسموحة لكل حقل."""

    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    expression: str = ""
    dom_restricted: bool = False
    dow_restricted: bool = False

    def as_dict(self) -> dict[str, Any]:
        """تمثيل نصي مختصر للتوصيف (للسجلات والتسجيل)."""
        return {
            "expression": self.expression,
            "minutes": sorted(self.minutes),
            "hours": sorted(self.hours),
            "days": sorted(self.days),
            "months": sorted(self.months),
            "weekdays": sorted(self.weekdays),
        }


def _resolve_cron_token(token: str, kind: str, names: dict[str, int] | None) -> int:
    """يحوّل رمزًا نصيًا (رقمًا أو اسمًا مثل «mar») إلى رقم، أو يرفع ValueError بالعربية."""
    text = token.strip().lower()
    if not text:
        raise ValueError(f"عدد فارغ في حقل «{kind}»")
    if names and text in names:
        return names[text]
    try:
        return int(text)
    except ValueError as exc:
        raise ValueError(f"قيمة غير صالحة في حقل «{kind}»: «{token}»") from exc


def _parse_cron_field(
    raw: str,
    kind: str,
    low: int,
    high: int,
    names: dict[str, int] | None = None,
) -> frozenset[int]:
    """يحلّل حقلًا واحدًا من تعبير cron (نجمة، مدى، قائمة، خطوة) إلى مجموعة قيم."""
    text = (raw or "").strip()
    if not text:
        raise ValueError(f"حقل «{kind}» فارغ في تعبير الجدولة")
    values: set[int] = set()
    for part in text.split(","):
        piece = part.strip()
        if not piece:
            raise ValueError(f"حقل «{kind}» يحتوي عنصرًا فارغًا")
        step = 1
        if "/" in piece:
            base, _, step_raw = piece.partition("/")
            if not step_raw.strip().isdigit() or int(step_raw.strip()) <= 0:
                raise ValueError(f"خطوة غير صالحة في حقل «{kind}»: «{piece}»")
            step = int(step_raw.strip())
            piece = base.strip()
            if not piece:
                raise ValueError(f"حقل «{kind}» يحتوي خطوة بلا بداية: «{part}»")
        if piece in ("*", "?"):
            start, end = low, high
        elif "-" in piece:
            start_raw, _, end_raw = piece.partition("-")
            start = _resolve_cron_token(start_raw, kind, names)
            end = _resolve_cron_token(end_raw, kind, names)
            if start > end:
                raise ValueError(f"بداية المدى أكبر من نهايته في حقل «{kind}»: «{piece}»")
        else:
            start = end = _resolve_cron_token(piece, kind, names)
        if start < low or end > high:
            raise ValueError(
                f"قيمة خارج النطاق المسموح في حقل «{kind}» "
                f"(المسموح من {low} إلى {high}): «{piece}»"
            )
        values.update(range(start, end + 1, step))
    if not values:
        raise ValueError(f"حقل «{kind}» لم ينتج أي قيمة صالحة")
    return frozenset(values)


def parse_cron(expr: str) -> CronSpec:
    """يحلّل تعبير cron خماسي الحقول أو اختصارًا مثل ``@daily`` إلى توصيف محسوم.

    الحقول بالترتيب: الدقيقة، الساعة، يوم الشهر، الشهر، day الأسبوع.
   Values المدعومة داخل الحقل: ``*`` و``?`` (كل القيم)، مدى ``a-b``، قائمة ``a,b``،
    خطوة ``*/n`` و``a-b/n``، وأسماء الشهور وأيام الأسبوع بالإنجليزية.

    يرفع ``ValueError`` برسالة عربية واضحة عند أي خطأ في الصياغة أو خارج النطاق.
    """
    if not isinstance(expr, str) or not expr.strip():
        raise ValueError("تعبير الجدولة فارغ")
    text = expr.strip()
    alias = _CRON_ALIASES.get(text.lower())
    if alias:
        text = alias
    fields = text.split()
    if len(fields) != 5:
        raise ValueError(
            "تعبير الجدولة يجب أن يحتوي على خمسة حقول: "
            "دقيقة، ساعة، يوم الشهر، الشهر، يوم الأسبوع"
        )
    minutes = _parse_cron_field(fields[0], "الدقيقة", 0, 59)
    hours = _parse_cron_field(fields[1], "الساعة", 0, 23)
    days = _parse_cron_field(fields[2], "يوم الشهر", 1, 31)
    months = _parse_cron_field(fields[3], "الشهر", 1, 12, _MONTH_NAMES)
    # الأحد يقبل القيمة 7 أيضًا (اصطلاح شائع) ثم تُوحَّد على 0.
    weekdays = _parse_cron_field(fields[4], "يوم الأسبوع", 0, 7, _WEEKDAY_NAMES)
    # بعض تعريفات cron تجعل الأحد = 7؛ نوحّدها على 0.
    if 7 in weekdays:
        weekdays = frozenset(sorted(weekdays - {7} | {0}))
    return CronSpec(
        minutes=minutes,
        hours=hours,
        days=days,
        months=months,
        weekdays=weekdays,
        expression=expr.strip(),
        dom_restricted=days != frozenset(range(1, 32)),
        dow_restricted=weekdays != frozenset(range(0, 7)),
    )


def _resolve_zone(tz: str | ZoneInfo) -> ZoneInfo:
    """يحوّل اسمًا بصيغة IANA إلى منطقة زمنية، مع رسالة عربية عند الخطأ."""
    if isinstance(tz, ZoneInfo):
        return tz
    try:
        return ZoneInfo(str(tz))
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"توقيت غير معروف: «{tz}»") from exc


def _day_matches(cron: CronSpec, moment: datetime) -> bool:
    """هل يوافق اليومُ الشرطَ في cron؟

    عند تقييد «يوم الشهر» و«يوم الأسبوع» معًا تسري القاعدة المعتادة: يكفي مطابقة أحدهما.
    """
    dom_ok = moment.day in cron.days
    dow_ok = ((moment.weekday() + 1) % 7) in cron.weekdays
    if cron.dom_restricted and cron.dow_restricted:
        return dom_ok or dow_ok
    if cron.dom_restricted:
        return dom_ok
    if cron.dow_restricted:
        return dow_ok
    return True


def _matches_fields(cron: CronSpec, local_moment: datetime) -> bool:
    """هل يطابق التوقيت المحلي (بدون منطقة) كل حقول cron؟"""
    return (
        local_moment.month in cron.months
        and local_moment.hour in cron.hours
        and local_moment.minute in cron.minutes
        and _day_matches(cron, local_moment)
    )


def _search_next(cron: CronSpec, lower: datetime, limit_year: int) -> datetime:
    """يبحث عن أول وقت محلي (بدون منطقة) بعد ``lower`` يطابق التعبير."""
    floor = lower
    day = lower.replace(hour=0, minute=0, second=0, microsecond=0)
    while True:
        if day.year > limit_year:
            raise ValueError("لا يوجد موعد مطابق لتعبير الجدولة في السنوات القليلة القادمة")
        if day.month in cron.months and _day_matches(cron, day):
            for hour in sorted(cron.hours):
                for minute in sorted(cron.minutes):
                    candidate = datetime(day.year, day.month, day.day, hour, minute)
                    if candidate > floor:
                        return candidate
        day = day + timedelta(days=1)


def _localize(naive: datetime, zone: ZoneInfo) -> datetime:
    """يحوّل وقتًا محليًا (بدون منطقة) إلى لحظة واعية صالحة."""
    for fold in (0, 1):
        aware = naive.replace(tzinfo=zone, fold=fold)
        if aware.astimezone(zone).replace(tzinfo=None) == naive:
            return aware
    # الوقت غير موجود بسبب قفزة التوقيت الصيفي: نعيد أقرب لحظة قابلة للتنفيذ بعدها.
    return naive.replace(tzinfo=zone, fold=0)


def next_run(cron: CronSpec, after: datetime, tz: str | ZoneInfo = DEFAULT_TIMEZONE) -> datetime:
    """يحسب الموعد التالي للتنفيذ بعد اللحظة المعطاة، محترمًا المنطقة الزمنية.

    تعيد لحظة واعية (timezone-aware) في المنطقة المطلوبة. لو كان الموعد داخل فجوة التوقيت
    الصيفي (وقت غير موجود في تلك اللحظة) يُعاد أقرب وقت صالح بعد الفجوة.
    """
    if not isinstance(cron, CronSpec):
        raise ValueError("التوصيف المطلوب يجب أن يكون من نوع CronSpec")
    zone = _resolve_zone(tz)
    if after.tzinfo is None:
        local = after.replace(tzinfo=zone)
    else:
        local = after.astimezone(zone)
    lower = local.replace(tzinfo=None, second=0, microsecond=0)
    limit_year = lower.year + MAX_SEARCH_YEARS
    aware: datetime | None = None
    for _ in range(6):
        naive = _search_next(cron, lower, limit_year)
        aware = _localize(naive, zone)
        if _matches_fields(cron, aware.astimezone(zone).replace(tzinfo=None)):
            return aware
        # الموعد وقع في فجوة التوقيت الصيفي: أعد البحث بعد الفجوة.
        lower = naive + timedelta(hours=1)
    if aware is None:  # pragma: no cover - لا يحدث عمليًا
        raise ValueError("تعذّر حساب الموعد التالي")
    return aware


# --------------------------------------------------------------------------------------
# جدولة غير cron: مرة واحدة / كل فترة
# --------------------------------------------------------------------------------------


def validate_schedule(schedule: str) -> tuple[str, CronSpec | None, int | None]:
    """يفحص صيغة الجدولة ويعيد (النوع، توصيف cron، عدد الدقائق).

    الأنواع المقبولة: تعبير cron، أو «once» (تنفيذ واحد)، أو «interval:<دقائق>».
    """
    text = (schedule or "").strip()
    if not text:
        raise ValueError("صيغة الجدولة فارغة")
    lowered = text.lower()
    if lowered == "once":
        return "once", None, None
    if lowered.startswith("interval:"):
        raw = lowered.split(":", 1)[1].strip()
        if not raw.isdigit() or int(raw) <= 0:
            raise ValueError("الفترة في الجدولة يجب أن تكون عددًا صحيحًا بالدقائق أكبر من صفر")
        return "interval", None, int(raw)
    return "cron", parse_cron(text), None


def compute_next_run(schedule: str, after: datetime, tz: str | ZoneInfo = DEFAULT_TIMEZONE) -> datetime:
    """يحسب الموعد التالي لأي نوع جدولة (cron / مرة واحدة / كل فترة)."""
    kind, cron, minutes = validate_schedule(schedule)
    zone = _resolve_zone(tz)
    if after.tzinfo is None:
        base = after.replace(tzinfo=zone)
    else:
        base = after.astimezone(zone)
    if kind == "cron":
        assert cron is not None
        return next_run(cron, base, zone)
    if kind == "interval":
        assert minutes is not None
        return base + timedelta(minutes=minutes)
    return base


# --------------------------------------------------------------------------------------
# تعريف الوظيفة والقواعد الخالصة
# --------------------------------------------------------------------------------------


@dataclass
class JobDefinition:
    """توصيف وظيفة مجدولة كما هو مخزّن في قاعدة البيانات."""

    id: str
    name: str
    prompt: str
    schedule: str
    timezone: str = DEFAULT_TIMEZONE
    enabled: bool = False
    status: str = JOB_STATUS_PLANNED
    agent_id: str = "bixo"
    created_at: datetime | None = None
    last_run_at: datetime | None = None
    next_run_at: datetime | None = None
    last_status: str = ""
    consecutive_failures: int = 0

    def to_dict(self) -> dict[str, Any]:
        """يحوّل الوظيفة إلى قاموس JSON آمن للتسجيل والعرض."""
        return {
            "id": self.id,
            "name": self.name,
            "prompt": self.prompt,
            "schedule": self.schedule,
            "timezone": self.timezone,
            "enabled": bool(self.enabled),
            "status": self.status,
            "agent_id": self.agent_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "last_run_at": self.last_run_at.isoformat() if self.last_run_at else None,
            "next_run_at": self.next_run_at.isoformat() if self.next_run_at else None,
            "last_status": self.last_status,
            "consecutive_failures": int(self.consecutive_failures),
        }

    @classmethod
    def from_row(cls, row: Sequence[Any]) -> "JobDefinition":
        """يبني تعريف وظيفة من صف قادم من PostgreSQL (ترتيب الأعمدة JOB_COLUMNS)."""
        data = dict(zip(JOB_COLUMNS, row))
        return cls(
            id=str(data["id"]),
            name=str(data["name"]),
            prompt=str(data["prompt"]),
            schedule=str(data["schedule"]),
            timezone=str(data["timezone"]),
            enabled=bool(data["enabled"]),
            status=str(data["status"]),
            agent_id=str(data["agent_id"]),
            created_at=data["created_at"],
            last_run_at=data["last_run_at"],
            next_run_at=data["next_run_at"],
            last_status=str(data["last_status"] or ""),
            consecutive_failures=int(data["consecutive_failures"] or 0),
        )


def _as_utc(moment: datetime) -> datetime:
    """يوحّد اللحظات في UTC (الفارغ يُفترض أنه UTC)."""
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def is_due(job: JobDefinition, now: datetime) -> bool:
    """هل حان موعد تنفيذ هذه الوظيفة في اللحظة المعطاة؟"""
    if not job.enabled:
        return False
    if job.status != JOB_STATUS_ACTIVE:
        return False
    if job.next_run_at is None:
        return False
    return _as_utc(job.next_run_at) <= _as_utc(now)


def compute_backoff(consecutive_failures: int) -> int:
    """يحسب مدة التراجع (بالدقائق) بعد عدد من الإخفاقات المتتالية.

    التسلسل: 1، 2، 4، 8، 16، 32 دقيقة ثم السقف 60 دقيقة.
    عدد الإخفاقات صفر أو أقل ⇒ لا تأخير (0).
    """
    failures = int(consecutive_failures)
    if failures <= 0:
        return 0
    if failures >= 7:
        return 60
    return min(60, 1 << (failures - 1))


# --------------------------------------------------------------------------------------
# طبقة الحالة (PostgreSQL)
# --------------------------------------------------------------------------------------


async def ensure_schema(database_url: str) -> None:
    """ينشئ جداول المجدول إن لم تكن موجودة (عملية آمنة للتكرار، ولا تمس جداول قائمة)."""
    if not database_url:
        raise ValueError("عنوان قاعدة البيانات مطلوب")
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bixo_scheduled_jobs (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                prompt TEXT NOT NULL,
                schedule TEXT NOT NULL,
                timezone TEXT NOT NULL DEFAULT 'Africa/Cairo',
                enabled BOOLEAN NOT NULL DEFAULT FALSE,
                status TEXT NOT NULL DEFAULT 'planned',
                agent_id TEXT NOT NULL DEFAULT 'bixo',
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                last_run_at TIMESTAMPTZ,
                next_run_at TIMESTAMPTZ,
                last_status TEXT NOT NULL DEFAULT '',
                consecutive_failures INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bixo_scheduled_job_runs (
                id BIGSERIAL PRIMARY KEY,
                job_id TEXT NOT NULL,
                started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                finished_at TIMESTAMPTZ,
                status TEXT NOT NULL DEFAULT 'running',
                error TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT 'scheduler'
            )
            """
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS bixo_scheduled_jobs_due_idx "
            "ON bixo_scheduled_jobs (enabled, status, next_run_at)"
        )
        await conn.commit()


async def _query(
    database_url: str,
    sql: str,
    params: Sequence[Any] = (),
    fetch: str = "none",
) -> Any:
    """ينفّذ استعلامًا واحدًا ويعيد الصفوف المطلوبة (none / one / all)."""
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        async with conn.cursor() as cur:
            await cur.execute(sql, params)
            if fetch == "one":
                result: Any = await cur.fetchone()
            elif fetch == "all":
                result = await cur.fetchall()
            else:
                result = None
        await conn.commit()
    return result


async def create_job(
    database_url: str,
    name: str,
    prompt: str,
    schedule: str,
    agent_id: str = "bixo",
    timezone: str = DEFAULT_TIMEZONE,
    enabled: bool = False,
    job_id: str | None = None,
    now: datetime | None = None,
) -> JobDefinition:
    """ينشئ وظيفة مجدولة جديدة.

    الأمان: الوظيفة تُنشأ **معطّلة** افتراضيًا (enabled=False) لأن الجدولة تعني تنفيذًا
    تلقائيًا لاحقًا. التفعيل الصريح يأتي من المالك عبر `set_enabled`.
    """
    label = (name or "").strip()
    if not label:
        raise ValueError("اسم الوظيفة مطلوب")
    if not (prompt or "").strip():
        raise ValueError("نص المهمة (prompt) مطلوب")
    if agent_id not in KNOWN_AGENT_IDS:
        raise ValueError(
            f"الوكيل «{agent_id}» غير معروف. الوكلاء المسموحون: "
            + "، ".join(KNOWN_AGENT_IDS)
        )
    validate_schedule(schedule)
    zone_name = (timezone or DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE
    _resolve_zone(zone_name)
    moment = now or datetime.now(UTC)
    next_at = compute_next_run(schedule, moment, zone_name)
    identifier = job_id or uuid4().hex
    status = JOB_STATUS_ACTIVE if enabled else JOB_STATUS_PLANNED
    await _query(
        database_url,
        """
        INSERT INTO bixo_scheduled_jobs
            (id, name, prompt, schedule, timezone, enabled, status, agent_id,
             created_at, next_run_at, last_status, consecutive_failures)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            identifier,
            label,
            prompt,
            schedule.strip(),
            zone_name,
            bool(enabled),
            status,
            agent_id,
            moment,
            next_at,
            "",
            0,
        ),
    )
    logger.info(
        "تم إنشاء وظيفة مجدولة id=%s الوكيل=%s مفعّلة=%s الموعد التالي=%s",
        identifier,
        agent_id,
        enabled,
        next_at.isoformat(),
    )
    return JobDefinition(
        id=identifier,
        name=label,
        prompt=prompt,
        schedule=schedule.strip(),
        timezone=zone_name,
        enabled=bool(enabled),
        status=status,
        agent_id=agent_id,
        created_at=moment,
        last_run_at=None,
        next_run_at=next_at,
        last_status="",
        consecutive_failures=0,
    )


async def list_jobs(
    database_url: str,
    include_cancelled: bool = False,
    agent_id: str | None = None,
) -> list[JobDefinition]:
    """يسرد الوظائف المجدولة (المُلغاة تُخفى افتراضيًا)."""
    conditions: list[str] = []
    params: list[Any] = []
    if not include_cancelled:
        conditions.append("status <> %s")
        params.append(JOB_STATUS_CANCELLED)
    if agent_id:
        conditions.append("agent_id = %s")
        params.append(agent_id)
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    columns = ", ".join(JOB_COLUMNS)
    rows = await _query(
        database_url,
        f"SELECT {columns} FROM bixo_scheduled_jobs{where} ORDER BY created_at DESC",
        tuple(params),
        fetch="all",
    )
    return [JobDefinition.from_row(row) for row in rows or []]


async def get_job(database_url: str, job_id: str) -> JobDefinition | None:
    """يعيد وظيفة واحدة بمعرّفها، أو None إن لم توجد."""
    columns = ", ".join(JOB_COLUMNS)
    row = await _query(
        database_url,
        f"SELECT {columns} FROM bixo_scheduled_jobs WHERE id = %s",
        (job_id,),
        fetch="one",
    )
    return JobDefinition.from_row(row) if row else None


async def set_enabled(
    database_url: str,
    job_id: str,
    enabled: bool,
    now: datetime | None = None,
) -> JobDefinition | None:
    """يفعّل أو يعطّل وظيفة مجدولة، ويعيد حالتها بعد التحديث (أو None إن لم توجد)."""
    job = await get_job(database_url, job_id)
    if job is None:
        return None
    if job.status == JOB_STATUS_CANCELLED:
        raise ValueError("الوظيفة ملغاة؛ لا يمكن تفعيلها")
    moment = now or datetime.now(UTC)
    if enabled:
        next_at = compute_next_run(job.schedule, moment, job.timezone)
        status = JOB_STATUS_ACTIVE
    else:
        next_at = job.next_run_at
        status = JOB_STATUS_PLANNED
    await _query(
        database_url,
        """
        UPDATE bixo_scheduled_jobs
        SET enabled = %s, status = %s, next_run_at = %s
        WHERE id = %s
        """,
        (bool(enabled), status, next_at, job_id),
    )
    job.enabled = bool(enabled)
    job.status = status
    job.next_run_at = next_at
    return job


async def delete_job(database_url: str, job_id: str) -> bool:
    """يلغي وظيفة مجدولة إلغاءً ناعمًا: يضبط الحالة «cancelled» ولا يحذف السجل.

    بقاء السجل مقصود: الأثر الرقابي (من طلب ماذا ومتى وبأي عُقدة) يبقى قابلًا للمراجعة.
    """
    row = await _query(
        database_url,
        """
        UPDATE bixo_scheduled_jobs
        SET enabled = FALSE, status = %s, next_run_at = NULL
        WHERE id = %s AND status <> %s
        RETURNING id
        """,
        (JOB_STATUS_CANCELLED, job_id, JOB_STATUS_CANCELLED),
        fetch="one",
    )
    if not row:
        logger.info("لا يوجد ما يمكن إلغاؤه بالمعرّف %s", job_id)
        return False
    logger.info("أُلغيت وظيفة مجدولة id=%s (إلغاء ناعم، السجل باقٍ)", job_id)
    return True


async def due_jobs(
    database_url: str,
    now: datetime | None = None,
) -> list[JobDefinition]:
    """يعيد الوظائف المستحقة الآن، وقد حُسب موعدها التالي محدّثًا.

    الموعد التالي يُحسَب هنا (بلا كتابة في القاعدة)، والكتابة تحدث في `run_due_jobs` بعد التنفيذ.
    """
    moment = now or datetime.now(UTC)
    columns = ", ".join(JOB_COLUMNS)
    rows = await _query(
        database_url,
        f"""
        SELECT {columns} FROM bixo_scheduled_jobs
        WHERE enabled = TRUE
          AND status = %s
          AND next_run_at IS NOT NULL
          AND next_run_at <= %s
        ORDER BY next_run_at ASC
        """,
        (JOB_STATUS_ACTIVE, moment),
        fetch="all",
    )
    jobs: list[JobDefinition] = []
    for row in rows or []:
        job = JobDefinition.from_row(row)
        try:
            job.next_run_at = compute_next_run(job.schedule, moment, job.timezone)
        except ValueError:
            logger.warning("تعذّر حساب الموعد التالي للوظيفة id=%s", job.id)
        jobs.append(job)
    return jobs


async def _record_run(
    database_url: str,
    job_id: str,
    started_at: datetime,
    finished_at: datetime,
    status: str,
    error: str = "",
) -> None:
    """يسجل محاولة تنفيذ في سجل محاولات المجدول (سجل مشابه بسجل التشغيل)."""
    try:
        await _query(
            database_url,
            """
            INSERT INTO bixo_scheduled_job_runs
                (job_id, started_at, finished_at, status, error, source)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (job_id, started_at, finished_at, status, error[:500], "scheduler"),
        )
    except Exception as exc:  # noqa: BLE001 - تعذّر السجل لا يوقف التنفيذ
        logger.warning("تعذّر تسجيل محاولة التنفيذ للوظيفة id=%s (%s)", job_id, type(exc).__name__)


async def _update_after_run(
    database_url: str,
    job: JobDefinition,
    moment: datetime,
    success: bool,
) -> JobDefinition:
    """يحدّث حالة الوظيفة بعد محاولة تنفيذ (نجاح أم فشل) ويحسب الموعد التالي."""
    if success:
        job.consecutive_failures = 0
        job.last_status = "success"
    else:
        job.consecutive_failures = int(job.consecutive_failures) + 1
        job.last_status = "failed"
    job.last_run_at = moment
    kind, _, _ = validate_schedule(job.schedule)
    if kind == "once":
        job.next_run_at = None
        job.enabled = False
        job.status = JOB_STATUS_COMPLETED
    elif success:
        job.next_run_at = compute_next_run(job.schedule, moment, job.timezone)
    else:
        delay = compute_backoff(job.consecutive_failures)
        job.next_run_at = moment + timedelta(minutes=delay)
    await _query(
        database_url,
        """
        UPDATE bixo_scheduled_jobs
        SET last_run_at = %s, next_run_at = %s, last_status = %s,
            consecutive_failures = %s, enabled = %s, status = %s
        WHERE id = %s
        """,
        (
            job.last_run_at,
            job.next_run_at,
            job.last_status,
            job.consecutive_failures,
            job.enabled,
            job.status,
            job.id,
        ),
    )
    return job


def _estop_enabled() -> bool:
    """هل حالة الإيقاف الطارئ (ESTOP) مفعّلة؟

    عند تعذّر قراءة الحالة يكون المنع هو السلوك الافتراضي (فشل مغلق): الجدولة أوقف أحسن
    من تشغيل غير مقصود.
    """
    try:
        from app import control_plane

        state = control_plane.get_estop_state()
    except Exception as exc:  # noqa: BLE001 - لا بد من الفشل مغلقًا
        logger.warning("تعذّر التحقق من حالة الإيقاف الطارئ؛ تم المنع (%s)", type(exc).__name__)
        return True
    if not isinstance(state, dict):
        logger.warning("حالة الإيقاف الطارئ غير مفهومة؛ تم المنع")
        return True
    return bool(state.get("enabled", False))


async def run_due_jobs(
    database_url: str,
    execute: Callable[[JobDefinition], Any] | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """ينفّذ الوظائف المستحقة عبر دالة التنفيذ الممرَّرة، ويحدّث حالة كل وظيفة.

    **بوابة التنفيذ**: هذا الملف لا ينادي نموذجًا ولا أداة خارجية ولا ينفّذ أمرًا على
    الجهاز. دالة ``execute`` هي التي تستلم الطلب، وهي المسؤولة عن تمريره عبر بوابة الموافقة
    المعتمدة في المشروع. لذلك لا يملك المجدول أي صلاحية تنفيذ مستقلة.

    **الإيقاف الطارئ**: إن كانت حالة ESTOP مفعّلة فلا تبدأ أي وظيفة جديدة إطلاقًا.

    تعيد قائمة نتائج (معرّف الوظيفة، الحالة، نص الخطأ إن وُجد).
    """
    if execute is None or not callable(execute):
        raise ValueError("دالة التنفيذ مطلوبة؛ المجدول لا ينفّذ المهام بنفسه")
    moment = now or datetime.now(UTC)
    if _estop_enabled():
        logger.warning("الإيقاف الطارئ مفعّل؛ لم تبدأ أي وظيفة مجدولة")
        return []
    jobs = await due_jobs(database_url, moment)
    results: list[dict[str, Any]] = []
    for job in jobs:
        started = datetime.now(UTC)
        error = ""
        success = False
        try:
            await execute(job)
            success = True
        except Exception as exc:  # noqa: BLE001 - فشل مهمة واحدة لا يوقف بقيّة المهام
            error = f"{type(exc).__name__}: {exc}"
            logger.warning("فشلت الوظيفة المجدولة id=%s (%s)", job.id, type(exc).__name__)
        finished = datetime.now(UTC)
        await _record_run(database_url, job.id, started, finished, "success" if success else "failed", error)
        await _update_after_run(database_url, job, moment, success)
        results.append({"job_id": job.id, "status": "success" if success else "failed", "error": error})
    return results
