"""خدمة مجلس النقاش بين SIRA وTIRO داخل FINO.

الاستقبال من محرك المجلس في orchestrator، والحساب هنا:
- درجة التوافق بين الوكيلين.
- مواضع الخلاف الصريحة.
- عمر الموجز ودرجة الثقة.

FINO لا يدير المجلس ولا يستدعي الوكلاء: هو يتسلم عناوين ومحتوى
المحاضر ويحوّله إلى مادة استشارية قابلة للقياس.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.advisory import (
    CouncilArgument,
    CouncilBrief,
    CouncilStatus,
    Stance,
)


def _decimal(value, default: Decimal = Decimal("0")) -> Decimal:
    if value is None:
        return default
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (ArithmeticError, ValueError, TypeError):
        # قيمة غير صالحة رقميًا تُعامل كقيمة افتراضية بدل إسقاط الحساب.
        return default


def compute_agreement(brief: CouncilBrief) -> Decimal:
    """درجة توافق من 0 إلى 1: وزن كل موقف يأتي من ثقته في الدليل.

    توافق كامل = كل الحجج في اتجاه واحد. خصام = تقارب القوتين.
    """
    arguments = list(brief.arguments)
    if not arguments:
        return Decimal("0")
    weights = {
        Stance.SUPPORT: Decimal("0"),
        Stance.OPPOSE: Decimal("0"),
        Stance.NEUTRAL: Decimal("0"),
    }
    total = Decimal("0")
    for argument in arguments:
        weight = _decimal(argument.confidence, Decimal("0.5")) + Decimal("0.5")
        stance = argument.stance if argument.stance in weights else Stance.NEUTRAL
        weights[stance] += weight
        total += weight
    if total == 0:
        return Decimal("0")
    dominant = max(weights[Stance.SUPPORT], weights[Stance.OPPOSE])
    score = dominant / total
    return score.quantize(Decimal("0.0001"))


def collect_dissent(brief: CouncilBrief) -> str | None:
    """يجمع المواقف المخالفة للأغلبية بصيغة نصية."""
    arguments = list(brief.arguments)
    if not arguments:
        return None
    support_weight = Decimal("0")
    oppose_weight = Decimal("0")
    for argument in arguments:
        weight = _decimal(argument.confidence, Decimal("0.5")) + Decimal("0.5")
        if argument.stance is Stance.SUPPORT:
            support_weight += weight
        elif argument.stance is Stance.OPPOSE:
            oppose_weight += weight
    if support_weight == oppose_weight:
        lines = ["توزع متساو بين الوكيلين ولا أغلبيّة واضحة."]
        for argument in arguments:
            if argument.stance in {Stance.SUPPORT, Stance.OPPOSE}:
                lines.append(f"- {argument.agent}: {argument.claim}")
        return "\n".join(lines)
    minority = Stance.OPPOSE if support_weight > oppose_weight else Stance.SUPPORT
    lines = []
    for argument in arguments:
        if argument.stance is minority:
            lines.append(f"- {argument.agent}: {argument.claim}")
    return "\n".join(lines) if lines else None


def ingest_brief(db: Session, payload: dict) -> CouncilBrief:
    """يستقبل موجز المجلس من محرك التنسيق ويرسمه في السجل."""
    cycle = payload.get("cycle") or datetime.now(UTC).strftime("%Y-%m-%d")
    brief = CouncilBrief(
        topic=payload.get("topic", "موضوع غير محدد"),
        cycle=cycle,
        status=CouncilStatus.DRAFT,
        sira_summary=payload.get("sira_summary"),
        tiro_summary=payload.get("tiro_summary"),
        synthesis=payload.get("synthesis"),
        dissent=payload.get("dissent"),
        agreement_score=_decimal(payload.get("agreement_score")),
        confidence=_decimal(payload.get("confidence")),
        evidence_count=int(payload.get("evidence_count") or 0),
        rounds=int(payload.get("rounds") or 0),
        source=payload.get("source", "council"),
    )
    expires_at = payload.get("expires_at")
    if expires_at:
        brief.expires_at = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
    db.add(brief)
    db.flush()

    for argument in payload.get("arguments") or []:
        argument = dict(argument)
        raw_stance = argument.get("stance", "neutral")
        stance_value = str(getattr(raw_stance, "value", raw_stance)).lower()
        try:
            stance = Stance(stance_value)
        except ValueError:
            stance = Stance.NEUTRAL
        evidence = argument.get("evidence") or {}
        record = CouncilArgument(
            brief_id=brief.id,
            round_no=int(argument.get("round_no") or 1),
            agent=str(argument.get("agent", "unknown"))[:30],
            stance=stance,
            claim=str(argument.get("claim", "")),
            evidence_url=evidence.get("url"),
            evidence_source=evidence.get("source"),
            confidence=_decimal(argument.get("confidence")),
        )
        db.add(record)
        brief.arguments.append(record)
    db.flush()
    db.refresh(brief)
    return brief


def finalize_brief(db: Session, brief: CouncilBrief) -> CouncilBrief:
    """يحسب التوافق والخلاف ويحدد حالة الموجز."""
    agreement = compute_agreement(brief)
    brief.agreement_score = agreement
    brief.dissent = collect_dissent(brief)
    if agreement >= Decimal("0.75"):
        brief.status = CouncilStatus.CONSENSUS
    elif agreement <= Decimal("0.50"):
        brief.status = CouncilStatus.DISSENT
    else:
        brief.status = CouncilStatus.DRAFT
    db.flush()
    return brief


def brief_to_dict(brief: CouncilBrief) -> dict:
    return {
        "id": brief.id,
        "topic": brief.topic,
        "cycle": brief.cycle,
        "status": brief.status.value,
        "agreement_score": str(brief.agreement_score),
        "confidence": str(brief.confidence),
        "evidence_count": brief.evidence_count,
        "rounds": brief.rounds,
        "sira_summary": brief.sira_summary,
        "tiro_summary": brief.tiro_summary,
        "synthesis": brief.synthesis,
        "dissent": brief.dissent,
        "created_at": brief.created_at.isoformat() if brief.created_at else None,
        "expires_at": brief.expires_at.isoformat() if brief.expires_at else None,
        "arguments": [
            {
                "id": argument.id,
                "round_no": argument.round_no,
                "agent": argument.agent,
                "stance": argument.stance.value,
                "claim": argument.claim,
                "evidence_url": argument.evidence_url,
                "evidence_source": argument.evidence_source,
                "evidence_date": argument.evidence_date.isoformat()
                if argument.evidence_date
                else None,
                "confidence": str(argument.confidence),
            }
            for argument in brief.arguments
        ],
    }


def latest_briefs(db: Session, limit: int = 10) -> list[CouncilBrief]:
    return list(
        db.scalars(
            select(CouncilBrief)
            .order_by(CouncilBrief.created_at.desc())
            .limit(limit)
        ).all()
    )


def to_fino_payload(brief: CouncilBrief) -> str:
    """تسلسل الموجز للإرسال كـ JSON إلى FINO."""
    return json.dumps(brief_to_dict(brief), ensure_ascii=False)
