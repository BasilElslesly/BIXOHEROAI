"""لوحة المهام (Kanban) داخل BIXO — يديرها BASILLIO.

المبدأ: البطاقة تسير في مسار واحد واضح ``backlog → doing → review → done``،
ومسار العطل ``blocked`` مسار جانبي لا بديل. لا حذف في أي مكان: الإلغاء يضع
البطاقة في العمود ``cancelled`` ويبقي الأثر والتعليقات للمراجعة.

القواعد الحاكمة (دوال خالصة وقابلة للاختبار بلا I/O):

* ``done`` لا تُنتقل إلا من ``review`` وبحكم مراجعة ``approved`` فقط.
* العودة من ``review`` إلى ``doing`` مسموحة فقط بحكم ``changes`` أو بعد رفع سبب الحظر.
* دخول ``review`` يتطلب مالكًا محددًا للبطاقة.
* البطاقة ``blocked`` ترجع إلى ``doing`` فقط برفع سبب الحطر.
* منطق المراجعة: VIRA يراجع أعمال BIXO، ومراجعة BIXO لأعمال VIRA غير مسموحة
  لأن VIRA وكيل قراءة واستشارة لا ينتج عملًا قابلًا للمراجعة. المراجع الافتراضي
  هو BASILLIO.
* بطاقات TIRO وFINO (عمل مالي) لا تُغلق إلا بموافقة المالك: قرار الموافقة
  والتسجيل يتم في Kibrow خارجي ولا يُنفَّذ تلقائيًا.

الفصل بين «لا يمكن» و«يجب موافقة»: الدوال ترجع رسالة خطأ عربية، ورسائل
الموافقة تبدأ ببادئة ``تحتاج موافقة`` تُميَّز عن رسائل المنع.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import psycopg

__all__ = [
    "AGENTS",
    "CARD_FIELDS",
    "COLUMNS",
    "COLUMN_LABELS",
    "KanbanError",
    "Card",
    "allowed_transitions",
    "approval_gate_message",
    "can_review",
    "classify_error",
    "column_label",
    "create_card",
    "ensure_schema",
    "get_card",
    "heartbeat",
    "is_stale",
    "link_cards",
    "list_cards",
    "list_comments",
    "request_review",
    "submit_review_verdict",
    "transition_card",
    "validate_transition",
    "add_comment",
    "attach_ref",
    "list_refs",
    "APPROVAL_PREFIX",
    "REVIEW_RELATIONS",
    "REVIEW_VERDICTS",
    "FINANCIAL_AGENTS",
]

# وكلاء BIXO المعترف بهم في اللوحة.
AGENTS = (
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

# أعمدة اللوحة. ``cancelled`` عمود إنهاء لا يحذف الأثر.
COLUMNS = ("backlog", "doing", "review", "done", "blocked", "cancelled")

COLUMN_LABELS = {
    "backlog": "قائمة الانتظار",
    "doing": "قيد التنفيذ",
    "review": "قيد المراجعة",
    "done": "منجزة",
    "blocked": "موقوفة",
    "cancelled": "ملغاة",
}

# عمل مالي: الإنجاز يحتاج موافقة المالك.
FINANCIAL_AGENTS = ("tiro", "fino")

REVIEW_VERDICTS = ("approved", "changes")
REVIEW_RELATIONS = ("relates", "blocks", "duplicates")

# بادئة رسائل «يجب موافقة» لتمييزها عن رسائل المنع.
APPROVAL_PREFIX = "تحتاج موافقة"

APPROVED_MESSAGE = (
    "تحتاج موافقة المالك: الإنهاء مسموح فقط لأعمال TIRO وFINO بعد موافقة موثّقة "
    "من المالك؛ لم تُنفَّذ الموافقة تلقائيًا."
)


def column_label(column: str) -> str:
    """العرض العربي لعمود اللوحة."""
    return COLUMN_LABELS.get(column, column)


def classify_error(message: str) -> str:
    """يفرّق بين «لا يمكن» (منع) و«يجب موافقة» (يحتاج قرار المالك)."""
    if message.startswith(APPROVAL_PREFIX):
        return "approval_required"
    return "denied"


class KanbanError(Exception):
    """خطأ لوحة المهام برسالة عربية ونوع واضح."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message
        self.kind = classify_error(message)


@dataclass
class Card:
    """بطاقة مهمة واحدة على لوحة BASILLIO."""

    id: int
    title: str
    body: str = ""
    column: str = "backlog"
    owner_agent: str | None = None
    created_by: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    due_at: datetime | None = None
    tags: list[str] = field(default_factory=list)
    source_ref: str | None = None
    review_verdict: str | None = None
    reviewer_agent: str | None = None
    blocked_reason: str | None = None
    heartbeat_at: datetime | None = None

    @property
    def column_label(self) -> str:
        """اسم العمود بالعربي."""
        return column_label(self.column)

    def to_dict(self) -> dict[str, Any]:
        """تمثيل JSON آمن للأدوات والواجهات."""
        return {
            "id": self.id,
            "title": self.title,
            "body": self.body,
            "column": self.column,
            "column_label": self.column_label,
            "owner_agent": self.owner_agent,
            "created_by": self.created_by,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "due_at": self.due_at.isoformat() if self.due_at else None,
            "tags": list(self.tags),
            "source_ref": self.source_ref,
            "review_verdict": self.review_verdict,
            "reviewer_agent": self.reviewer_agent,
            "blocked_reason": self.blocked_reason,
            "heartbeat_at": self.heartbeat_at.isoformat() if self.heartbeat_at else None,
        }


# أعمدة الجدول بترتيب ثابت: يُستخدم في SELECT وRETURNING ليبقى الربط حتميًا.
CARD_FIELDS = (
    "id",
    "title",
    "body",
    "column",
    "owner_agent",
    "created_by",
    "created_at",
    "updated_at",
    "due_at",
    "tags",
    "source_ref",
    "review_verdict",
    "reviewer_agent",
    "blocked_reason",
    "heartbeat_at",
)

_INSERT_FIELDS = (
    "title",
    "body",
    "column",
    "owner_agent",
    "created_by",
    "due_at",
    "tags",
    "source_ref",
    "reviewer_agent",
)

_UPDATE_FIELDS = (
    "title",
    "body",
    "column",
    "owner_agent",
    "created_by",
    "due_at",
    "tags",
    "source_ref",
    "review_verdict",
    "reviewer_agent",
    "blocked_reason",
    "heartbeat_at",
)


def _now() -> datetime:
    return datetime.now(UTC)


def _tags_out(value: Any) -> list[str]:
    """يقرأ الوسوم من psycopg (قائمة أو نص JSON)."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
    return []


def _tags_in(tags: list[str] | None) -> str:
    return json.dumps([str(tag) for tag in (tags or [])], ensure_ascii=False)


def _row_to_card(row: tuple[Any, ...]) -> Card:
    """يحوّل صف قاعدة بيانات إلى بطاقة (ترتيب الأعمدة ثابت)."""
    data = dict(zip(CARD_FIELDS, row, strict=False))
    return Card(
        id=int(data["id"]),
        title=str(data["title"]),
        body=str(data.get("body") or ""),
        column=str(data.get("column") or "backlog"),
        owner_agent=data.get("owner_agent"),
        created_by=data.get("created_by"),
        created_at=data.get("created_at"),
        updated_at=data.get("updated_at"),
        due_at=data.get("due_at"),
        tags=_tags_out(data.get("tags")),
        source_ref=data.get("source_ref"),
        review_verdict=data.get("review_verdict"),
        reviewer_agent=data.get("reviewer_agent"),
        blocked_reason=data.get("blocked_reason"),
        heartbeat_at=data.get("heartbeat_at"),
    )


# ---------------------------------------------------------------------------
# قواعد خالصة (بلا I/O)
# ---------------------------------------------------------------------------


def allowed_transitions(column: str) -> tuple[str, ...]:
    """الانتقالات المسموحة من عمود معيّن."""
    transitions = {
        "backlog": ("doing", "blocked", "cancelled"),
        "doing": ("review", "blocked", "cancelled"),
        "review": ("done", "doing", "blocked", "cancelled"),
        "done": (),
        "blocked": ("doing", "cancelled"),
        "cancelled": (),
    }
    return transitions.get(column, ())


def can_review(reviewer_agent: str | None, owner_agent: str | None) -> str | None:
    """هل يجوز لهذا المراجع مراجعة عمل هذا المالك؟ ترجع رسالة خطأ أو None."""
    if not reviewer_agent:
        return "لا يوجد مراجع محدد للبطاقة؛ BASILLIO هو المراجع الافتراضي."
    if reviewer_agent not in AGENTS:
        return f"الوكيل «{reviewer_agent}» ليس ضمن وكلاء BIXO."
    if owner_agent and reviewer_agent == owner_agent and reviewer_agent != "basillio":
        return "لا يراجع الوكيل عمله بنفسه؛ يلزم مراجع آخر."
    if reviewer_agent == "bixo" and owner_agent == "vira":
        return (
            "لا يمكن لـ BIXO مراجعة أعمال VIRA؛ VIRA وكيل قراءة واستشارة "
            "لا ينتج عملًا قابلًا للمراجعة."
        )
    return None


def approval_gate_message(
    card: Card,
    target: str,
    actor_agent: str,
    owner_approval_ref: str | None = None,
) -> str | None:
    """رسالة «يجب موافقة» لبطاقات العمل المالي، أو None إن لم تكن هناك حاجة.

    ``owner_approval_ref`` مرجع موافقة المالك المسجّلة (مثل رقم رسالة). وجوده
    معناه أن الموافقة قد حدثت بالفعل وسُجّلت، فيُفتح الباب؛ وغيابه يعني أن
    الإنهاء ممنوع حتى هذه الموافقة.
    """
    if target != "done":
        return None
    if (card.owner_agent or "") not in FINANCIAL_AGENTS:
        return None
    if (owner_approval_ref or "").strip():
        return None
    domain = "trading" if card.owner_agent == "tiro" else "accounting"
    try:
        # app.approval_policy (not app.graph): importing graph here would create
        # the cycle app.agents -> app.kanban_tools -> app.kanban -> app.graph -> app.agents.
        from app.approval_policy import must_require_approval
    except Exception:  # noqa: BLE001 - بوابة الموافقة اختيارية في هذا السياق
        return APPROVED_MESSAGE
    text = f"{card.title}\n{card.body or ''}"
    try:
        risky = bool(must_require_approval(text, domain, card.owner_agent or "bixo"))
    except Exception:  # noqa: BLE001 - الفشل لا يعني الإذن
        risky = False
    if risky:
        return (
            f"{APPROVAL_PREFIX} المالك: نص البطاقة يتضمن فعلًا ماليًا، والإنهاء "
            "مسموح بموافقة موثّقة فقط."
        )
    return APPROVED_MESSAGE


def validate_transition(
    card: Card,
    target: str,
    actor_agent: str,
    note: str = "",
    owner_approval_ref: str | None = None,
) -> str | None:
    """يتحقق من الانتقال: يرجع رسالة خطأ عربية أو None إن كان الانتقال مسموحًا.

    ``note`` توضيح اختياري: تُستخدم إلزاميًا لرفع سبب الحظر (blocked → doing)
    وسبب الإلغاء. ``owner_approval_ref`` مرجع موافقة المالك لبطاقات العمل
    المالي: بدونه يبقى الإنهاء مغلقًا، ومعه يُفتح ويُسجَّل في أثر البطاقة.
    """
    if target not in COLUMNS:
        return f"عمود غير معروف: «{target}»."
    if actor_agent not in AGENTS:
        return f"الوكيل المنفّذ «{actor_agent}» ليس ضمن وكلاء BIXO."

    allowed = allowed_transitions(card.column)
    if target not in allowed:
        allowed_labels = "، ".join(column_label(item) for item in allowed) or "لا شيء"
        return (
            f"لا يمكن نقل البطاقة من «{column_label(card.column)}» إلى "
            f"«{column_label(target)}». المسموح منها: {allowed_labels}."
        )

    if card.column == "review":
        # صلاحية المراجع أولًا: قاعدة الصلاحية تتقدّم على قاعدة الحكم.
        reviewer = card.reviewer_agent or actor_agent
        if target == "doing":
            # عودة العمل بعد حكم «تعديلات مطلوبة»: المالك أو المراجع أو BASILLIO.
            allowed_actors = {reviewer, card.owner_agent, "basillio"}
        else:
            # الإنهاء أو الإيقاف: المراجع المعيّن أو BASILLIO فقط.
            allowed_actors = {reviewer, "basillio"}
        if actor_agent not in allowed_actors:
            return "لا ينفّذ هذا الإجراء إلا المراجع المعيّن أو BASILLIO."
        problem = can_review(reviewer, card.owner_agent)
        if problem:
            return problem

    if target == "done":
        if card.column != "review":
            return "لا يمكن إنهاء بطاقة إلا بعد مرورها بالمراجعة."
        if card.review_verdict != "approved":
            if card.review_verdict == "changes":
                return "بطاقة عليها حكم «تعديلات مطلوبة»؛ لا يمكن إنهاؤها قبل إصلاح العمل."
            return "لا يمكن إنهاء بطاقة قبل اعتماد المراجع لها."

    if card.column == "review" and target == "doing":
        if card.review_verdict != "changes" and not card.blocked_reason:
            return "العودة إلى التنفيذ تحتاج حكم مراجعة «تعديلات مطلوبة» أو رفع سبب الحظر."

    if target == "review" and not card.owner_agent:
        return "لا يمكن طلب مراجعة لبطاقة بلا مالك محدد."

    if target == "blocked" and not (note or "").strip():
        return "وضع البطاقة في «موقوفة» يتطلب ذكر سبب الحطر."

    if card.column == "blocked" and target == "doing":
        if card.blocked_reason and not (note or "").strip():
            return (
                "لا يمكن إعادة بطاقة موقوفة إلى التنفيذ قبل إزالة سبب الحطر "
                "وتوضيح كيف رُفع."
            )

    if target == "cancelled" and not (note or "").strip():
        return "يلزم ذكر سبب الإلغاء؛ الإلغاء لا يحذف البطاقة ولا تاريخها."

    approval = approval_gate_message(card, target, actor_agent, owner_approval_ref)
    if approval:
        return approval

    return None


def is_stale(card: Card, now: datetime, max_hours: int = 24) -> bool:
    """هل النبض قديم؟ (بطاقة متعثرة)."""
    reference = card.heartbeat_at or card.updated_at
    if reference is None:
        return False
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    return (now - reference).total_seconds() > max_hours * 3600


# ---------------------------------------------------------------------------
# الحالة الدائمة
# ---------------------------------------------------------------------------

# كلمة "column" محجوزة في معيار SQL، لذلك نستخدمها مقتبسة في كل استعلام.
_COLUMN_SQL = '"column"'

SCHEMA_SQL = (
    """
    CREATE TABLE IF NOT EXISTS bixo_kanban_cards (
        id BIGSERIAL PRIMARY KEY,
        title TEXT NOT NULL,
        body TEXT NOT NULL DEFAULT '',
        "column" TEXT NOT NULL DEFAULT 'backlog',
        owner_agent TEXT,
        created_by TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        due_at TIMESTAMPTZ,
        tags JSONB NOT NULL DEFAULT '[]'::jsonb,
        source_ref TEXT,
        review_verdict TEXT,
        reviewer_agent TEXT,
        blocked_reason TEXT,
        heartbeat_at TIMESTAMPTZ
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS bixo_kanban_comments (
        id BIGSERIAL PRIMARY KEY,
        card_id BIGINT NOT NULL REFERENCES bixo_kanban_cards(id),
        author_agent TEXT,
        kind TEXT NOT NULL DEFAULT 'comment',
        text TEXT NOT NULL DEFAULT '',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS bixo_kanban_links (
        id BIGSERIAL PRIMARY KEY,
        from_card_id BIGINT NOT NULL REFERENCES bixo_kanban_cards(id),
        to_card_id BIGINT NOT NULL REFERENCES bixo_kanban_cards(id),
        relation TEXT NOT NULL DEFAULT 'relates',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS bixo_kanban_refs (
        id BIGSERIAL PRIMARY KEY,
        card_id BIGINT NOT NULL REFERENCES bixo_kanban_cards(id),
        ref TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS bixo_kanban_cards_column_idx ON bixo_kanban_cards (\"column\")",
    "CREATE INDEX IF NOT EXISTS bixo_kanban_cards_owner_idx ON bixo_kanban_cards (owner_agent)",
    "CREATE INDEX IF NOT EXISTS bixo_kanban_comments_card_idx ON bixo_kanban_comments (card_id)",
)


async def ensure_schema(database_url: str) -> None:
    """ينشئ جداول اللوحة إن لم تكن موجودة (idempotent)."""
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        for statement in SCHEMA_SQL:
            await cur.execute(statement)
        await conn.commit()


def _sql_name(name: str) -> str:
    """اسم عمود SQL مع الاقتباس عند الحاجة."""
    return _COLUMN_SQL if name == "column" else name


def _select_columns() -> str:
    return ", ".join(_sql_name(name) for name in CARD_FIELDS)


async def create_card(
    database_url: str,
    title: str,
    body: str = "",
    owner_agent: str | None = None,
    created_by: str = "basillio",
    column: str = "backlog",
    tags: list[str] | None = None,
    due_at: datetime | None = None,
    source_ref: str | None = None,
    reviewer_agent: str | None = None,
) -> Card:
    """ينشئ بطاقة جديدة على اللوحة."""
    clean_title = (title or "").strip()
    if not clean_title:
        raise KanbanError("عنوان البطاقة مطلوب.")
    if column not in COLUMNS:
        raise KanbanError(f"عمود غير معروف: «{column}».")
    if owner_agent and owner_agent not in AGENTS:
        raise KanbanError(f"الوكيل «{owner_agent}» ليس ضمن وكلاء BIXO.")
    if created_by and created_by not in AGENTS:
        raise KanbanError(f"الوكيل «{created_by}» ليس ضمن وكلاء BIXO.")
    if reviewer_agent and reviewer_agent not in AGENTS:
        raise KanbanError(f"الوكيل «{reviewer_agent}» ليس ضمن وكلاء BIXO.")

    params = (
        clean_title,
        body or "",
        column,
        owner_agent,
        created_by,
        due_at,
        _tags_in(tags),
        source_ref,
        reviewer_agent,
    )
    fields_sql = ", ".join(_sql_name(name) for name in _INSERT_FIELDS)
    placeholders = ", ".join(
        "%s::jsonb" if name == "tags" else "%s" for name in _INSERT_FIELDS
    )
    query = (
        f"INSERT INTO bixo_kanban_cards ({fields_sql}) VALUES ({placeholders}) "
        f"RETURNING {_select_columns()}"
    )
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(query, params)
        row = await cur.fetchone()
        await conn.commit()
    if row is None:
        raise KanbanError("تعذر إنشاء البطاقة.")
    return _row_to_card(tuple(row))


async def list_cards(
    database_url: str,
    column: str | None = None,
    owner: str | None = None,
    limit: int = 100,
) -> list[Card]:
    """يسرد البطاقات مع تصفية اختيارية بالعمود والمالك."""
    query = (
        f"SELECT {_select_columns()} FROM bixo_kanban_cards "
        f"WHERE (%s = '' OR {_COLUMN_SQL} = %s) AND (%s = '' OR owner_agent = %s) "
        "ORDER BY updated_at DESC, id DESC LIMIT %s"
    )
    params = (column or "", column or "", owner or "", owner or "", max(1, min(int(limit), 500)))
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(query, params)
        rows = await cur.fetchall()
    return [_row_to_card(tuple(row)) for row in rows]


async def get_card(database_url: str, card_id: int) -> Card | None:
    """يجلب بطاقة بمعرّفها أو None."""
    query = (
        f"SELECT {_select_columns()} FROM bixo_kanban_cards WHERE id = %s"
    )
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(query, (int(card_id),))
        row = await cur.fetchone()
    if row is None:
        return None
    return _row_to_card(tuple(row))


async def _update_card(
    database_url: str,
    card: Card,
    values: dict[str, Any],
    comment: tuple[str, str, str] | None = None,
) -> Card:
    """يكتب تحديثًا كاملًا للبطاقة ويسجّل تعليقًا اختياريًا."""
    current = {
        "title": card.title,
        "body": card.body,
        "column": card.column,
        "owner_agent": card.owner_agent,
        "created_by": card.created_by,
        "due_at": card.due_at,
        "tags": _tags_in(card.tags),
        "source_ref": card.source_ref,
        "review_verdict": card.review_verdict,
        "reviewer_agent": card.reviewer_agent,
        "blocked_reason": card.blocked_reason,
        "heartbeat_at": card.heartbeat_at,
    }
    current.update(values)
    assignments = ", ".join(
        f"{_sql_name(name)} = %s::jsonb" if name == "tags" else f"{_sql_name(name)} = %s"
        for name in _UPDATE_FIELDS
    )
    params = [current[name] for name in _UPDATE_FIELDS]
    params.append(int(card.id))
    query = (
        f"UPDATE bixo_kanban_cards SET {assignments}, updated_at = now() "
        f"WHERE id = %s RETURNING {_select_columns()}"
    )
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(query, params)
        row = await cur.fetchone()
        if row is None:
            raise KanbanError("البطاقة غير موجودة.")
        if comment is not None:
            await cur.execute(
                "INSERT INTO bixo_kanban_comments (card_id, author_agent, kind, text) "
                "VALUES (%s, %s, %s, %s) RETURNING id",
                (int(card.id), comment[0], comment[1], comment[2]),
            )
            await cur.fetchone()
        await conn.commit()
    return _row_to_card(tuple(row))


async def transition_card(
    database_url: str,
    card_id: int,
    target: str,
    actor_agent: str,
    note: str = "",
    owner_approval_ref: str | None = None,
) -> Card:
    """ينقل بطاقة بين الأعمدة بعد التحقق من القواعد.

    يرفع ``KanbanError`` برسالة عربية إن كان الانتقال غير مسموح.
    """
    card = await get_card(database_url, card_id)
    if card is None:
        raise KanbanError("البطاقة غير موجودة.")
    problem = validate_transition(
        card,
        target,
        actor_agent,
        note=note,
        owner_approval_ref=owner_approval_ref,
    )
    if problem:
        raise KanbanError(problem)

    values: dict[str, Any] = {"column": target}
    if target == "blocked":
        values["blocked_reason"] = note or "سبب غير محدد"
    elif card.column == "blocked" and target == "doing":
        # رفع سبب الحطر: يُمسح السبب ويُسجَّل التوضيح في التعليقات.
        values["blocked_reason"] = None
    if target == "review":
        values["review_verdict"] = None
        # المراجع الافتراضي هو BASILLIO؛ من يطلب المراجعة يحدّد المراجع صراحةً.
        values["reviewer_agent"] = card.reviewer_agent or "basillio"
    if target == "cancelled":
        values["review_verdict"] = card.review_verdict

    comment = (
        actor_agent,
        "transition",
        f"الانتقال من «{column_label(card.column)}» إلى «{column_label(target)}»."
        + (f" السبب: {note}" if (note or "").strip() else "")
        + (
            f" موافقة المالك: {owner_approval_ref}"
            if (owner_approval_ref or "").strip()
            else ""
        ),
    )
    return await _update_card(database_url, card, values, comment=comment)


async def add_comment(
    database_url: str,
    card_id: int,
    author_agent: str,
    text: str,
    kind: str = "comment",
) -> int:
    """يضيف تعليقًا على بطاقة ويعيد معرّفه."""
    clean = (text or "").strip()
    if not clean:
        raise KanbanError("نص التعليق مطلوب.")
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "INSERT INTO bixo_kanban_comments (card_id, author_agent, kind, text) "
            "VALUES (%s, %s, %s, %s) RETURNING id",
            (int(card_id), author_agent, kind, clean),
        )
        row = await cur.fetchone()
        await conn.commit()
    return int(row[0]) if row else 0


async def list_comments(database_url: str, card_id: int) -> list[dict[str, Any]]:
    """يسرد تعليقات بطاقة بترتيب الزمن."""
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT id, card_id, author_agent, kind, text, created_at "
            "FROM bixo_kanban_comments WHERE card_id = %s ORDER BY id ASC",
            (int(card_id),),
        )
        rows = await cur.fetchall()
    return [
        {
            "id": int(row[0]),
            "card_id": int(row[1]),
            "author_agent": row[2],
            "kind": row[3],
            "text": row[4],
            "created_at": row[5].isoformat() if isinstance(row[5], datetime) else row[5],
        }
        for row in rows
    ]


async def request_review(
    database_url: str,
    card_id: int,
    reviewer_agent: str = "basillio",
    actor_agent: str = "basillio",
    note: str = "",
) -> Card:
    """يطلب BASILLIO مراجعة بطاقة (مثل VIRA) وينقلها لعمود المراجعة."""
    card = await get_card(database_url, card_id)
    if card is None:
        raise KanbanError("البطاقة غير موجودة.")
    reviewer = reviewer_agent or "basillio"
    problem = can_review(reviewer, card.owner_agent)
    if problem:
        raise KanbanError(problem)
    problem = validate_transition(card, "review", actor_agent, note=note)
    if problem:
        raise KanbanError(problem)
    values = {
        "column": "review",
        "reviewer_agent": reviewer,
        "review_verdict": None,
    }
    comment = (
        actor_agent,
        "review_request",
        f"طلب مراجعة من «{reviewer}»." + (f" ملاحظة: {note}" if (note or "").strip() else ""),
    )
    return await _update_card(database_url, card, values, comment=comment)


async def submit_review_verdict(
    database_url: str,
    card_id: int,
    reviewer_agent: str,
    verdict: str,
    notes: str = "",
    actor_agent: str | None = None,
) -> Card:
    """يسجّل حكم المراجع (approved/changes) على بطاقة في المراجعة."""
    if verdict not in REVIEW_VERDICTS:
        raise KanbanError("حكم المراجعة يجب أن يكون «approved» أو «changes».")
    card = await get_card(database_url, card_id)
    if card is None:
        raise KanbanError("البطاقة غير موجودة.")
    if card.column != "review":
        raise KanbanError("لا يوجد حكم مراجعة إلا على بطاقة في عمود المراجعة.")
    reviewer = (reviewer_agent or "").strip() or card.reviewer_agent or "basillio"
    if (
        card.reviewer_agent
        and (reviewer_agent or "").strip()
        and reviewer != card.reviewer_agent
        and reviewer != "basillio"
    ):
        raise KanbanError("هذا الحكم ليس من المراجع المعيّن للبطاقة.")
    problem = can_review(reviewer, card.owner_agent)
    if problem:
        raise KanbanError(problem)
    actor = actor_agent or reviewer
    values = {"review_verdict": verdict}
    comment = (
        actor,
        "review_verdict",
        f"حكم المراجعة: {verdict}." + (f" ملاحظات: {notes}" if (notes or "").strip() else ""),
    )
    return await _update_card(database_url, card, values, comment=comment)


async def heartbeat(database_url: str, card_id: int, actor_agent: str = "basillio") -> Card:
    """يحدّث نبض البطاقة (دليل أن العمل ما زال حيًّا)."""
    card = await get_card(database_url, card_id)
    if card is None:
        raise KanbanError("البطاقة غير موجودة.")
    values = {"heartbeat_at": _now()}
    comment = (actor_agent, "heartbeat", "تحديث نبض البطاقة.")
    return await _update_card(database_url, card, values, comment=comment)


async def link_cards(
    database_url: str,
    from_id: int,
    to_id: int,
    relation: str = "relates",
) -> dict[str, Any]:
    """يربط بطاقتين (relates/blocks/duplicates)."""
    if relation not in REVIEW_RELATIONS:
        raise KanbanError("علاقة البطاقات يجب أن تكون relates أو blocks أو duplicates.")
    if int(from_id) == int(to_id):
        raise KanbanError("لا يمكن ربط البطاقة بنفسها.")
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "INSERT INTO bixo_kanban_links (from_card_id, to_card_id, relation) "
            "VALUES (%s, %s, %s) RETURNING id",
            (int(from_id), int(to_id), relation),
        )
        row = await cur.fetchone()
        await conn.commit()
    return {
        "id": int(row[0]) if row else 0,
        "from_card_id": int(from_id),
        "to_card_id": int(to_id),
        "relation": relation,
    }


async def attach_ref(database_url: str, card_id: int, ref: str) -> dict[str, Any]:
    """يربط مرجعًا (رابط/ملف) ببطاقة."""
    clean = (ref or "").strip()
    if not clean:
        raise KanbanError("المرجع مطلوب.")
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "INSERT INTO bixo_kanban_refs (card_id, ref) VALUES (%s, %s) RETURNING id",
            (int(card_id), clean),
        )
        row = await cur.fetchone()
        await conn.commit()
    return {"id": int(row[0]) if row else 0, "card_id": int(card_id), "ref": clean}


async def list_refs(database_url: str, card_id: int) -> list[dict[str, Any]]:
    """يسرد المراجع المرتبطة ببطاقة."""
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT id, card_id, ref, created_at FROM bixo_kanban_refs "
            "WHERE card_id = %s ORDER BY id ASC",
            (int(card_id),),
        )
        rows = await cur.fetchall()
    return [
        {
            "id": int(row[0]),
            "card_id": int(row[1]),
            "ref": row[2],
            "created_at": row[3].isoformat() if isinstance(row[3], datetime) else row[3],
        }
        for row in rows
    ]
