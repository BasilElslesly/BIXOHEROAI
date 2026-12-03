"""اعتماديات FastAPI: المصادقة والصلاحيات وسجل التدقيق."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import decode_jwt
from app.db.session import get_db
from app.models.system import User, UserRole

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=True)

ROLE_RANK: dict[UserRole, int] = {
    UserRole.VIEWER: 10,
    UserRole.CASHIER: 20,
    UserRole.ACCOUNTANT: 30,
    UserRole.ADMIN: 40,
}


def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    """استخراج المستخدم الحالي من الـ JWT مع التحقق منشاط الحساب."""
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="بيانات الاعتماد غير صالحة",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_jwt(token)
    except ValueError:
        raise credentials_error from None
    if payload.get("type") != "access":
        raise credentials_error
    username = payload.get("sub")
    if not username:
        raise credentials_error
    user = db.query(User).filter(User.username == username).first()
    if user is None or not user.is_active:
        raise credentials_error
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
DbSession = Annotated[Session, Depends(get_db)]


def require_min_role(minimum: UserRole):
    """اعتماد يفرض مستوى صلاحية أدنى."""

    def dependency(current_user: CurrentUser) -> User:
        if ROLE_RANK[current_user.role] < ROLE_RANK[minimum]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"هذه العملية تتطلب صلاحية {minimum.value} أو أعلى",
            )
        return current_user

    return dependency


require_admin = require_min_role(UserRole.ADMIN)
require_accountant = require_min_role(UserRole.ACCOUNTANT)
require_cashier = require_min_role(UserRole.CASHIER)


def client_ip(request: Request) -> str | None:
    """عنوان IP للعميل.

    لا يُقبل X-Forwarded-For إلا عند الوثوق بالوكيل العكسي (FINO_TRUST_PROXY_HEADERS=true)،
    وإلا يمكن انتحال عنوان IP في سجل التدقيق.
    """
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None
