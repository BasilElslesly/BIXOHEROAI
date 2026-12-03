"""Smart recall: turn a request into the right context pack.

This is the memory behaviour the owner described, implemented as an explicit
pipeline instead of a similarity search over everything:

1. recognise the project the request belongs to,
2. extract the concrete subject (a strategy, a component, a decision),
3. retrieve the past episodes of that subject,
4. extract the errors and the lessons out of those episodes,
5. assemble a context pack for the requesting agent, each fact carrying its
   source, date, confidence and validity, with conflicts flagged,
6. hand the pack over and remember what the new attempt produced.

Every step is deterministic and inspectable, so the pack can be explained
instead of being a black box.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import psycopg

from .store import _row_to_item, normalize

PROJECT_LEXICON: dict[str, tuple[str, ...]] = {
    "trading": (
        "تداول", "استراتيجية", "اسهم", "أسهم", "بورصة", "share", "stock", "signal",
        "average", "moving", "reversal", "portfolio", "technical analysis", "momentum",
        "breakout", "oi", "options", "etf", "م.Load", "محفظة", "تري",
    ),
    "accounting": ("محاسبة", "قيد", "دفتر", "ميزان", "ضريبة", "فاتورة", "accounting", "ledger"),
    "research": ("بحث", "مصادر", "تقرير", "مراجعة", "research", "report", "sources"),
    "automation": ("أتمتة", "تشغيل", "نشر", "workflow", "automation", "deploy", "monitoring"),
    "security": ("أمان", "ثغرة", "حماية", "security", "vulnerability", "ssrf", "xss"),
    "content": ("تصميم", "صورة", "فيديو", "محتوى", "design", "content", "video"),
    "marketing": ("تسويق", "مبيعات", "عملاء", "marketing", "sales", "campaign"),
    "software": ("كود", "برمجة", "خطأ", "اختبار", "bug", "code", "test", "refactor"),
}

STRATEGY_LEXICON: tuple[str, ...] = (
    "moving average", "moving_average", "متوسط مرجح", "المتوسط المتحرك",
    "mean reversion", "ارتداد", "breakout", "اختراق",
    "buy and hold", "الاحتفاظ", "momentum", "زخم", "zigzag", "ذو الذئب",
    "rsi", "macd", "bollinger", "atr", "volume profile",
)

_TOKEN_RE = re.compile(r"[\w؀-ۿ]+", re.UNICODE)


def _tokens(text: str) -> list[str]:
    return [t.casefold() for t in _TOKEN_RE.findall(str(text or ""))]


@dataclass
class RecalledItem:
    id: int
    memory_type: str
    title: str
    content: str
    confidence: str
    validity: str
    source_ref: str
    publisher: str
    observed_at: str
    project: str
    topic_key: str
    source_urls: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    outcome: str = ""
    tags_kind: str = ""
    score: float = 0.0
    why: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "memory_type": self.memory_type,
            "title": self.title,
            "content": self.content[:1200],
            "confidence": self.confidence,
            "validity": self.validity,
            "source_ref": self.source_ref,
            "source_urls": self.source_urls,
            "publisher": self.publisher,
            "observed_at": self.observed_at,
            "project": self.project,
            "topic_key": self.topic_key,
            "tags": self.tags,
            "outcome": self.outcome,
            "kind": self.tags_kind,
            "score": round(self.score, 3),
            "why": self.why,
        }


def identify_project(request: str, hint: str = "") -> tuple[str, list[str]]:
    """Step 1: recognise which project the request belongs to.

    A hint that is one of the known project keys wins. A free-text hint is
    folded into the request instead, so a caller that passes Arabic prose
    still lands on the right project.
    """
    if hint and hint.strip() in PROJECT_LEXICON:
        return hint.strip(), [hint.strip()]
    text = normalize(f"{request} {hint}")
    hits: list[tuple[str, int]] = []
    for project, words in PROJECT_LEXICON.items():
        score = sum(1 for word in words if word in text)
        if score:
            hits.append((project, score))
    if not hits:
        return "", []
    hits.sort(key=lambda item: item[1], reverse=True)
    return hits[0][0], [name for name, _score in hits[:3]]


def extract_subject(request: str, hint: str = "") -> list[str]:
    """Step 2: pull the concrete subject (strategy, component, decision) out."""
    text = normalize(request)
    found = [phrase for phrase in STRATEGY_LEXICON if phrase in text]
    if hint and hint not in found:
        found.append(normalize(hint))
    if found:
        return found
    tokens = [t for t in _tokens(request) if len(t) > 3]
    # Keep the longest, most distinctive tokens: identifier-like words carry
    # more signal than a common word in the middle of the sentence.
    tokens = sorted(dict.fromkeys(tokens), key=lambda token: (-len(token), tokens.index(token)))
    return tokens[:8]


def _overlap_score(query_terms: list[str], item: dict[str, Any]) -> float:
    """Keyword score with a proximity bonus.

    Pure keyword overlap cannot separate two near-identical items, so the
    item that carries the words *where they were asked about* (near the head
    of the content, in the title, or as an adjacent phrase) wins.
    """
    title = normalize(str(item.get("title") or ""))
    content = normalize(str(item.get("content") or ""))
    tags = normalize(" ".join(item.get("tags") or []))
    topic = normalize(str(item.get("topic_key") or ""))
    haystack = normalize(" ".join([title, content, tags, topic]))
    if not haystack:
        return 0.0
    hits = 0
    for term in query_terms:
        if term and term in haystack:
            hits += 1
    score = hits / max(1, len(query_terms))
    if not query_terms:
        return score

    head = content[:120]
    if query_terms[0] and query_terms[0] in head:
        score += 0.25
    for term in query_terms:
        if term and term in title:
            score += 0.15
            break
    # adjacency: two neighbouring query words appearing together
    for first, second in zip(query_terms, query_terms[1:]):
        if first and second and f"{first} {second}" in haystack:
            score += 0.15
            break
    return score


async def _fetch(
    database_url: str,
    *,
    project: str = "",
    memory_type: str = "",
    topic_keys: list[str] | None = None,
    limit: int = 60,
) -> list[dict[str, Any]]:
    clauses: list[str] = ["validity IN ('valid','disputed','pending_review')"]
    params: list[Any] = []
    if project:
        clauses.append("project = %s")
        params.append(project)
    if memory_type:
        clauses.append("memory_type = %s")
        params.append(memory_type)
    if topic_keys:
        clauses.append("topic_key = ANY(%s)")
        params.append(list(topic_keys))
    params.append(max(1, min(int(limit), 300)))
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT * FROM bixo_memory_items WHERE " + " AND ".join(clauses)
            + " ORDER BY observed_at DESC, id DESC LIMIT %s",
            params,
        )
        rows = await cur.fetchall()
    return [_row_to_item(row) for row in rows]


async def recall_context(
    database_url: str,
    request: str,
    *,
    project_hint: str = "",
    subject_hint: str = "",
    assigned_to: str = "",
    task_id: int | None = None,
    per_section: int = 5,
) -> dict[str, Any]:
    """Run the full recall pipeline and return a context pack."""
    project, projects = identify_project(request, project_hint)
    if project_hint and project != project_hint:
        # A hint that is not a known project key may still name a project that
        # actually holds memory (a project created during a past task).
        probe = await _fetch(database_url, project=project_hint, limit=1)
        if probe:
            project = project_hint
            projects = [project_hint]
    subject = extract_subject(request, subject_hint)
    terms = [normalize(term) for term in subject if normalize(term)]

    # The window must be wide enough to reach an older item that matches
    # exactly: a narrow window silently hid the very item the agent asked for.
    episodes_raw = await _fetch(
        database_url, project=project, memory_type="episodic", limit=400
    )
    semantic_raw = await _fetch(
        database_url, project=project, memory_type="semantic", limit=900
    )
    procedural_raw = await _fetch(
        database_url, project=project, memory_type="procedural", limit=300
    )
    working_raw = await _fetch(
        database_url, project=project, memory_type="working", limit=40
    )
    fallback = False
    if not (episodes_raw or semantic_raw or procedural_raw):
        # The project is recognised but holds no memory yet: widen the search
        # instead of answering "nothing known", and say that it was widened.
        episodes_raw = await _fetch(database_url, memory_type="episodic", limit=120)
        semantic_raw = await _fetch(database_url, memory_type="semantic", limit=120)
        procedural_raw = await _fetch(database_url, memory_type="procedural", limit=120)
        working_raw = await _fetch(database_url, memory_type="working", limit=40)
        fallback = True

    def _rank(items: list[dict[str, Any]], why: str) -> list[RecalledItem]:
        scored: list[RecalledItem] = []
        for item in items:
            score = _overlap_score(terms, item)
            tags_hit = any(
                normalize(tag) in terms or any(normalize(tag) in term for term in terms)
                for tag in item.get("tags") or []
            )
            if tags_hit:
                score += 0.5
            if not terms:
                score = 0.1
            scored.append(
                RecalledItem(
                    id=int(item["id"]),
                    memory_type=str(item.get("memory_type") or ""),
                    title=str(item.get("title") or ""),
                    content=str(item.get("content") or ""),
                    confidence=str(item.get("confidence") or "unreviewed"),
                    validity=str(item.get("validity") or "valid"),
                    source_ref=str(item.get("source_ref") or ""),
                    publisher=str(item.get("publisher") or ""),
                    observed_at=str(item.get("observed_at") or ""),
                    project=str(item.get("project") or ""),
                    topic_key=str(item.get("topic_key") or ""),
                    source_urls=list(item.get("source_urls") or []),
                    tags=list(item.get("tags") or []),
                    outcome=str((item.get("metadata") or {}).get("outcome") or ""),
                    tags_kind=str((item.get("metadata") or {}).get("kind") or ""),
                    score=score,
                    why=why,
                )
            )
        # newest first, then best match first (stable two-pass sort)
        scored.sort(key=lambda entry: entry.observed_at, reverse=True)
        scored.sort(key=lambda entry: entry.score, reverse=True)
        return scored

    # Step 3: the past episodes of this subject.
    episodes = _rank(episodes_raw, "past episode of this subject")
    episodes = [episode for episode in episodes if episode.score > 0] or episodes[:per_section]
    episodes = episodes[: max(per_section * 2, per_section)]

    # Step 4: the errors and the lessons learned in those episodes.
    episode_ids = {episode.id for episode in episodes}
    procedural = _rank(procedural_raw, "tested procedure or lesson")
    errors: list[RecalledItem] = []
    lessons: list[RecalledItem] = []
    for entry in procedural:
        text = normalize(entry.content)
        kind = entry.tags_kind.casefold()
        tags = [str(tag).casefold() for tag in entry.tags]
        if kind == "error" or "error" in tags:
            errors.append(entry)
        elif kind == "lesson" or "lesson" in tags:
            lessons.append(entry)
        elif any(word in text for word in ("خطأ", "فشل", "توقف", "error", "failed", "loss", "mistake")):
            errors.append(entry)
        elif any(word in text for word in ("درس", "القاعدة", "lesson", "rule", "instead", "better")):
            lessons.append(entry)
        elif entry.outcome == "failure":
            errors.append(entry)
        else:
            lessons.append(entry)
    semantic = _rank(semantic_raw, "stable fact about this subject")
    working = _rank(working_raw, "context of the current task")

    # Step 6: the linked context. Facts are not islands: the strongest hits
    # are expanded by one hop through the relations between memory items.
    linked: list[dict[str, Any]] = []
    try:
        from .linking import expand_related

        seed_ids = [entry.id for entry in (episodes + lessons + errors + semantic)][:8]
        linked = await expand_related(database_url, seed_ids, limit=12)
    except Exception:  # noqa: BLE001 - the linked context is an enrichment
        linked = []

    conflicts = []
    disputed = [item for item in (episodes + lessons + semantic) if item.validity == "disputed"]
    if disputed:
        conflicts = [
            {
                "topic_key": item.topic_key,
                "item_id": item.id,
                "title": item.title,
                "validity": item.validity,
                "why": "another item of the same topic carries a different claim",
            }
            for item in disputed
        ]

    pack = {
        "request": request,
        "assigned_to": assigned_to,
        "task_id": task_id,
        "step_1_project": {"project": project, "candidates": projects, "widened_search": fallback},
        "step_2_subject": subject,
        "step_3_episodes": [episode.as_dict() for episode in episodes[:per_section]],
        "step_4_lessons": [lesson.as_dict() for lesson in lessons[:per_section]],
        "step_4_errors": [error.as_dict() for error in errors[:per_section]],
        "step_4_facts": [fact.as_dict() for fact in semantic[:per_section]],
        "step_5_working_context": [item.as_dict() for item in working[:per_section]],
        "step_6_linked_context": linked,
        "conflicts": conflicts,
        "episode_ids": sorted(episode_ids),
        "counts": {
            "episodes": len(episodes),
            "lessons": len(lessons),
            "errors": len(errors),
            "facts": len(semantic),
            "working": len(working),
            "linked": len(linked),
        },
    }
    return pack
