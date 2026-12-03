"""The skill foundry: SIRA turns what it verified into skills other agents use.

A research finding is only useful if it changes how some agent behaves. This
module is the bridge: it takes a *corroborated* finding, writes a reusable
procedure in the skill format the platform validates, and hands the write to
the platform through an injected adapter.

Layer note (ADR-009): ``shared`` may not import ``core`` or ``apps``, so the
write adapter is injected by the orchestrator side
(``core/agent-orchestrator/app/sira_tools.py``). Nothing here bypasses the
platform's validation: the adapter calls ``create_learned_skill`` /
``patch_learned_skill``, which validate, version, back up, and write a ledger
entry.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

#: Adapter signature:
#: (agent_id, name, content, evidence, origin, artifacts) -> dict
SkillWriter = Callable[..., dict]

_SKILL_WRITER: SkillWriter | None = None

#: Skill names must be class-level: lowercase words joined by dashes.
SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+){1,4}$")

MAX_NAME_WORDS = 5


def set_skill_writer(writer: SkillWriter | None) -> None:
    """Inject the platform adapter that stores a validated skill."""
    global _SKILL_WRITER
    _SKILL_WRITER = writer


def skill_writer() -> SkillWriter | None:
    return _SKILL_WRITER


#: A skill names a *method*, not a headline. Topic-specific findings then
#: patch the same method skill (a version bump) instead of piling up new ones.
CAPABILITY_BY_FAMILY = {
    "market": "market-claim-crosscheck",
    "official": "official-statement-verification",
    "technical": "technical-release-comparison",
    "general": "source-crosschecking-procedure",
}

#: Which research family a source category belongs to.
CATEGORY_FAMILY = {
    "official": "official",
    "technology": "technical",
    "research": "technical",
}


#: Each capability is a *method*; findings supply worked examples under it.
CAPABILITY_TITLES = {
    "market-claim-crosscheck": "مطابقة ادعاء السوق مع مصدرين مستقلين",
    "official-statement-verification": "التحقق من البيان الرسمي قبل الاعتماد عليه",
    "technical-release-comparison": "مقارنة الإصدار التقني قبل الترقية",
    "source-crosschecking-procedure": "تشريح المصدر قبل بناء القرار عليه",
}

CAPABILITY_PROCEDURES = {
    "market-claim-crosscheck": [
        "حدّد المؤشر أو السعر والوقت المرجعي بدقة قبل أي رقم.",
        "اسحب القيمة من مصدر بيانات أولي ودوّن وقت السحب.",
        "قارن القيمة مع مصدر ثانٍ مستقل وسجّل أي اختلاف.",
        "لا تدخل القيمة في قرار قابل للتنفيذ قبل توثيق هذه المطابقة.",
    ],
    "official-statement-verification": [
        "حدّد هل المصدر هو المؤسسة نفسها أم ناقل عنها.",
        "اقرأ نص البيان الأصلي لا العنوان الإخباري.",
        "سجّل تاريخ النشر والرقم المرجعي للوثيقة.",
        "قارن مع ناشر مستقل واحد على الأقل قبل تعميم الأثر.",
    ],
    "technical-release-comparison": [
        "اقرأ ملاحظات الإصدار والتغييرات الكاسرة قبل الترقية.",
        "افصل بين ما هو جديد في المنتج وما هو متاح في الإنتاج.",
        "اختبر المسار المتأثر على بيانات اختبار حقيقية قبل الاعتماد.",
        "سجّل ما إذا كانت الترقية توافقية أم تتطلب تكييفًا.",
    ],
    "source-crosschecking-procedure": [
        "افصل بين ما يقوله المصدر وما تستنتجه منه.",
        "اربط كل رقم برابطه وتاريخه.",
        "قلّل وزن المصدر الواحد ولا تبنِ قرارًا عليه وحده.",
    ],
}

CAPABILITY_TRIGGERS = {
    "market-claim-crosscheck": [
        "قبل استخدام أي سعر أو مؤشر في تحليل أو توصية.",
        "عند مراجعة تقرير فيه أرقام سوقية.",
    ],
    "official-statement-verification": [
        "عند بناء قرار على بيان أو إحصاء رسمي.",
        "عند مراجعة مصدر الأخبار الذي ينسب رقمًا لجهة رسمية.",
    ],
    "technical-release-comparison": [
        "قبل ترقية أداة أو نموذج أو مكتبة في مسار الإنتاج.",
        "عند تقييم أداة جديدة لمشروع قائم.",
    ],
    "source-crosschecking-procedure": [
        "عند مراجعة أي ادعاء جديد قبل اعتماده داخليًا.",
        "عند تغذية القاعدة المعرفية بوجد جديد.",
    ],
}


def capability_title(capability: str) -> str:
    return CAPABILITY_TITLES.get(capability, "إجراء معتمد للتحقق من المصادر")


def capability_procedures(capability: str) -> list[str]:
    return list(CAPABILITY_PROCEDURES.get(capability, CAPABILITY_PROCEDURES["source-crosschecking-procedure"]))


def capability_triggers(capability: str) -> list[str]:
    return list(CAPABILITY_TRIGGERS.get(capability, CAPABILITY_TRIGGERS["source-crosschecking-procedure"]))


def family_for(category: str) -> str:
    """Map a source category to the research family that shapes the method."""
    name = (category or "").lower()
    if name.startswith("official_"):
        return "official"
    if name.startswith("technology") or name.startswith("research"):
        return "technical"
    if "market" in name or "trading" in name or "economy" in name or "macro" in name:
        return "market"
    return "general"


def capability_for(category: str) -> str:
    return CAPABILITY_BY_FAMILY.get(family_for(category), CAPABILITY_BY_FAMILY["general"])


@dataclass
class SkillProposal:
    agent_id: str
    name: str
    content: str
    evidence: str
    origin: str = "sira_research"
    reason: str = ""
    capability: str = ""
    artifacts: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "name": self.name,
            "evidence": self.evidence,
            "origin": self.origin,
            "reason": self.reason,
            "capability": self.capability,
            "artifacts": self.artifacts,
        }


def slugify(topic: str, agent_id: str = "") -> str:
    """Turn an Arabic or English topic into a valid skill name.

    The platform only accepts lowercase class-level names, so Arabic topics
    are transliterated by taking their most distinctive Latin token when one
    exists, and otherwise use the agent id plus a stable short hash.
    """
    words = re.findall(r"[A-Za-z0-9]+", topic or "")
    if words:
        base = "-".join(w.lower() for w in words[:MAX_NAME_WORDS])
        base = re.sub(r"-{2,}", "-", base).strip("-")
        if len(base.split("-")) >= 2:
            return base[:60]
    digest = abs(hash((topic or "") + (agent_id or ""))) % 100000
    prefix = re.sub(r"[^a-z0-9]+", "-", (agent_id or "agent").lower()).strip("-")
    return f"{prefix}-research-{digest:05d}"


def build_skill_content(
    *,
    name: str,
    title: str,
    topic: str,
    statement: str,
    procedure: list[str],
    when_to_use: list[str],
    evidence_urls: list[str],
    publishers: list[str],
    confidence: str,
    observed_at: str = "",
    classification: str = "",
    capability: str = "",
) -> str:
    """Compose the skill body in the format the platform validates.

    Deterministic on purpose: the same finding always yields the same skill,
    so a later revision (a new source) becomes a version bump rather than a
    second, competing skill.
    """
    confidence_ar = {
        "verified": "متقاطع",
        "provisional": "مبدئي",
        "unreviewed": "ادعاء (يحتاج تحقق)",
    }.get(str(confidence or ""), str(confidence or "غير مصنّف"))
    effective_procedure = procedure or capability_procedures(capability)
    effective_when = when_to_use or capability_triggers(capability)
    when_lines = "\n".join(f"- {line}" for line in effective_when) or "- عند مواجهة هذا النمط في العمل اليومي."
    steps = "\n".join(f"{index}. {line}" for index, line in enumerate(effective_procedure, start=1))
    sources = "\n".join(f"- {url}" for url in evidence_urls[:6]) or "- لا يوجد رابط محفوظ."
    publishers_line = "، ".join(publishers[:6]) if publishers else "غير محدد"
    classification_line = f"\n\n## التصنيف\n\n- {classification}" if classification else ""
    observed_line = f"\n- تاريخ الرصد: {observed_at}" if observed_at else ""
    return f"""---
name: {name}
description: "{title}"
version: 1.0.0
---

# {title}

## متى تُستخدم

{when_lines}

## الإجراء

{steps}

## القاعدة المستخلصة

{statement}

## مثال مطبق

- الموضوع: {topic}

## الدليل

- مستوى الثقة: {confidence_ar}
- الناشرين: {publishers_line}{observed_line}
{sources}{classification_line}
"""


def propose_skill(
    *,
    agent_id: str,
    topic: str,
    statement: str,
    procedure: list[str],
    when_to_use: list[str],
    evidence_urls: list[str],
    publishers: list[str],
    confidence: str = "provisional",
    observed_at: str = "",
    classification: str = "",
    origin: str = "sira_research",
    title: str = "",
    capability: str = "",
    category: str = "",
) -> SkillProposal:
    """Build a validated skill proposal for one agent."""
    capability = capability or capability_for(category or topic)
    name = slugify(capability, agent_id)
    if not SKILL_NAME_RE.match(name):
        name = slugify(f"{capability} {agent_id}", agent_id)
    clean_title = title.strip()
    capability = capability or capability_for(category or topic)
    content = build_skill_content(
        name=name,
        title=clean_title or capability_title(capability),
        topic=topic,
        statement=statement.strip() or topic,
        procedure=[step for step in procedure if step.strip()],
        when_to_use=[line for line in when_to_use if line.strip()],
        evidence_urls=[url for url in evidence_urls if url],
        publishers=[publisher for publisher in publishers if publisher],
        confidence=confidence,
        observed_at=observed_at,
        classification=classification,
    )
    evidence = (
        "SIRA research: "
        + "; ".join(
            filter(None, [
                f"capability={capability}",
                f"topic={topic}",
                f"confidence={confidence}",
                f"publishers={', '.join(publishers[:4])}",
                f"evidence={evidence_urls[0] if evidence_urls else 'none'}",
            ])
        )
    )
    return SkillProposal(
        agent_id=agent_id,
        name=name,
        content=content,
        evidence=evidence,
        origin=origin,
        capability=capability,
        reason=(
            "من finding متحقق منه داخل دائرة البحث"
            if confidence in {"verified", "provisional"}
            else "من finding غير متحقق — يحتاج مراجعة المالك قبل الاعتماد"
        ),
    )


def publish_skill(proposal: SkillProposal, *, overwrite: bool = False) -> dict[str, Any]:
    """Hand the proposal to the platform adapter (create or patch)."""
    writer = skill_writer()
    if writer is None:
        raise RuntimeError("لا يوجد محوّل مهارات مربوط في طبقة التطبيق.")
    action = "patch" if overwrite else "create"
    result = writer(
        proposal.agent_id,
        proposal.name,
        proposal.content,
        evidence=proposal.evidence,
        origin=proposal.origin,
        artifacts=proposal.artifacts or None,
        action=action,
    )
    return {"proposal": proposal.as_dict(), "result": result, "action": action}


# --------------------------------------------------------------------------- #
# Proposal queue: the shared side records *what* should become a skill; the
# platform side (core) is the only one allowed to write it.
# --------------------------------------------------------------------------- #

#: Which agent a domain's findings belong to. Kept here so both the shared
#: proposal writer and the core publisher agree on the target.
DOMAIN_TO_AGENT = {
    "trading": "tiro",
    "tiro": "tiro",
    "accounting": "fino",
    "fino": "fino",
    "research": "niro",
    "sira": "sira",
    "niro": "niro",
    "general": "bixo",
    "security": "bixo",
    "automation": "basillio",
    "content": "diva",
    "marketing": "diva",
}


class ProposalError(RuntimeError):
    """Raised when a proposal cannot be recorded or read."""


async def ensure_schema(database_url: str) -> None:
    import psycopg

    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """
            CREATE TABLE IF NOT EXISTS sira_skill_proposals (
                id BIGSERIAL PRIMARY KEY,
                agent_id TEXT NOT NULL,
                name TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                topic TEXT NOT NULL DEFAULT '',
                statement TEXT NOT NULL DEFAULT '',
                procedure_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                when_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                evidence_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                publishers_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                confidence TEXT NOT NULL DEFAULT 'provisional',
                capability TEXT NOT NULL DEFAULT '',
                origin TEXT NOT NULL DEFAULT 'sira_research',
                source_ref TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                result JSONB,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                published_at TIMESTAMPTZ
            )
            """
        )
        # ترحيل خفيف: عمود الـcapability أُضيف بعد إنشاء الجدول أول مرة.
        await cur.execute(
            "ALTER TABLE sira_skill_proposals ADD COLUMN IF NOT EXISTS capability TEXT NOT NULL DEFAULT ''"
        )
        await cur.execute(
            """
            CREATE TABLE IF NOT EXISTS sira_skill_publications (
                id BIGSERIAL PRIMARY KEY,
                agent_id TEXT NOT NULL,
                name TEXT NOT NULL,
                path TEXT NOT NULL DEFAULT '',
                sha256 TEXT NOT NULL DEFAULT '',
                action TEXT NOT NULL DEFAULT 'create',
                evidence TEXT NOT NULL DEFAULT '',
                source_ref TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        await conn.commit()


async def record_proposal(
    database_url: str,
    *,
    agent_id: str,
    name: str,
    title: str,
    topic: str,
    statement: str,
    procedure: list[str],
    when_to_use: list[str],
    evidence_urls: list[str],
    publishers: list[str],
    confidence: str,
    origin: str = "sira_research",
    source_ref: str = "",
    capability: str = "",
) -> int:
    """Record a skill proposal for the platform side to publish."""
    import json

    import psycopg

    await ensure_schema(database_url)
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """
            INSERT INTO sira_skill_proposals
                (agent_id, name, title, topic, statement, procedure_json, when_json,
                 evidence_json, publishers_json, confidence, capability, origin, source_ref)
            SELECT %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s, %s, %s
            WHERE NOT EXISTS (
                SELECT 1 FROM sira_skill_proposals
                WHERE agent_id = %s AND name = %s AND status = 'pending'
            )
            RETURNING id
            """,
            (
                agent_id, name, title, topic, statement,
                json.dumps(procedure, ensure_ascii=False),
                json.dumps(when_to_use, ensure_ascii=False),
                json.dumps(evidence_urls, ensure_ascii=False),
                json.dumps(publishers, ensure_ascii=False),
                confidence, capability, origin, source_ref,
                agent_id, name,
            ),
        )
        row = await cur.fetchone()
        await conn.commit()
    return int(row[0]) if row else 0


async def list_pending_proposals(database_url: str, limit: int = 10) -> list[dict[str, Any]]:
    import json

    import psycopg

    await ensure_schema(database_url)
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """SELECT id, agent_id, name, title, topic, statement, procedure_json,
                      when_json, evidence_json, publishers_json, confidence, capability, origin, source_ref
               FROM sira_skill_proposals
               WHERE status = 'pending'
               ORDER BY id ASC LIMIT %s""", (max(1, min(limit, 50)),)
        )
        rows = await cur.fetchall()
    return [
        {
            "id": row[0], "agent_id": row[1], "name": row[2], "title": row[3],
            "topic": row[4], "statement": row[5],
            "procedure": json.loads(row[6]) if isinstance(row[6], str) else (row[6] or []),
            "when_to_use": json.loads(row[7]) if isinstance(row[7], str) else (row[7] or []),
            "evidence_urls": json.loads(row[8]) if isinstance(row[8], str) else (row[8] or []),
            "publishers": json.loads(row[9]) if isinstance(row[9], str) else (row[9] or []),
            "confidence": row[10], "capability": row[11], "origin": row[12], "source_ref": row[13],
        }
        for row in rows
    ]


async def mark_proposal(
    database_url: str,
    proposal_id: int,
    status: str,
    result: dict[str, Any] | None = None,
) -> None:
    import json

    import psycopg

    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """UPDATE sira_skill_proposals
               SET status = %s, result = %s::jsonb,
                   published_at = CASE WHEN %s = 'published' THEN now() ELSE published_at END
               WHERE id = %s""",
            (status, json.dumps(result or {}, ensure_ascii=False), status, proposal_id),
        )
        await conn.commit()
