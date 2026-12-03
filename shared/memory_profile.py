"""ملف المستخدم وتجميع الذاكرة وحل التناقضات — داخل Basil Memories.

فكرة من Honcho (NousResearch/Honcho) نُقلت بمفردات BIXO: Honcho يبني
"تمثيل مستخدم" و"استنتاجات" من المحادثات، ويكتشف التعارض بين ما يقوله
المستخدم وما يقوله النموذج. هنا لا توجد قاعدة ذاكرة ثانية: كل شيء يكتب في
`bixo_memories` (Basil Memories) بنفس الجدول ونفس سياسات الحفظ.

المبادئ:
- **لا محو**: الذاكرة المتعارضة لا تُحذف، بل تُعلَّم `superseded` مع
  `superseded_by` في `metadata` ليبقى الأثر الرقابي قابلًا للتدقيق.
- **المالك أبقى من الخوارزمية**: ذكر أكّده المالك (`owner_decision=confirmed`)
  لا يُتعارض تلقائيًا؛ يُعرض كبند قرار للمالك بدل إسقاطه صامتًا.
- **الحتمية**: كل المنطق (تعارض، جمع، ترتيب) حتمي وقابل للاختبار بلا نموذج.
- **العربية أولًا**: التطبيع يوحّد الهمزات والتاء المربوطة والياء، فلا
  يخلق تعارضًا مصطنعًا بين "الرشيد" و"الرشّيد".
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Iterable

import psycopg

# ---------------------------------------------------------------- ثوابت

#: owner's canonical memory scope
OWNER_USER_ID = "basil"

#: memory types that assert a durable, singular fact about the owner.
#: Episodic types (conversation/project) are intentionally excluded: they are
#: supposed to accumulate, and treating them as contradictory would erase
#: history instead of resolving it.
ASSERTIVE_TYPES: frozenset[str] = frozenset(
    {"preference", "fact", "rule", "personal_data", "writing_style"}
)

#: types that participate in consolidation into a higher-level summary.
CONSOLIDABLE_TYPES: frozenset[str] = frozenset(
    {"learning", "project", "preference", "fact", "rule", "writing_style"}
)

#: ranking of trust levels; higher wins a contradiction.
CONFIDENCE_RANK: dict[str, int] = {
    "verified": 6,
    "system_verified": 5,
    "tool_verified": 4,
    "user_confirmed": 3,
    "user_and_assistant_exchange": 2,
    "provisional": 1,
    "unreviewed": 0,
    "flagged_untrusted": -1,
}

VERIFY_RANK: dict[str, int] = {
    "verified": 4,
    "system_verified": 3,
    "tool_verified": 2,
    "corroborated": 1,
}

_ARABIC_DIACRITICS = re.compile("[\u064b-\u0652\u0640]")
_ARABIC_NORMALIZE = {
    "\u0623": "\u0627",
    "\u0625": "\u0627",
    "\u0622": "\u0627",
    "\u0671": "\u0627",
    "\u0649": "\u064a",
    "\u0624": "\u0648",
    "\u0626": "\u064a",
    "\u0629": "\u0647",
}
_WS = re.compile(r"\s+")
_LEADING_DEFINITE = re.compile(r"^ال(?=[\u0621-\u064a]\w{2,})")

#: separators used to split "subject: value" style titles.
_SPLIT_SEPARATORS = ("—", "–", ":", "|", "، ")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def normalize(text: str) -> str:
    """تطبيع عربي/لاتيني للمطابقة: يوحّد الهمزات والتاء المربوطة والياء
    ويزيل التشكيل وعلامة التعريف (ال) حتى لا يولّد تعارضًا مصطنعًا."""
    t = str(text or "").casefold()
    t = _ARABIC_DIACRITICS.sub("", t)
    for src, dst in _ARABIC_NORMALIZE.items():
        t = t.replace(src, dst)
    words = []
    for word in t.split():
        word = _LEADING_DEFINITE.sub("", word) if word.startswith("\u0627\u0644") and len(word) > 4 else word
        words.append(word)
    return _WS.sub(" ", " ".join(words)).strip()


def _normalize_confidence(value: Any) -> str:
    return str(value or "unreviewed").strip().lower()


def confidence_rank(metadata: dict | None) -> int:
    """ترتيب ثقة الصف من `metadata` (الافتراضي: غير مراجَع)."""
    meta = metadata or {}
    return CONFIDENCE_RANK.get(_normalize_confidence(meta.get("confidence")), 0)


def verification_rank(metadata: dict | None) -> int:
    meta = metadata or {}
    return VERIFY_RANK.get(str(meta.get("verification_status") or "").strip().lower(), 0)


def is_owner_confirmed(metadata: dict | None) -> bool:
    """هل أكّد المالك هذا السجل صريحًا؟?"""
    meta = metadata or {}
    return str(meta.get("owner_decision") or "").strip().lower() == "confirmed"


def is_superseded(metadata: dict | None) -> bool:
    meta = metadata or {}
    return str(meta.get("status") or "").strip().lower() == "superseded"


def split_subject_value(title: str, content: str = "", metadata: dict | None = None) -> tuple[str, str]:
    """يستخرج (الموضوع، القيمة) من عنوان ذاكرة.

    - `metadata.subject` / `metadata.value` لهما الأولوية إن وُجدا.
    - وإلا يُقسَّم العنوان عند أول فاصل ("—", "-", ":", "|") فتصير النصف الأول موضوعاً
      والنصف الثاني قيمة.
    - وإلا: الموضوع = العنوان المطبَّع، والقيمة = "" (لا تعارض يمكن استنتاجه).
    """
    meta = metadata or {}
    subject = str(meta.get("subject") or "").strip()
    value = str(meta.get("value") or "").strip()
    if subject and value:
        return subject, value
    raw_title = str(title or "").strip()
    for sep in _SPLIT_SEPARATORS:
        if sep in raw_title:
            head, _, tail = raw_title.partition(sep)
            if head.strip() and tail.strip():
                return head.strip(), tail.strip()
    if not subject:
        subject = raw_title or normalize(content)[:80]
    if not value and subject == raw_title and content:
        # لا فاصل في العنوان: نعتبر أول سطر من المحتوى قيمةً عند وجود سطر واحد.
        first_line = str(content).strip().splitlines()[0] if str(content).strip() else ""
        if first_line and len(first_line) <= 200 and first_line != subject:
            value = first_line
    return subject, value


def conflict_key(memory_type: str, subject: str, metadata: dict | None = None) -> str:
    """مفتاح التجميع: نوع الذاكرة + موضوع مُطبَّع."""
    meta = metadata or {}
    explicit = str(meta.get("subject_key") or "").strip()
    base = normalize(explicit) if explicit else normalize(subject)
    return f"{memory_type}|{base}"


def values_conflict(left: str, right: str) -> bool:
    """هل القيمتان تناقضان فعلًا؟

    - تساوي بعد التطبيع → تكرار لا تعارض.
    - احتواء إحداهما الأخرى → تدقيق (refinement) لا تعارض.
    - غير ذلك → تعارض.
    """
    a, b = normalize(left), normalize(right)
    if not a or not b:
        return False
    if a == b:
        return False
    if a in b or b in a:
        return False
    return True


@dataclass(frozen=True)
class MemoryRow:
    """صف ذاكرة كما يُقرأ من `bixo_memories`."""

    id: int
    user_id: str
    memory_type: str
    title: str
    content: str
    metadata: dict = field(default_factory=dict)
    created_at: datetime | None = None

    @property
    def confidence(self) -> str:
        return _normalize_confidence(self.metadata.get("confidence"))

    @property
    def subject(self) -> str:
        return split_subject_value(self.title, self.content, self.metadata)[0]

    @property
    def value(self) -> str:
        return split_subject_value(self.title, self.content, self.metadata)[1]

    @property
    def key(self) -> str:
        return conflict_key(self.memory_type, self.subject, self.metadata)


@dataclass(frozen=True)
class Conflict:
    """تعارض بين ذاكرتين لنفس الموضوع."""

    key: str
    subject: str
    left: MemoryRow
    right: MemoryRow
    reason: str

    def winner(self) -> MemoryRow:
        """الفائز حتميًا: ثقة أعلى، ثم تحقق أعلى، ثم الأحدث، ثم المعرّف."""
        left, right = self.left, self.right
        left_rank = (confidence_rank(left.metadata), verification_rank(left.metadata))
        right_rank = (confidence_rank(right.metadata), verification_rank(right.metadata))
        if left_rank != right_rank:
            return left if left_rank > right_rank else right
        left_time = left.created_at or datetime.min.replace(tzinfo=UTC)
        right_time = right.created_at or datetime.min.replace(tzinfo=UTC)
        if left_time != right_time:
            return left if left_time > right_time else right
        return left if left.id >= right.id else right

    def loser(self) -> MemoryRow:
        return self.right if self.winner().id == self.left.id else self.left

    def needs_owner_decision(self) -> bool:
        """هل يتعارض التعارض مع تأكيد المالك؟"""
        return is_owner_confirmed(self.left.metadata) or is_owner_confirmed(self.right.metadata)


def detect_contradictions(rows: Iterable[MemoryRow]) -> list[Conflict]:
    """يكشف التعارضات بين الذاكرة لنفس المالك.

    بلا تعديل على الذاكرة: الترجيح حتمي داخل `Conflict`.
    """
    buckets: dict[str, list[MemoryRow]] = {}
    for row in rows:
        if is_superseded(row.metadata):
            continue
        buckets.setdefault(row.key, []).append(row)

    conflicts: list[Conflict] = []
    for key, group in buckets.items():
        if len(group) < 2:
            continue
        group = sorted(group, key=lambda r: r.id)
        for i, left in enumerate(group):
            for right in group[i + 1 :]:
                if not values_conflict(left.value, right.value):
                    continue
                conflicts.append(
                    Conflict(
                        key=key,
                        subject=left.subject,
                        left=left,
                        right=right,
                        reason="تعارض بين قيمتين لنفس الموضوع",
                    )
                )
    return conflicts


def consolidate_groups(
    rows: Iterable[MemoryRow], *, min_group: int = 3
) -> list[dict[str, Any]]:
    """يجمّع الذاكرة المتقاربة مواضيعها في ملخصات أعلى مستوى.

    التجميع حتمي: الموضوع = أول جزء من العنوان قبل الفاصل، والمجموعة
    لا تُبنى إلا بـ `min_group` أعضاء أو أكثر.
    """
    groups: dict[str, list[MemoryRow]] = {}
    for row in rows:
        if row.memory_type not in CONSOLIDABLE_TYPES:
            continue
        if row.metadata.get("consolidated_from"):
            continue  # لا تكرار: ناتج تجميع لا يُجمَّع ثانية
        if is_superseded(row.metadata):
            continue
        topic = normalize(str(row.metadata.get("topic") or row.subject))[:120]
        if not topic:
            continue
        groups.setdefault(f"{row.memory_type}|{topic}", []).append(row)

    summaries: list[dict[str, Any]] = []
    for key, group in sorted(groups.items()):
        if len(group) < min_group:
            continue
        ordered = sorted(group, key=lambda r: (r.created_at or datetime.min.replace(tzinfo=UTC), r.id))
        display_topic = str(ordered[0].metadata.get("topic") or ordered[0].subject).strip()
        source_ids = [r.id for r in ordered]
        titles = [r.title.strip() for r in ordered if r.title.strip()]
        best = max(ordered, key=lambda r: (confidence_rank(r.metadata), verification_rank(r.metadata)))
        summaries.append(
            {
                "key": key,
                "topic": display_topic,
                "memory_type": ordered[0].memory_type,
                "source_ids": source_ids,
                "count": len(ordered),
                "first_seen": (ordered[0].created_at.isoformat() if ordered[0].created_at else None),
                "last_seen": (ordered[-1].created_at.isoformat() if ordered[-1].created_at else None),
                "confidence": best.confidence,
                "titles": titles[:12],
                "source_id": f"consolidated:{hashlib.sha256(key.encode()).hexdigest()[:16]}",
            }
        )
    return summaries


def topic_histogram(rows: Iterable[MemoryRow], *, limit: int = 12) -> list[dict[str, Any]]:
    """تكرار الموضوعات في آخر الذاكرة — صورة سريعة عن اهتمامات المالك."""
    counts: dict[str, int] = {}
    for row in rows:
        if row.memory_type in {"profile", "consolidated"}:
            continue
        topic = normalize(row.subject)[:80]
        if not topic:
            continue
        counts[topic] = counts.get(topic, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    return [{"topic": topic, "count": count} for topic, count in ranked]


def build_profile(
    rows: list[MemoryRow], *, user_id: str = OWNER_USER_ID, now: str | None = None
) -> dict[str, Any]:
    """يبني ملف المستخدم كقاموس مستقر (deterministic) من الذاكرة."""
    preferences = [
        {"title": r.title, "content": r.content[:400], "confidence": r.confidence, "id": r.id}
        for r in rows
        if r.memory_type == "preference" and not is_superseded(r.metadata)
    ]
    style = [
        {"title": r.title, "content": r.content[:400], "id": r.id}
        for r in rows
        if r.memory_type == "writing_style" and not is_superseded(r.metadata)
    ]
    facts = [
        {"title": r.title, "content": r.content[:400], "confidence": r.confidence, "id": r.id}
        for r in rows
        if r.memory_type in {"fact", "personal_data"} and not is_superseded(r.metadata)
    ]
    rules = [
        {"title": r.title, "content": r.content[:400], "id": r.id}
        for r in rows
        if r.memory_type == "rule" and not is_superseded(r.metadata)
    ]
    projects = [
        {"title": r.title, "content": r.content[:400], "id": r.id}
        for r in rows
        if r.memory_type == "project" and not is_superseded(r.metadata)
    ]
    conflicts = detect_contradictions(rows)
    pending = [c for c in conflicts if c.needs_owner_decision()]
    return {
        "user_id": user_id,
        "generated_at": now or _now(),
        "preferences": preferences[:40],
        "writing_style": style[:20],
        "facts": facts[:40],
        "rules": rules[:40],
        "projects": projects[:30],
        "topics": topic_histogram(rows),
        "conflicts": {
            "total": len(conflicts),
            "pending_owner_decision": len(pending),
            "keys": sorted({c.key for c in conflicts})[:20],
        },
        "counts": {
            "rows": len(rows),
            "types": {
                t: sum(1 for r in rows if r.memory_type == t)
                for t in sorted({r.memory_type for r in rows})
            },
        },
    }


# ---------------------------------------------------------------- قاعدة البيانات


def _row_from_record(record: tuple) -> MemoryRow:
    return MemoryRow(
        id=int(record[0]),
        user_id=str(record[1]),
        memory_type=str(record[2]),
        title=str(record[3] or ""),
        content=str(record[4] or ""),
        metadata=dict(record[5] or {}),
        created_at=record[6],
    )


_SELECT = """
    SELECT id, user_id, memory_type, title, content, metadata, created_at
    FROM bixo_memories
    WHERE user_id = %s AND memory_type = ANY(%s)
    ORDER BY id
    LIMIT %s
"""


async def load_memory_rows(
    database_url: str,
    user_id: str = OWNER_USER_ID,
    memory_types: Iterable[str] | None = None,
    *,
    limit: int = 5000,
) -> list[MemoryRow]:
    """يقرأ ذاكرة المالك (قراءة فقط، بلا تعديل)."""
    types = list(memory_types) if memory_types else sorted(
        ASSERTIVE_TYPES | CONSOLIDABLE_TYPES | {"conversation", "knowledge"}
    )
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(_SELECT, (user_id, types, limit))
        records = await cur.fetchall()
    return [_row_from_record(r) for r in records]


async def mark_superseded(
    database_url: str,
    row_id: int,
    winner_id: int,
    *,
    reason: str = "contradiction",
) -> bool:
    """يعلّم ذاكرة متعارضة كـ superseded (بلا حذف) — عملية قابلة للتدقيق."""
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """
            UPDATE bixo_memories
            SET metadata = metadata || %s::jsonb
            WHERE id = %s
              AND COALESCE(metadata->>'status','') <> 'superseded'
            """,
            (
                json.dumps(
                    {
                        "status": "superseded",
                        "superseded_by": int(winner_id),
                        "superseded_reason": reason,
                        "superseded_at": _now(),
                    }
                ),
                int(row_id),
            ),
        )
        await conn.commit()
        return cur.rowcount > 0


async def resolve_contradictions(
    database_url: str,
    user_id: str = OWNER_USER_ID,
    *,
    dry_run: bool = True,
) -> dict[str, Any]:
    """يحل التعارضات بين ذاكرة المالك.

    - التعارض الذي يخالفه تأكيد المالك → يُترك ويُبلّغ كبند قرار.
    - غيره → الذاكرة الأضعف تُعلَّم superseded (بلا حذف).
    - `dry_run=True` (الافتراضي) لا يكتب شيئًا.
    """
    rows = await load_memory_rows(database_url, user_id, ASSERTIVE_TYPES)
    conflicts = detect_contradictions(rows)
    superseded: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    for step in plan_resolution(conflicts):
        if step["action"] == "defer":
            pending.append(
                {
                    "key": step["key"],
                    "subject": step["subject"],
                    "winner_id": step["winner_id"],
                    "loser_id": step["loser_id"],
                    "pending_id": step["pending_id"],
                    "reason": step["reason"],
                }
            )
            continue
        if dry_run:
            superseded.append(
                {
                    "loser_id": step["loser_id"],
                    "winner_id": step["winner_id"],
                    "key": step["key"],
                }
            )
            continue
        changed = await mark_superseded(database_url, step["loser_id"], step["winner_id"])
        superseded.append(
            {
                "loser_id": step["loser_id"],
                "winner_id": step["winner_id"],
                "key": step["key"],
                "applied": changed,
            }
        )
    return {
        "user_id": user_id,
        "dry_run": dry_run,
        "scanned": len(rows),
        "conflicts": len(conflicts),
        "superseded": superseded,
        "pending_owner_decision": pending,
        "at": _now(),
    }


async def upsert_consolidated(
    database_url: str,
    user_id: str,
    summary: dict[str, Any],
) -> int | None:
    """يكتب ملخص التجميع في Basil Memories (idempotent عبر source_id)."""
    content_lines = [
        f"موضوع: {summary['topic']}",
        f"عدد الذاكرة المجمّعة: {summary['count']}",
        f"أول ظهور: {summary.get('first_seen') or 'غير معروف'} — آخر ظهور: {summary.get('last_seen') or 'غير معروف'}",
    ]
    for title in summary.get("titles", []):
        content_lines.append(f"- {title}")
    body = "\n".join(content_lines)
    metadata = {
        "component": "memory_consolidation",
        "consolidated_from": summary["source_ids"],
        "consolidated_types": [summary["memory_type"]],
        "source_id": summary["source_id"],
        "confidence": summary.get("confidence", "unreviewed"),
        "memory_scope": "basil_memories_shared_owner",
        "governed_by": "basillio",
        "recorded_at": _now(),
    }
    title = f"ملخص: {summary['topic']}"[:200]
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        # A partial unique index covers (user_id, memory_type, source_id), so
        # update-then-insert is used instead of ON CONFLICT inference.
        await cur.execute(
            """
            UPDATE bixo_memories
            SET title = %s, content = %s,
                metadata = metadata || %s::jsonb
            WHERE user_id = %s AND memory_type = 'consolidated'
              AND metadata->>'source_id' = %s
            RETURNING id
            """,
            (title, body, json.dumps({"updated_at": _now()}), user_id, summary["source_id"]),
        )
        row = await cur.fetchone()
        if row is None:
            await cur.execute(
                """
                INSERT INTO bixo_memories (user_id, memory_type, title, content, metadata)
                VALUES (%s, 'consolidated', %s, %s, %s)
                RETURNING id
                """,
                (user_id, title, body, json.dumps(metadata)),
            )
            row = await cur.fetchone()
        await conn.commit()
    return int(row[0]) if row else None


async def consolidate_memories(
    database_url: str,
    user_id: str = OWNER_USER_ID,
    *,
    min_group: int = 3,
    dry_run: bool = True,
) -> dict[str, Any]:
    """يجمّع الذاكرة المتقاربة في ذاكرة `consolidated` داخل Basil Memories."""
    rows = await load_memory_rows(database_url, user_id, CONSOLIDABLE_TYPES)
    summaries = consolidate_groups(rows, min_group=min_group)
    written: list[dict[str, Any]] = []
    for summary in summaries:
        entry = {"key": summary["key"], "count": summary["count"], "source_id": summary["source_id"]}
        if not dry_run:
            row_id = await upsert_consolidated(database_url, user_id, summary)
            entry["id"] = row_id
        written.append(entry)
    return {
        "user_id": user_id,
        "dry_run": dry_run,
        "scanned": len(rows),
        "groups": len(summaries),
        "written": written,
        "at": _now(),
    }


async def save_user_profile(
    database_url: str,
    profile: dict[str, Any],
    user_id: str = OWNER_USER_ID,
) -> int:
    """يحفظ ملف المستخدم داخل Basil Memories (نوع `profile`)."""
    body = json.dumps(profile, ensure_ascii=False, indent=2, sort_keys=True)
    metadata = {
        "component": "user_profile",
        "source_id": f"profile:{user_id}",
        "confidence": "unreviewed",
        "memory_scope": "basil_memories_shared_owner",
        "governed_by": "basillio",
        "recorded_at": _now(),
        "generated_at": profile.get("generated_at"),
    }
    title = f"ملف المستخدم: {user_id}"[:200]
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """
            UPDATE bixo_memories
            SET title = %s, content = %s,
                metadata = metadata || %s::jsonb
            WHERE user_id = %s AND memory_type = 'profile'
              AND metadata->>'source_id' = %s
            RETURNING id
            """,
            (
                title,
                body,
                json.dumps({"updated_at": _now()}),
                user_id,
                f"profile:{user_id}",
            ),
        )
        row = await cur.fetchone()
        if row is None:
            await cur.execute(
                """
                INSERT INTO bixo_memories (user_id, memory_type, title, content, metadata)
                VALUES (%s, 'profile', %s, %s, %s)
                RETURNING id
                """,
                (user_id, title, body, json.dumps(metadata)),
            )
            row = await cur.fetchone()
        await conn.commit()
    return int(row[0]) if row else 0


async def load_user_profile(
    database_url: str, user_id: str = OWNER_USER_ID
) -> dict[str, Any] | None:
    """يقرأ ملف المستخدم المحفوظ (None إن لم يوجد)."""
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """
            SELECT content, metadata FROM bixo_memories
            WHERE user_id = %s AND memory_type = 'profile'
              AND metadata->>'source_id' = %s
            LIMIT 1
            """,
            (user_id, f"profile:{user_id}"),
        )
        row = await cur.fetchone()
    if not row:
        return None
    try:
        profile = json.loads(row[0])
    except (TypeError, ValueError):
        return None
    profile.setdefault("user_id", user_id)
    profile["stored_at"] = (row[1] or {}).get("updated_at") or (row[1] or {}).get("recorded_at")
    return profile


async def refresh_user_profile(
    database_url: str,
    user_id: str = OWNER_USER_ID,
    *,
    store: bool = True,
) -> dict[str, Any]:
    """يبني ملف المستخدم من الذاكرة الحالية ويحفظه داخل Basil Memories."""
    rows = await load_memory_rows(database_url, user_id, None)
    profile = build_profile(rows, user_id=user_id)
    if store:
        profile["id"] = await save_user_profile(database_url, profile, user_id)
    return profile


def plan_resolution(
    conflicts: list[Conflict], focus_id: int | None = None
) -> list[dict[str, Any]]:
    """يقرر لكل تعارض: من يبقي، ومن يُعلَّم superseded، ومن ينتظر قرار المالك.

    - تعارض مع ذكر أكّده المالك → `defer`: لا إسقاط، بل عرض قرار.
    - غيره → `supersede`: الذاكرة الأضعف تُعلَّم superseded (بلا حذف).

    `focus_id` يقصر الخطة على تعارضات ذاكرة واحدة.
    """
    plan: list[dict[str, Any]] = []
    for conflict in conflicts:
        if focus_id is not None and focus_id not in (conflict.left.id, conflict.right.id):
            continue
        winner, loser = conflict.winner(), conflict.loser()
        confirmed_ids = {
            r.id for r in (conflict.left, conflict.right) if is_owner_confirmed(r.metadata)
        }
        if confirmed_ids:
            pending = loser.id if loser.id not in confirmed_ids else winner.id
            plan.append(
                {
                    "key": conflict.key,
                    "subject": conflict.subject,
                    "action": "defer",
                    "winner_id": winner.id,
                    "loser_id": loser.id,
                    "pending_id": pending,
                    "reason": "تعارض مع ذكر أكّده المالك — قرار المالك مطلوب",
                }
            )
        else:
            plan.append(
                {
                    "key": conflict.key,
                    "subject": conflict.subject,
                    "action": "supersede",
                    "winner_id": winner.id,
                    "loser_id": loser.id,
                    "pending_id": None,
                    "reason": "الذاكرة الأضعف ثقةً تُعلَّم superseded",
                }
            )
    return plan
