"""مسارات المصادقة: تسجيل الدخول، تحديث الرمز، الخروج."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import DbSession, client_ip, get_current_user
from app.core.config import settings
from app.core.rate_limit import (
    RateLimitExceeded,
    ip_limiter,
    login_limiter,
    should_log_audit,
)
from app.core.security import (
    encode_jwt,
    generate_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.models.system import RefreshToken, User
from app.schemas import LoginRequest, RefreshRequest, TokenPair, UserRead
from app.services import audit

router = APIRouter(prefix="/auth", tags=["المصادقة"])

# تجزئة وهمية تُستخدم لتوحيد زمن الاستجابة عند عدم وجود المستخدم
_DUMMY_HASH = hash_password("fino-dummy-password-for-constant-time-login")


def _issue_tokens(db: Session, user: User, user_agent: str | None) -> TokenPair:
    access_token, expires_in = encode_jwt(
        {"sub": user.username, "role": user.role.value, "type": "access"}
    )
    refresh_token = generate_token(48)
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_token(refresh_token),
            expires_at=datetime.now(UTC)
            + timedelta(days=settings.refresh_token_expire_days),
            user_agent=(user_agent or "")[:200] or None,
        )
    )
    db.commit()
    return TokenPair(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=expires_in,
        user=UserRead.model_validate(user),
    )


def _as_utc(value: datetime) -> datetime:
    """توحيد التوقيت: بعض المحرّكات تخزّن datetime بلا منطقة زمنية."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


@router.post("/login", response_model=TokenPair)
def login(payload: LoginRequest, request: Request, db: DbSession) -> TokenPair:
    """تسجيل الدخول وإصدارpair من التوكنز.

    تُستخدم رسالة واحدة لكل حالات الفشل حتى لا يُستدل على وجود الحساب من اختلاف
    الرسالة (user enumeration)، مع حدّ محاولات مسؤولي عناوين IP بكاء.
    """
    ip = client_ip(request) or "unknown"
    limiter_key = f"{ip}|{payload.username.lower()}"
    ip_key = f"ip|{ip}"
    try:
        login_limiter.check(limiter_key)
        ip_limiter.check(ip_key)
    except RateLimitExceeded as exc:
        # خنق الكتابة: حدث واحد لكل IP في الدقيقة (تفادي إغراق سجل التدقيق)
        if should_log_audit(f"rate_limited|{ip}"):
            audit.record(
                db,
                action="auth.login_rate_limited",
                username=payload.username,
                ip_address=ip,
            )
            db.commit()
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc

    user = db.query(User).filter(User.username == payload.username).first()
    if user is None:
        # تنفيذ تجزئة وهمية لتوحيد زمن الاستجابة ومنع استدلال وجود المستخدم
        verify_password(payload.password, _DUMMY_HASH)
        password_ok = False
    else:
        password_ok = verify_password(payload.password, user.password_hash)

    if user is None or not user.is_active or not password_ok:
        login_limiter.record_failure(limiter_key)
        ip_limiter.record_failure(ip_key)
        audit.record(
            db,
            action="auth.login_failed",
            username=payload.username,
            ip_address=ip,
            details={"reason": "invalid_credentials"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="بيانات الاعتماد غير صحيحة",
        )

    login_limiter.reset(limiter_key)
    ip_limiter.reset(ip_key)
    user.last_login_at = datetime.now(UTC)
    tokens = _issue_tokens(db, user, request.headers.get("user-agent"))
    audit.record(
        db,
        action="auth.login",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
    )
    db.commit()
    return tokens


@router.post("/refresh", response_model=TokenPair)
def refresh(payload: RefreshRequest, request: Request, db: DbSession) -> TokenPair:
    """تدوير رمز التحديث: يُلغى（旧）القديم وتصدر رموز جديدة."""
    token_hash = hash_token(payload.refresh_token)
    stored = db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).first()
    if stored is None or stored.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="رمز التحديث غير صالح")
    if _as_utc(stored.expires_at) < datetime.now(UTC):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="انتهت صلاحية رمز التحديث")

    user = db.get(User, stored.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="الحساب غير صالح")

    stored.revoked_at = datetime.now(UTC)
    tokens = _issue_tokens(db, user, request.headers.get("user-agent"))
    audit.record(
        db,
        action="auth.refresh",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip(request),
    )
    db.commit()
    return tokens


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    db: DbSession,
    payload: RefreshRequest,
) -> None:
    """إبطال رمز التحديث — رمز التحديث مطلوب في جسم الطلب (silence no-op غير مقبول)."""
    refresh_token = payload.refresh_token
    if refresh_token:
        stored = db.query(RefreshToken).filter(RefreshToken.token_hash == hash_token(refresh_token)).first()
        if stored is not None:
            stored.revoked_at = datetime.now(UTC)
            audit.record(
                db,
                action="auth.logout",
                user_id=stored.user_id,
                ip_address=client_ip(request),
            )
            db.commit()


@router.get("/me", response_model=UserRead)
def me(user=Depends(get_current_user)) -> UserRead:
    """بيانات المستخدم الحالي."""
    return UserRead.model_validate(user)
