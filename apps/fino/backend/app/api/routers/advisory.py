"""مسارات نطاق الاستشارات: الإشارات، سلسلة الأثر، مجلس النقاش، الأطروحات،
المحافظ الورقية، والمشاريع.

كل ما يخرج من هنا استشارة: لا تنفيذ تداول ولا تحويل مالي.
"""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import select

from app.api.deps import (
    DbSession,
    client_ip,
    require_accountant,
    require_admin,
    require_min_role,
)
from app.core.config import settings
from app.models.advisory import (
    CouncilBrief,
    MacroSignal,
    Portfolio,
    PortfolioPosition,
    Project,
    ThesisStatus,
    TransmissionLink,
)
from app.models.system import UserRole
from app.schemas import (
    CouncilBriefIngest,
    MacroSignalCreate,
    MacroSignalRead,
    PortfolioCreate,
    PortfolioRead,
    PositionCreate,
    PositionRead,
    PositionUpdate,
    ProjectCreate,
    ProjectRead,
    ThesisCreate,
    ThesisDecision,
    ThesisRead,
    TransmissionLinkCreate,
)
from app.services import advisory as advisory_service
from app.services import audit
from app.services import council as council_service

router = APIRouter(prefix="/advisory", tags=["الاستشارات المالية والاستثمارية"])


def require_internal_service(
    x_fino_internal_token: Annotated[str | None, Header(alias="X-FINO-Internal-Token")] = None,
) -> None:
    """حماية مسارات الإدخال الداخلي برمز خدمة من البيئية.

    الافتراضي رفض: إذا لم يُضبط الرمز لا يعمل الإدخال الداخلي إطلاقا.
    """
    expected = (settings.internal_token or "").strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="الإدخال الداخلي معطل: لم يُضبط FINO_INTERNAL_TOKEN",
        )
    if not x_fino_internal_token or not hmac.compare_digest(x_fino_internal_token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="رمز الخدمة الداخلي غير صالح",
        )


# --------------------------------------------------------------- الإشارات
@router.post("/signals", response_model=MacroSignalRead, status_code=status.HTTP_201_CREATED)
def create_signal(
    payload: MacroSignalCreate,
    request: Request,
    db: DbSession,
    user=Depends(require_accountant),
) -> MacroSignal:
    existing = db.scalars(
        select(MacroSignal).where(MacroSignal.code == payload.code)
    ).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="يوجد اشارة بنفس الرمز. حدّث الاشارة الموجودة بدل انشاء نسخة جديدة.",
        )
    signal = MacroSignal(**payload.model_dump())
    db.add(signal)
    db.flush()
    audit.record(
        db,
        action="advisory.signal_create",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
        entity_type="macro_signal",
        entity_id=str(signal.id),
        details={"code": signal.code, "scope": signal.scope.value},
    )
    db.commit()
    db.refresh(signal)
    return signal


@router.get("/signals", response_model=list[MacroSignalRead])
def list_signals(
    db: DbSession,
    scope: str | None = None,
    _user=Depends(require_min_role(UserRole.VIEWER)),
) -> list[MacroSignal]:
    query = select(MacroSignal).order_by(MacroSignal.observed_at.desc())
    if scope:
        query = query.where(MacroSignal.scope == scope)
    return list(db.scalars(query).all())


@router.post("/transmission-links", status_code=status.HTTP_201_CREATED)
def create_transmission_link(
    payload: TransmissionLinkCreate,
    request: Request,
    db: DbSession,
    user=Depends(require_accountant),
) -> dict:
    signal = db.scalars(
        select(MacroSignal).where(MacroSignal.code == payload.signal_code)
    ).first()
    if signal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="الاشارة غير موجودة",
        )
    link = TransmissionLink(
        signal_id=signal.id,
        to_scope=payload.to_scope,
        channel=payload.channel,
        direction=payload.direction,
        elasticity=payload.elasticity,
        lag_days=payload.lag_days,
        note=payload.note,
    )
    db.add(link)
    db.flush()
    audit.record(
        db,
        action="advisory.transmission_link_create",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
        entity_type="transmission_link",
        entity_id=str(link.id),
        details={"signal": signal.code, "to_scope": payload.to_scope.value},
    )
    db.commit()
    return {
        "id": link.id,
        "signal_code": signal.code,
        "to_scope": link.to_scope.value,
        "channel": link.channel,
        "direction": link.direction.value,
        "elasticity": str(link.elasticity),
        "lag_days": link.lag_days,
    }


@router.get("/transmission-chain")
def transmission_chain(
    db: DbSession,
    _user=Depends(require_min_role(UserRole.VIEWER)),
) -> dict:
    """الموقف الاقتصادي المتسلسل: عالمي ← مصر ← البورصة المصرية."""
    return advisory_service.evaluate_transmission_chain(db)


# ----------------------------------------------------------- مجلس النقاش
@router.post(
    "/internal/council-briefs",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_internal_service)],
)
def ingest_council_brief(payload: CouncilBriefIngest, db: DbSession) -> dict:
    """استقبال موجز المجلس من محرك التنسيق. يتقفل برمز الخدمة الداخلي."""
    brief = council_service.ingest_brief(db, payload.model_dump())
    council_service.finalize_brief(db, brief)
    db.commit()
    return council_service.brief_to_dict(brief)


@router.get("/council-briefs")
def list_council_briefs(
    db: DbSession,
    limit: int = 10,
    _user=Depends(require_min_role(UserRole.VIEWER)),
) -> list[dict]:
    return [
        council_service.brief_to_dict(brief)
        for brief in council_service.latest_briefs(db, limit=min(limit, 50))
    ]


@router.get("/council-briefs/{brief_id}")
def get_council_brief(
    brief_id: int,
    db: DbSession,
    _user=Depends(require_min_role(UserRole.VIEWER)),
) -> dict:
    brief = db.get(CouncilBrief, brief_id)
    if brief is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="الموجز غير موجود")
    return council_service.brief_to_dict(brief)


# -------------------------------------------------------------- الأطروحات
@router.post("/theses", response_model=ThesisRead, status_code=status.HTTP_201_CREATED)
def create_thesis(
    payload: ThesisCreate,
    request: Request,
    db: DbSession,
    user=Depends(require_accountant),
) -> dict:
    thesis = advisory_service.create_thesis(
        db,
        title=payload.title,
        rationale=payload.rationale,
        scope=payload.scope,
        risks=payload.risks,
        allocation=payload.allocation,
        confidence=payload.confidence,
        council_brief_id=payload.council_brief_id,
        created_by_id=user.id,
    )
    audit.record(
        db,
        action="advisory.thesis_create",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
        entity_type="advisory_thesis",
        entity_id=str(thesis.id),
        details={"scope": payload.scope, "requires_owner_approval": True},
    )
    db.commit()
    db.refresh(thesis)
    return thesis


@router.get("/theses", response_model=list[ThesisRead])
def list_theses(
    db: DbSession,
    _user=Depends(require_min_role(UserRole.VIEWER)),
) -> list:
    from app.models.advisory import AdvisoryThesis

    return list(
        db.scalars(
            select(AdvisoryThesis).order_by(AdvisoryThesis.created_at.desc()).limit(100)
        ).all()
    )


@router.post("/theses/{thesis_id}/decision", response_model=ThesisRead)
def decide_thesis(
    thesis_id: int,
    payload: ThesisDecision,
    request: Request,
    db: DbSession,
    user=Depends(require_admin),
):
    """قرار المالك على الأطروحة. لا ينفذ FINO اي فعلVars amenities."""
    from app.models.advisory import AdvisoryThesis

    thesis = db.get(AdvisoryThesis, thesis_id)
    if thesis is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="الأطروحة غير موجودة")
    if payload.decision not in {ThesisStatus.APPROVED, ThesisStatus.REJECTED}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="القرار المسموح: approved أو rejected فقط",
        )
    thesis.status = payload.decision
    audit.record(
        db,
        action="advisory.thesis_decision",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
        entity_type="advisory_thesis",
        entity_id=str(thesis.id),
        details={"decision": payload.decision.value, "note": payload.note},
    )
    db.commit()
    db.refresh(thesis)
    return thesis


# -------------------------------------------------------------- المحافظ
@router.post("/portfolios", response_model=PortfolioRead, status_code=status.HTTP_201_CREATED)
def create_portfolio(
    payload: PortfolioCreate,
    request: Request,
    db: DbSession,
    user=Depends(require_accountant),
) -> Portfolio:
    existing = db.scalars(
        select(Portfolio).where(Portfolio.name == payload.name)
    ).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="يوجد محفظة بنفس الاسم",
        )
    portfolio = Portfolio(**payload.model_dump(), is_paper_only=True)
    db.add(portfolio)
    db.flush()
    audit.record(
        db,
        action="advisory.portfolio_create",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
        entity_type="portfolio",
        entity_id=str(portfolio.id),
        details={"name": portfolio.name, "paper_only": True},
    )
    db.commit()
    db.refresh(portfolio)
    return portfolio


@router.get("/portfolios", response_model=list[PortfolioRead])
def list_portfolios(
    db: DbSession,
    _user=Depends(require_min_role(UserRole.VIEWER)),
) -> list[Portfolio]:
    return list(db.scalars(select(Portfolio).order_by(Portfolio.id)).all())


@router.get("/portfolios/{portfolio_id}/valuation")
def portfolio_valuation(
    portfolio_id: int,
    db: DbSession,
    _user=Depends(require_min_role(UserRole.VIEWER)),
) -> dict:
    try:
        return advisory_service.portfolio_valuation(db, portfolio_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/portfolios/{portfolio_id}/positions",
    response_model=PositionRead,
    status_code=status.HTTP_201_CREATED,
)
def create_position(
    portfolio_id: int,
    payload: PositionCreate,
    request: Request,
    db: DbSession,
    user=Depends(require_accountant),
) -> PortfolioPosition:
    portfolio = db.get(Portfolio, portfolio_id)
    if portfolio is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="المحفظة غير موجودة")
    position = PortfolioPosition(
        portfolio_id=portfolio_id,
        symbol=payload.symbol.upper(),
        venue=payload.venue,
        quantity=payload.quantity,
        average_cost=payload.average_cost,
        last_price=payload.last_price,
        price_source=payload.price_source,
        price_at=payload.price_at,
        is_stale_quote=payload.last_price is None,
        notes=payload.notes,
    )
    db.add(position)
    db.flush()
    audit.record(
        db,
        action="advisory.position_create",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
        entity_type="portfolio_position",
        entity_id=str(position.id),
        details={"symbol": position.symbol, "quantity": str(position.quantity)},
    )
    db.commit()
    db.refresh(position)
    return position


@router.patch("/positions/{position_id}", response_model=PositionRead)
def update_position(
    position_id: int,
    payload: PositionUpdate,
    request: Request,
    db: DbSession,
    user=Depends(require_accountant),
) -> PortfolioPosition:
    position = db.get(PortfolioPosition, position_id)
    if position is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="المركز غير موجود")
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(position, field, value)
    if "last_price" in data:
        position.is_stale_quote = data["last_price"] is None
    audit.record(
        db,
        action="advisory.position_update",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
        entity_type="portfolio_position",
        entity_id=str(position.id),
        details={"fields": list(data.keys())},
    )
    db.commit()
    db.refresh(position)
    return position


# -------------------------------------------------------------- المشاريع
@router.post("/projects", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    request: Request,
    db: DbSession,
    user=Depends(require_accountant),
) -> Project:
    existing = db.scalars(select(Project).where(Project.code == payload.code)).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="يوجد مشروع بنفس الرمز",
        )
    data = payload.model_dump()
    codes = data.pop("expense_account_codes", []) or []
    project = Project(**data, expense_account_codes=",".join(codes) if codes else None)
    db.add(project)
    db.flush()
    audit.record(
        db,
        action="advisory.project_create",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
        entity_type="project",
        entity_id=str(project.id),
        details={"code": project.code, "budget": str(project.budget)},
    )
    db.commit()
    db.refresh(project)
    return project


@router.get("/projects", response_model=list[ProjectRead])
def list_projects(
    db: DbSession,
    _user=Depends(require_min_role(UserRole.VIEWER)),
) -> list[Project]:
    return list(db.scalars(select(Project).order_by(Project.id)).all())


@router.get("/projects/{project_id}/performance")
def project_performance(
    project_id: int,
    db: DbSession,
    _user=Depends(require_min_role(UserRole.VIEWER)),
) -> dict:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="المشروع غير موجود")
    return advisory_service.project_performance(db, project)


# -------------------------------------------------------- حزمة القرار
@router.get("/decision-pack")
def decision_pack(
    db: DbSession,
    portfolio: str | None = None,
    _user=Depends(require_min_role(UserRole.VIEWER)),
) -> dict:
    """حزمة قرار تجمع الدفتر والمحفظة وسلسلة الأثر وآخر موجز مجلس."""
    return advisory_service.build_decision_pack(db, portfolio)
