"""سجل التدقيق — كتابة العمليات الحساسة."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.models.system import AuditLog

logger = logging.getLogger("fino.audit")

# الحقول التي لا تُسجَّل أبدًا حتى لا تتسرّب أسرار أو بيانات حساسة
REDACTED_FIELDS = {"password", "password_hash", "token", "refresh_token", "secret", "secret_key"}


def _redact(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    if not payload:
        return None
    return {key: ("***" if key.lower() in REDACTED_FIELDS else value) for key, value in payload.items()}


def record(
    db: Session,
    *,
    action: str,
    user_id: int | None = None,
    username: str | None = None,
    entity_type: str | None = None,
    entity_id: str | int | None = None,
    ip_address: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """تسجيل عملية في سجل التدقيق (يُلتزم ضمن نفس المعاملة)."""
    entry = AuditLog(
        user_id=user_id,
        username=username,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        ip_address=ip_address,
        details=_redact(details),
    )
    db.add(entry)
    logger.info(
        "audit",
        extra={
            "action": action,
            "entity_type": entity_type,
            "entity_id": entry.entity_id,
            "username": username,
        },
    )
    return entry
