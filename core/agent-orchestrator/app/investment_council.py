"""مجلس النقاش بين SIRA وTIRO — محاجة لغوية مُهيكلة.

SIRA يجلب الأدلة الاقتصادية (بمصدرها وتاريخها)، وTIRO يقرأ اثرها على السوق.
المجلس ينص جولات من الحجج المتبادلة ثم يحسب:
- درجة التوافق بين الوكيلين.
- مواضع الخلاف.
- نص تجميعي (synthesis) واضح يقبله المالك.

المجلس لا يرسل أي أمر تداول ولا يلمس جيب المالك. مخرجه موجز استشاري
يُرسَل اختياريًا إلى FINO ليدخل في حزمة القرار.

المرجع: docs/architecture/FINO_ADVISOR_AND_INVESTMENT_COUNCIL_AR.md
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

import httpx

Stance = Literal["support", "oppose", "neutral"]
Agent = Literal["sira", "tiro", "referee"]

SESSION_TTL_SECONDS = 6 * 3600
MAX_CLAIMS = 40
MAX_CHALLENGES = 12


@dataclass
class CouncilClaim:
    """حجة واحدة داخل المجلس."""

    id: str
    agent: str
    stance: Stance
    claim: str
    evidence_url: str | None = None
    evidence_source: str | None = None
    evidence_date: str | None = None
    confidence: float = 0.5
    round_no: int = 1
    challenges: list[dict[str, Any]] = field(default_factory=list)

    def payload(self) -> dict[str, Any]:
        data = asdict(self)
        data["evidence"] = {
            "url": self.evidence_url,
            "source": self.evidence_source,
            "date": self.evidence_date,
        }
        data.pop("evidence_url", None)
        data.pop("evidence_source", None)
        data.pop("evidence_date", None)
        return data


@dataclass
class CouncilSession:
    """جلسة مجلس نقاش واحدة."""

    session_id: str
    topic: str
    cycle: str
    max_rounds: int = 2
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    claims: list[CouncilClaim] = field(default_factory=list)

    def claim(self, claim_id: str) -> CouncilClaim | None:
        for item in self.claims:
            if item.id == claim_id:
                return item
        return None

    def rounds_used(self) -> int:
        if not self.claims:
            return 0
        return max(item.round_no for item in self.claims)


_SESSIONS: dict[str, CouncilSession] = {}


def _purge_expired() -> None:
    now = time.monotonic()
    expired = [
        key
        for key, session in _SESSIONS.items()
        if now - session.created_at_epoch > SESSION_TTL_SECONDS
    ]
    for key in expired:
        _SESSIONS.pop(key, None)


def _register_expiry(session: CouncilSession) -> None:
    session.created_at_epoch = time.monotonic()  # type: ignore[attr-defined]


def open_session(topic: str, cycle: str | None = None, max_rounds: int = 2) -> dict[str, Any]:
    """يفتح جلسة مجلس نقاش جديدة."""
    _purge_expired()
    session_id = uuid.uuid4().hex[:12]
    session = CouncilSession(
        session_id=session_id,
        topic=topic.strip()[:255],
        cycle=cycle or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        max_rounds=max(1, min(int(max_rounds), 5)),
    )
    _register_expiry(session)
    _SESSIONS[session_id] = session
    return {
        "session_id": session_id,
        "topic": session.topic,
        "cycle": session.cycle,
        "max_rounds": session.max_rounds,
        "instructions": (
            "المجموعة الأولى: SIRA يعرض الأدلة الاقتصادية بمصدرها وتاريخها ودرجة الثقة. "
            "المجموعة الثانية: TIRO يقرأ الأثر على السوق والبورصة المصرية مع نقاط الإبطال. "
            "ثم ينقض كل وكيل حجة الاخر ما لم تكن قائمة على دليل. "
            "لا تدّعوا أي أمر تداول ولا تتكلموا عن حساب وسيط."
        ),
        "agents": ["sira", "tiro"],
    }


def get_session(session_id: str) -> CouncilSession:
    _purge_expired()
    session = _SESSIONS.get(session_id)
    if session is None:
        raise ValueError("جلسة المجلس غير موجودة أو انتهت صلاحيتها")
    return session


def submit_claim(
    session_id: str,
    agent: str,
    stance: Stance,
    claim: str,
    evidence_url: str | None = None,
    evidence_source: str | None = None,
    evidence_date: str | None = None,
    confidence: float = 0.5,
    round_no: int | None = None,
) -> dict[str, Any]:
    """تسجيل حجة داخل الجلسة."""
    session = get_session(session_id)
    if agent not in {"sira", "tiro", "referee"}:
        raise ValueError("الوكيل يجب أن يكون sira أو tiro أو referee")
    if stance not in {"support", "oppose", "neutral"}:
        raise ValueError("الموقف يجب أن يكون support أو oppose أو neutral")
    if not claim or len(claim.strip()) < 5:
        raise ValueError("نص الحجة قصير جدا")
    if len(session.claims) >= MAX_CLAIMS:
        raise ValueError("بلغت الحد الأقصى للحجج في الجلسة")
    # الجولة الافتراضية هي الجولة الجارية، والجولات التالية تُحدد صراحة.
    effective_round = round_no or max(1, session.rounds_used())
    if effective_round > session.max_rounds:
        raise ValueError("تجاوزت الحد الأقصى للجولات في هذه الجلسة")
    confidence = max(0.0, min(1.0, float(confidence)))
    record = CouncilClaim(
        id=uuid.uuid4().hex[:10],
        agent=agent,
        stance=stance,
        claim=claim.strip(),
        evidence_url=evidence_url,
        evidence_source=evidence_source,
        evidence_date=evidence_date,
        confidence=confidence,
        round_no=effective_round,
    )
    session.claims.append(record)
    return record.payload()


def challenge_claim(
    session_id: str,
    challenger: str,
    claim_id: str,
    note: str,
) -> dict[str, Any]:
    """نقض حجة: هذا جوهر المحاجة اللغوية بين الوكيلين."""
    session = get_session(session_id)
    target = session.claim(claim_id)
    if target is None:
        raise ValueError("الحجة المستهدفة غير موجودة")
    if challenger not in {"sira", "tiro", "referee"}:
        raise ValueError("الوكيل يجب أن يكون sira أو tiro أو referee")
    if not note or len(note.strip()) < 5:
        raise ValueError("نص النقض قصير جدا")
    if len(target.challenges) >= MAX_CHALLENGES:
        raise ValueError("بلغت الحد الأقصى للنقوضات على هذه الحجة")
    challenge = {
        "challenger": challenger,
        "note": note.strip(),
        "at": datetime.now(timezone.utc).isoformat(),
    }
    target.challenges.append(challenge)
    return {
        "claim_id": target.id,
        "challenges": target.challenges,
        "challenge_count": len(target.challenges),
    }


def _keywords(text: str) -> set[str]:
    tokens = re.findall(r"[\u0600-\u06ffA-Za-z]{4,}", text.lower())
    return {token for token in tokens if token not in {"في", "على", "من", "الى", "الى", "هذا", "التي", "الذي"}}


def detect_conflicts(session: CouncilSession) -> list[dict[str, Any]]:
    """يرصد مواضع التعارض بين حجج الوكيلين على الموضوع نفسه."""
    conflicts: list[dict[str, Any]] = []
    for index, first in enumerate(session.claims):
        for second in session.claims[index + 1 :]:
            if first.agent == second.agent:
                continue
            if first.stance == second.stance:
                continue
            shared = _keywords(first.claim) & _keywords(second.claim)
            if not shared:
                continue
            conflicts.append(
                {
                    "claim_a": first.id,
                    "agent_a": first.agent,
                    "stance_a": first.stance,
                    "claim_b": second.id,
                    "agent_b": second.agent,
                    "stance_b": second.stance,
                    "shared_terms": sorted(shared)[:8],
                    "resolution": "خلاف قائم: يحتاج حكم المالك أو بيانات اضافية",
                }
            )
    return conflicts


def compute_agreement(session: CouncilSession) -> float:
    """نسبة التوافق بين الموقفين مبنية على ثقة كل حجة."""
    if not session.claims:
        return 0.0
    support = sum(
        (item.confidence + 0.5)
        for item in session.claims
        if item.stance == "support"
    )
    oppose = sum(
        (item.confidence + 0.5) for item in session.claims if item.stance == "oppose"
    )
    total = support + oppose
    if total == 0:
        return 0.0
    dominant = max(support, oppose)
    return round(dominant / total, 4)


def build_brief(session: CouncilSession) -> dict[str, Any]:
    """يبني موجز المجلس الجاهز للإرسال إلى FINO."""
    agreement = compute_agreement(session)
    conflicts = detect_conflicts(session)
    evidence_count = sum(
        1 for item in session.claims if item.evidence_url or item.evidence_source
    )
    sira_claims = [item for item in session.claims if item.agent == "sira"]
    tiro_claims = [item for item in session.claims if item.agent == "tiro"]

    def summarize(items: list[CouncilClaim]) -> str:
        if not items:
            return "لا يوجد موقف مسجل."
        lines = [
            f"- ({item.stance}) {item.claim}"
            + (
                f" [المصدر: {item.evidence_source or item.evidence_url}"
                + (f" - {item.evidence_date}]" if item.evidence_date else "]")
                if (item.evidence_source or item.evidence_url)
                else ""
            )
            for item in items
        ]
        return "\n".join(lines)

    dissent_lines: list[str] = []
    for item in session.claims:
        for challenge in item.challenges:
            dissent_lines.append(
                f"- {challenge['challenger']} نقض حجة {item.agent}: {challenge['note']}"
            )
    if not dissent_lines and conflicts:
        dissent_lines.append(
            "- يوجد تعارض بين موقفين دون نقض مباشر؛ يلزم دليل إضافي أو حكم المالك."
        )

    if agreement >= 0.75:
        status = "consensus"
    elif agreement <= 0.5:
        status = "dissent"
    else:
        status = "draft"

    synthesis = (
        f"الموضوع: {session.topic}. "
        f"درجة التوافق بين SIRA وTIRO: {agreement:.2f}. "
        f"عدد الحجج: {len(session.claims)}، عدد الأدلة الموثقة: {evidence_count}. "
        f"مواقف SIRA: {len(sira_claims)}، مواقف TIRO: {len(tiro_claims)}. "
        + (
            "الخلاف قائم؛ لا يوصي المجلس بأي قرار تلقائي."
            if status == "dissent"
            else "المجلس متقارب؛ يبقى القرار النهائي للمالك."
        )
    )

    return {
        "topic": session.topic,
        "cycle": session.cycle,
        "status": status,
        "sira_summary": summarize(sira_claims),
        "tiro_summary": summarize(tiro_claims),
        "synthesis": synthesis,
        "dissent": "\n".join(dissent_lines) if dissent_lines else None,
        "agreement_score": f"{agreement:.4f}",
        "confidence": f"{min(1.0, evidence_count / max(len(session.claims), 1)):.4f}",
        "evidence_count": evidence_count,
        "rounds": session.rounds_used(),
        "source": "council",
        "expires_at": (
            datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        ),
        "arguments": [item.payload() for item in session.claims],
    }


def get_session_brief(session_id: str) -> dict[str, Any]:
    return build_brief(get_session(session_id))


def fino_base_url() -> str:
    return (os.getenv("FINO_BASE_URL") or "http://127.0.0.1:8001").rstrip("/")


def publish_to_fino(brief: dict[str, Any], token: str | None = None) -> dict[str, Any]:
    """يرسل الموجز إلى FINO عبر واجهة الخدمة الداخلية.

    الافتراضي رفض: بدون رمز خدمة لا يُرسل شيء.
    """
    resolved = (token or os.getenv("FINO_INTERNAL_TOKEN") or "").strip()
    if not resolved:
        return {
            "published": False,
            "reason": "FINO_INTERNAL_TOKEN غير مضبوط؛ لم يُرسل أي شيء.",
        }
    url = f"{fino_base_url()}/api/v1/advisory/internal/council-briefs"
    payload = dict(brief)
    payload.pop("arguments", None)
    payload["arguments"] = brief.get("arguments", [])
    try:
        response = httpx.post(
            url,
            json=payload,
            headers={"X-FINO-Internal-Token": resolved},
            timeout=15.0,
        )
    except httpx.HTTPError as exc:
        return {"published": False, "reason": f"تعذر الوصول إلى FINO: {exc.__class__.__name__}"}
    if response.status_code >= 400:
        return {
            "published": False,
            "reason": f"رفض FINO الطلب برمز {response.status_code}",
            "status_code": response.status_code,
        }
    try:
        return {"published": True, "status_code": response.status_code, "brief": response.json()}
    except json.JSONDecodeError:
        return {"published": True, "status_code": response.status_code}


def register_council_tools(agent) -> None:
    """يربط أدوات المجلس بالوكيل (SIRA أو TIRO أو BASILLIO)."""

    agent.tool_plain(
        name="council_open_session",
        description=(
            "افتح جلسة مجلس نقاش بين SIRA وTIRO حول موضوع اقتصادي أو سوقي. "
            "لا ينفذ أي أمر تداول."
        ),
        timeout=10,
    )(open_session)
    agent.tool_plain(
        name="council_submit_claim",
        description=(
            "سجل حجتك في جلسة المجلس مع موقفك (support أو oppose أو neutral)، ونص الحجة، "
            "ومصدر الدليل ورابطه وتاريخه ودرجة ثقتك."
        ),
        timeout=10,
    )(submit_claim)
    agent.tool_plain(
        name="council_challenge_claim",
        description=(
            "انقض حجة موجودة في جلسة المجلس: وضّح سبب النقض والدليل المقابل."
        ),
        timeout=10,
    )(challenge_claim)
    agent.tool_plain(
        name="council_get_brief",
        description=(
            "اعرض الموجز الحالي لجلسة المجلس: التوافق، الخلاف، مواقف الوكيلين والأدلة. "
            "اقرأني الموجز ولا تتخذ قرارا."
        ),
        timeout=10,
    )(get_session_brief)
    agent.tool_plain(
        name="council_publish_to_fino",
        description=(
            "ارسل موجز المجلس إلى FINO ليدخل في حزمة القرار والاستشارات. "
            "لا ينفذ أي عملية مالية، والقرار النهائي للمالك."
        ),
        timeout=25,
    )(publish_to_fino)
