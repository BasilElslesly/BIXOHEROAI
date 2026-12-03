"""مسارات الإدارة: المستخدمون، سجل التدقيق، الإعدادات."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, require_accountant, require_admin
from app.core.security import hash_password
from app.models.accounting import Account
from app.models.system import AuditLog, User
from app.schemas import PasswordReset, UserCreate, UserRead, UserUpdate
from app.services import audit, settings_service

users_router = APIRouter(prefix="/users", tags=["المستخدمون"])
audit_router = APIRouter(prefix="/audit-logs", tags=["سجل التدقيق"])
settings_router = APIRouter(prefix="/settings", tags=["الإعدادات"])


@users_router.get("", response_model=list[UserRead])
def list_users(db: DbSession, user=Depends(require_accountant)) -> list[User]:
    return list(db.scalars(select(User).order_by(User.username)).all())


@users_router.post("", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def create_user(payload: UserCreate, db: DbSession, user=Depends(require_admin)) -> User:
    if db.query(User).filter(User.username == payload.username).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="اسم المستخدم مستخدم بالفعل")
    new_user = User(
        username=payload.username,
        full_name=payload.full_name,
        email=payload.email,
        role=payload.role,
        password_hash=hash_password(payload.password),
    )
    db.add(new_user)
    db.flush()
    audit.record(
        db,
        action="user.create",
        user_id=user.id,
        username=user.username,
        entity_type="user",
        entity_id=new_user.id,
        details={"role": payload.role.value},
    )
    db.commit()
    db.refresh(new_user)
    return new_user


@users_router.patch("/{user_id}", response_model=UserRead)
def update_user(
    user_id: int,
    payload: UserUpdate,
    db: DbSession,
    user=Depends(require_admin),
) -> User:
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="المستخدم غير موجود")
    data = payload.model_dump(exclude_unset=True)
    password = data.pop("password", None)
    for field, value in data.items():
        setattr(target, field, value)
    if password:
        target.password_hash = hash_password(password)
    db.flush()
    audit.record(
        db,
        action="user.update",
        user_id=user.id,
        username=user.username,
        entity_type="user",
        entity_id=target.id,
        details={"fields": sorted(data.keys())},
    )
    db.commit()
    db.refresh(target)
    return target


@users_router.post("/{user_id}/reset-password", response_model=UserRead)
def reset_password(
    user_id: int,
    payload: PasswordReset,
    db: DbSession,
    user=Depends(require_admin),
) -> User:
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="المستخدم غير موجود")
    target.password_hash = hash_password(payload.new_password)
    db.flush()
    audit.record(
        db,
        action="user.reset_password",
        user_id=user.id,
        username=user.username,
        entity_type="user",
        entity_id=target.id,
    )
    db.commit()
    db.refresh(target)
    return target


@audit_router.get("")
def list_audit_logs(
    db: DbSession,
    _: CurrentUser,
    action: str | None = Query(default=None),
    entity_type: str | None = Query(default=None),
    user_id: int | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if user_id is not None:
        stmt = stmt.where(AuditLog.user_id == user_id)
    stmt = stmt.offset(offset).limit(limit)
    rows = db.scalars(stmt).all()
    return [
        {
            "id": row.id,
            "user_id": row.user_id,
            "username": row.username,
            "action": row.action,
            "entity_type": row.entity_type,
            "entity_id": row.entity_id,
            "ip_address": row.ip_address,
            "details": row.details,
            "created_at": row.created_at,
        }
        for row in rows
    ]


@settings_router.get("/account-mapping")
def get_account_mapping(db: DbSession, _: CurrentUser) -> dict:
    return settings_service.get_mapping(db)


@settings_router.put("/account-mapping/{key}")
def set_account_mapping(
    key: str,
    value: str,
    db: DbSession,
    user=Depends(require_admin),
) -> dict:
    """تحديث ربط عملية آلية بحساب — مع التحقق من وجود الحساب وقابليته للترحيل."""
    account = db.query(Account).filter(Account.code == value).first()
    if account is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"لا يوجد حساب بالرمز {value} — الربط إلى حساب غير موجود سيكسر الترحيل",
        )
    if not account.is_postable:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"الحساب {value} غير قابل للترحيل",
        )
    try:
        settings_service.set_mapping_value(db, key, value)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    audit.record(
        db,
        action="settings.update",
        user_id=user.id,
        username=user.username,
        entity_type="setting",
        entity_id=key,
        details={"value": value},
    )
    db.commit()
    return settings_service.get_mapping(db)
