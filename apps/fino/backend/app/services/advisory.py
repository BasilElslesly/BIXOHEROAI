"""خدمات الاستشارة المالية والاستثمارية داخل FINO.

المبادئ:
- الأرقام كلها Decimal، ولا يوجد float في المسار المالي.
- لا تنفيذ لأي عملية تداول أو تحويل: المخرجات توصيات تحتاج موافقة المالك.
- سلسلة الاثر مبنية كرسوم بيانية صريحة: كل استنتاج يحمل دليله.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.accounting import Account, JournalLine
from app.models.advisory import (
    AdvisoryThesis,
    CouncilBrief,
    MacroSignal,
    Portfolio,
    PortfolioPosition,
    Project,
    SignalDirection,
    SignalScope,
    ThesisStatus,
    TransmissionLink,
)
from app.models.party import Invoice

TWO = Decimal("2")

SCOPE_LABEL = {
    SignalScope.GLOBAL: "الاقتصاد العالمي",
    SignalScope.EGYPT: "الاقتصاد المصري",
    SignalScope.EGX: "البورصة المصرية",
}


def _money(value: Decimal) -> str:
    """تقريب المبالغ إلى منزلتين عشريتين."""
    return str(value.quantize(Decimal("0.01")))


def _as_utc(value: datetime | None) -> datetime | None:
    """توحيد التوقيت إلى UTC لأن بعض قواعد البيانات ترجع بدون منطقة زمنية."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _sign(direction: SignalDirection) -> Decimal:
    if direction == SignalDirection.POSITIVE:
        return Decimal("1")
    if direction == SignalDirection.NEGATIVE:
        return Decimal("-1")
    return Decimal("0")


def _zero() -> Decimal:
    return Decimal("0")


def evaluate_transmission_chain(db: Session) -> dict:
    """يبني موقفا اقتصاديا من ثلاث مراحل: عالمي ← مصر ← البورصة المصرية.

    كل خطوة تكمل أثر المرحلة السابقة عبر قنوات مسجلة في الجدول،
    مع اضمحلال الثقة مع كل وصلة ومع مرور الوقت.
    """
    now = datetime.now(UTC)
    signals = list(
        db.scalars(select(MacroSignal).where(MacroSignal.is_active.is_(True))).all()
    )
    links = list(db.scalars(select(TransmissionLink)).all())
    by_signal: dict[int, list[TransmissionLink]] = {}
    for link in links:
        by_signal.setdefault(link.signal_id, []).append(link)

    trail: list[dict] = []
    scores: dict[SignalScope, Decimal] = {
        SignalScope.GLOBAL: _zero(),
        SignalScope.EGYPT: _zero(),
        SignalScope.EGX: _zero(),
    }
    weights: dict[SignalScope, Decimal] = {
        SignalScope.GLOBAL: _zero(),
        SignalScope.EGYPT: _zero(),
        SignalScope.EGX: _zero(),
    }

    for signal in signals:
        if signal.scope is not SignalScope.GLOBAL:
            continue
        observed = _as_utc(signal.observed_at) or now
        age_days = max((now - observed).days, 0)
        decay = Decimal("0.5") ** Decimal(age_days / max(signal.horizon_days, 1))
        impact = _sign(signal.direction) * signal.magnitude * signal.confidence * decay
        scores[SignalScope.GLOBAL] += impact
        weights[SignalScope.GLOBAL] += signal.confidence * decay
        trail.append(
            {
                "signal_code": signal.code,
                "title": signal.title,
                "scope": signal.scope.value,
                "direction": signal.direction.value,
                "impact": str(impact),
                "confidence": str(signal.confidence),
                "source": signal.source_name,
                "source_url": signal.source_url,
                "observed_at": observed.isoformat(),
                "age_days": age_days,
            }
        )
        for link in by_signal.get(signal.id, []):
            # اتجاه الوصلة يصف أثر القناة على النطاق الهدف، فالقناة المفيدة
            # تنقل الأثر بإشارة معاكسة لإشارة المصدر.
            channel_impact = abs(impact) * _sign(link.direction) * link.elasticity
            target = link.to_scope
            scores[target] += channel_impact
            weights[target] += signal.confidence * decay * link.elasticity
            trail.append(
                {
                    "signal_code": signal.code,
                    "title": signal.title,
                    "scope": target.value,
                    "direction": link.direction.value,
                    "channel": link.channel,
                    "lag_days": link.lag_days,
                    "impact": str(channel_impact),
                    "note": link.note,
                }
            )
            if target is SignalScope.EGYPT:
                for egx_link in [x for x in links if x.to_scope is SignalScope.EGX]:
                    egx_impact = (
                        abs(channel_impact) * _sign(egx_link.direction) * egx_link.elasticity
                    )
                    scores[SignalScope.EGX] += egx_impact
                    weights[SignalScope.EGX] += (
                        signal.confidence * decay * link.elasticity * egx_link.elasticity
                    )
                    trail.append(
                        {
                            "signal_code": signal.code,
                            "title": signal.title,
                            "scope": SignalScope.EGX.value,
                            "direction": egx_link.direction.value,
                            "channel": egx_link.channel,
                            "lag_days": link.lag_days + egx_link.lag_days,
                            "impact": str(egx_impact),
                            "note": egx_link.note,
                        }
                    )

    positions = {}
    for scope in (SignalScope.GLOBAL, SignalScope.EGYPT, SignalScope.EGX):
        weight = weights[scope]
        raw = scores[scope] / weight if weight > 0 else _zero()
        bounded = max(Decimal("-1"), min(Decimal("1"), raw))
        label = "سلبي" if bounded < Decimal("-0.15") else ("إيجابي" if bounded > Decimal("0.15") else "محايد")
        positions[scope.value] = {
            "label": SCOPE_LABEL[scope],
            "score": str(bounded.quantize(Decimal("0.0001"))),
            "direction": label,
            "weight": str(weight.quantize(Decimal("0.0001"))),
        }

    return {
        "generated_at": now.isoformat(),
        "signals_count": len(signals),
        "positions": positions,
        "trail": trail,
        "note": (
            "المواقف امتثالا لقواعد مسجلة في transmission_links، مع اضمحلال الثقة بالزمن. "
            "هي قراءة ماكرو-اقتصادية وليست توصية قابلة للتنفيذ."
        ),
    }


def ledger_cash_position(db: Session) -> dict:
    """موضع السيولة من الدفتر نفسه: النقد والبنك والذمم المدينة والديون."""
    accounts = list(db.scalars(select(Account)).all())
    balances: dict[str, Decimal] = {}
    for account in accounts:
        total = _zero()
        for line in db.scalars(
            select(JournalLine).where(JournalLine.account_id == account.id)
        ).all():
            total += (line.debit or Decimal("0")) - (line.credit or Decimal("0"))
        balances[account.code] = total

    # اصطلاح العرض: الأصول موجبة، والخصوم والإيرادات معروضة بقيمتها الطبيعية الموجبة.
    # `balances` نفسه يبقى مدين-eminus-دانن كما في دفتر الأستاذ.
    cash = sum(
        (value for code, value in balances.items() if code in {"1101", "1102"}), _zero()
    )
    receivables = sum(
        (value for code, value in balances.items() if code in {"1201"}), _zero()
    )
    # 2201 ذمم موردين: رصيد دائن naturally سلبي في balances، فيُعرض موجبًا.
    payables = -sum((value for code, value in balances.items() if code in {"2201"}), _zero())
    # 4001 مبيعات (دائن) ناقص 4002 مردودات (مدين) = صافي المبيعات دون ضريبة.
    sales = -sum((value for code, value in balances.items() if code in {"4001"}), _zero())
    returns = sum((value for code, value in balances.items() if code in {"4002"}), _zero())
    net_sales = sales - returns
    # 2301 حُذف مع إزالة الضرائب من النظام؛ لا يوجد حساب ضريبة في دليل الحسابات الافتراضي.
    return {
        "cash_and_bank": str(cash),
        "receivables": str(receivables),
        "payables": str(payables),
        "net_liquidity": str(cash + receivables - payables),
        "revenue_net": str(net_sales),
        "gross_sales": str(sales),
        "returns_net": str(returns),
        "sign_convention": "الأصول والدخل موجبة؛ الالتزامات والإيرادات معروضة بقيمتها الطبيعية الموجبة",
        "account_balances": {code: str(value) for code, value in sorted(balances.items())},
        "source": "دفتر القيود الفعلي في FINO",
    }


def portfolio_valuation(db: Session, portfolio_id: int) -> dict:
    """تقويم المحفظة الورقية مع تمييز الأسعار القديمة ومصدر كل سعر."""
    portfolio = db.get(Portfolio, portfolio_id)
    if portfolio is None:
        raise ValueError("المحفظة غير موجودة")
    positions = list(
        db.scalars(
            select(PortfolioPosition).where(PortfolioPosition.portfolio_id == portfolio_id)
        ).all()
    )
    now = datetime.now(UTC)
    rows = []
    total_cost = _zero()
    total_value = _zero()
    stale_count = 0
    for position in positions:
        cost = position.quantity * position.average_cost
        value = (
            position.quantity * position.last_price
            if position.last_price is not None
            else cost
        )
        pnl = value - cost
        age_hours = None
        if position.price_at is not None:
            price_at = position.price_at
            if price_at.tzinfo is None:
                price_at = price_at.replace(tzinfo=UTC)
            age_hours = round((now - price_at).total_seconds() / 3600, 2)
        is_stale = position.is_stale_quote or (
            age_hours is not None and age_hours > 24
        )
        if is_stale:
            stale_count += 1
        total_cost += cost
        total_value += value
        rows.append(
            {
                "symbol": position.symbol,
                "venue": position.venue,
                "quantity": str(position.quantity),
                "average_cost": str(position.average_cost),
                "last_price": str(position.last_price) if position.last_price is not None else None,
                "price_source": position.price_source,
                "price_at": position.price_at.isoformat() if position.price_at else None,
                "price_age_hours": age_hours,
                "is_stale_quote": is_stale,
                "cost_value": _money(cost),
                "market_value": _money(value),
                "unrealized_pnl": _money(pnl),
            }
        )

    allocation = []
    for row in rows:
        market_value = Decimal(row["market_value"])
        allocation.append(
            {
                "symbol": row["symbol"],
                "venue": row["venue"],
                "weight_percent": str(
                    (
                        (market_value / total_value) * 100
                        if total_value > 0
                        else _zero()
                    ).quantize(Decimal("0.01"))
                ),
            }
        )

    return {
        "portfolio": portfolio.name,
        "currency": portfolio.currency,
        "base_capital": _money(portfolio.base_capital),
        "positions": rows,
        "allocation": allocation,
        "total_cost": _money(total_cost),
        "total_market_value": _money(total_value),
        "total_unrealized_pnl": _money(total_value - total_cost),
        "stale_quotes": stale_count,
        "mode": "PAPER_ONLY",
        "note": (
            "محفظة ورقية داخل FINO. لا اتصال بأي وسيط، ولا اموال حقيقية تتحرك. "
            "الاسعار التي تجاوزت 24 ساعة تُعلَّم كقديمة ولا تُعامل كبيانات لحظية."
        ),
    }


def build_decision_pack(db: Session, portfolio_name: str | None = None) -> dict:
    """حزمة قرار تجمع: الدفتر + المحفظة + سلسلة الأثر + آخر موجز مجلس."""
    portfolio = None
    if portfolio_name:
        portfolio = db.scalars(
            select(Portfolio).where(Portfolio.name == portfolio_name)
        ).first()
    else:
        portfolio = db.scalars(select(Portfolio).order_by(Portfolio.id).limit(1)).first()

    briefs = list(
        db.scalars(
            select(CouncilBrief).order_by(CouncilBrief.created_at.desc()).limit(5)
        ).all()
    )
    theses = list(
        db.scalars(
            select(AdvisoryThesis).order_by(AdvisoryThesis.created_at.desc()).limit(5)
        ).all()
    )
    projects = list(db.scalars(select(Project)).all())

    chain = evaluate_transmission_chain(db)
    cash = ledger_cash_position(db)
    valuation = None
    if portfolio is not None:
        valuation = portfolio_valuation(db, portfolio.id)

    recommendation = _recommendation_from_chain(chain)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "ledger_position": cash,
        "portfolio": valuation,
        "macro_chain": chain,
        "council_briefs": [
            {
                "id": brief.id,
                "topic": brief.topic,
                "cycle": brief.cycle,
                "status": brief.status.value,
                "agreement_score": str(brief.agreement_score),
                "confidence": str(brief.confidence),
                "rounds": brief.rounds,
                "synthesis": brief.synthesis,
                "dissent": brief.dissent,
                "created_at": brief.created_at.isoformat() if brief.created_at else None,
                "expires_at": brief.expires_at.isoformat() if brief.expires_at else None,
            }
            for brief in briefs
        ],
        "projects": [
            {
                "id": project.id,
                "code": project.code,
                "name": project.name,
                "status": project.status.value,
                "budget": str(project.budget),
                "funding_source": project.funding_source,
            }
            for project in projects
        ],
        "open_theses": [
            {
                "id": thesis.id,
                "title": thesis.title,
                "scope": thesis.scope,
                "status": thesis.status.value,
                "confidence": str(thesis.confidence),
                "requires_owner_approval": thesis.requires_owner_approval,
            }
            for thesis in theses
        ],
        "recommendation": recommendation,
        "execution_policy": (
            "هذه حزمة استشارية فقط. لا ينفذ FINO اية عملية تداول او تحويل او تصرف. "
            "كل توصية تحتاج موافقة صريحة من المالك قبل اي فعل."
        ),
    }


def _recommendation_from_chain(chain: dict) -> dict:
    egx = chain["positions"].get("egx", {})
    score = Decimal(egx.get("score", "0"))
    direction = egx.get("direction", "محايد")
    if score > Decimal("0.15"):
        action = (
            "ترجيح التعرض مع حذر شديد بعد فحص اساسي لكل ورقة، "
            "والتراجع عن الدخول عند تحقق اول معيار إبطال"
        )
    elif score < Decimal("-0.15"):
        action = (
            "تقليل التعرض وجمع سيولة بحذر، مع ابقاء الفرص الجاهزة محفوظة بسعر حد"
        )
    else:
        action = "بقاء على الحياد مع ادخار السيولة ورصد المؤشرات قبل القرار"
    return {
        "bias": direction,
        "score": egx.get("score", "0"),
        "action": action,
        "requires_owner_approval": True,
        "basis": "سلسلة الاثر: عالمي ← مصر ← البورصة المصرية",
    }


def create_thesis(
    db: Session,
    *,
    title: str,
    rationale: str,
    scope: str = "portfolio",
    risks: str | None = None,
    allocation: dict | None = None,
    confidence: Decimal = Decimal("0"),
    council_brief_id: int | None = None,
    created_by_id: int | None = None,
) -> AdvisoryThesis:
    thesis = AdvisoryThesis(
        title=title,
        scope=scope,
        rationale=rationale,
        risks=risks,
        allocation=json.dumps(allocation, ensure_ascii=False) if allocation else None,
        confidence=confidence,
        council_brief_id=council_brief_id,
        created_by_id=created_by_id,
        requires_owner_approval=True,
        status=ThesisStatus.DRAFT,
    )
    db.add(thesis)
    db.flush()
    return thesis


def project_performance(db: Session, project: Project) -> dict:
    """يقارن ميزانية المشروع بالصرف الفعلي من الدفتر عبر الحسابات المرتبطة."""
    codes = [
        code.strip()
        for code in (project.expense_account_codes or "").split(",")
        if code.strip()
    ]
    actual = _zero()
    if codes:
        accounts = list(db.scalars(select(Account).where(Account.code.in_(codes))).all())
        for account in accounts:
            for line in db.scalars(
                select(JournalLine).where(JournalLine.account_id == account.id)
            ).all():
                debit = line.debit or Decimal("0")
                credit = line.credit or Decimal("0")
                actual += debit - credit
    invoices = list(db.scalars(select(Invoice)).all())
    revenue = _zero()
    for invoice in invoices:
        revenue += invoice.total if invoice.total is not None else Decimal("0")
    variance = project.budget - actual
    progress = (
        (actual / project.budget * 100) if project.budget > 0 else Decimal("0")
    )
    return {
        "project": project.name,
        "code": project.code,
        "status": project.status.value,
        "budget": str(project.budget),
        "actual_expense": str(actual),
        "variance": str(variance),
        "consumption_percent": str(progress.quantize(Decimal("0.01"))),
        "funding_source": project.funding_source,
        "linked_account_codes": codes,
        "note": (
            "الصرف الفعلي محسوب من الدفتر، واييراد المشروع المفصل غير متاح بعد "
            "لأنه يحتاج وسم الفواتير بالمشروع."
        ),
    }


def expiring_briefs(db: Session) -> list[CouncilBrief]:
    """الموجزات التي انتهت صلاحيتها الزمنية."""
    now = datetime.now(UTC)
    expired = []
    for brief in db.scalars(select(CouncilBrief)).all():
        if brief.expires_at is None:
            continue
        expires_at = brief.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at < now and brief.status.value != "expired":
            expired.append(brief)
    return expired


def next_review_window(days: int = 7) -> datetime:
    return datetime.now(UTC) + timedelta(days=days)
