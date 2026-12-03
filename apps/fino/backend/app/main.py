"""نقطة تشغيل FINO — تطبيق FastAPI مع المصادقة والتوثيق."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routers import (
    accounting,
    admin,
    advisory,
    auth,
    catalog,
    pos,
    transactions,
)
from app.core.config import settings
from app.core.errors import FinoError
from app.core.logging_config import configure_logging

logger = logging.getLogger("fino")


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    settings.validate_runtime()
    logger.info("fino.startup", extra={"environment": settings.environment})
    yield
    logger.info("fino.shutdown")


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "نظام محاسبي ونقاط بيع متكامل — قيود مزدوجة، ترحيل محاسبي"
        "، مخزون بالتكلفة المتحركة، تقارير مالية."
    ),
    lifespan=lifespan,
    # التوثيق العام يُعطَّل في الإنتاج لتقليل سطح الهجوم (FINO_EXPOSE_DOCS=true untuk environments المطلوبة)
    docs_url="/docs" if (settings.expose_docs and not settings.is_production) else None,
    redoc_url="/redoc" if (settings.expose_docs and not settings.is_production) else None,
    openapi_url="/openapi.json" if (settings.expose_docs and not settings.is_production) else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(FinoError)
async def fino_error_handler(_: Request, exc: FinoError) -> JSONResponse:
    """كل أخطاء الأعمال تُترجم إلى 400 برسالة عربية واضحة."""
    return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"detail": str(exc)})


@app.get("/health", tags=["الحالة"])
def health() -> dict[str, str]:
    """فحص kesehatan الخدمة (لا يتطلب مصادقة)."""
    return {"status": "ok", "app": "fino", "version": "1.0.0"}


api_prefix = settings.api_prefix
app.include_router(auth.router, prefix=api_prefix)
app.include_router(catalog.accounts_router, prefix=api_prefix)
app.include_router(catalog.partners_router, prefix=api_prefix)
app.include_router(catalog.products_router, prefix=api_prefix)
app.include_router(catalog.categories_router, prefix=api_prefix)
app.include_router(transactions.invoices_router, prefix=api_prefix)
app.include_router(transactions.payments_router, prefix=api_prefix)
app.include_router(accounting.journals_router, prefix=api_prefix)
app.include_router(accounting.periods_router, prefix=api_prefix)
app.include_router(accounting.reports_router, prefix=api_prefix)
app.include_router(accounting.dashboard_router, prefix=api_prefix)
app.include_router(pos.pos_router, prefix=api_prefix)
app.include_router(advisory.router, prefix=api_prefix)
app.include_router(admin.users_router, prefix=api_prefix)
app.include_router(admin.audit_router, prefix=api_prefix)
app.include_router(admin.settings_router, prefix=api_prefix)
