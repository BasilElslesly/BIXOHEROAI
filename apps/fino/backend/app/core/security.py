"""الأمان: تجزئة كلمات المرور (PBKDF2) و JWT (HS256) وتنفيذ stdlib فقط."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any

from .config import settings

_PBKDF2_ROUNDS = 240_000
_ALGORITHM_TAG = "pbkdf2_sha256"


# ---------------------------------------------------------------- كلمات المرور
def hash_password(password: str, *, salt: bytes | None = None) -> str:
    """تجزئة كلمة المرور بصيغة: pbkdf2_sha256$rounds$salt_hex$hash_hex"""
    if not password:
        raise ValueError("كلمة المرور فارغة")
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ROUNDS)
    return f"{_ALGORITHM_TAG}${_PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """تحقّق من كلمة المرور بصيغة آمنة زمنيًا."""
    try:
        algorithm, rounds_text, salt_hex, hash_hex = stored.split("$")
    except (ValueError, AttributeError):
        return False
    if algorithm != _ALGORITHM_TAG:
        return False
    try:
        rounds = int(rounds_text)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return hmac.compare_digest(candidate, expected)


def generate_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    """hash سريع (sha256) لتخزين refresh tokens دون كشفها."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------------ JWT
def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def encode_jwt(payload: dict[str, Any], *, expires_delta: int | None = None) -> tuple[str, int]:
    """إنشاء JWT موقّع (HS256). يُرجع (token, expires_in_seconds)."""
    now = int(time.time())
    expires_in = expires_delta if expires_delta is not None else settings.access_token_expire_minutes * 60
    body = dict(payload)
    body.update({"iat": now, "exp": now + expires_in, "jti": secrets.token_hex(8)})
    header = _b64url_encode(json.dumps({"alg": settings.jwt_algorithm, "typ": "JWT"}).encode())
    claims = _b64url_encode(json.dumps(body, separators=(",", ":")).encode())
    signing_input = f"{header}.{claims}".encode("ascii")
    signature = hmac.new(settings.secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header}.{claims}.{_b64url_encode(signature)}", expires_in


def decode_jwt(token: str) -> dict[str, Any]:
    """فك JWT والتحقق من التوقيع والانتهاء. يرمي ValueError عند الفشل."""
    try:
        header, claims, signature = token.split(".")
    except ValueError as exc:
        raise ValueError("token غير صالح") from exc
    signing_input = f"{header}.{claims}".encode("ascii")
    expected = hmac.new(settings.secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    try:
        provided = _b64url_decode(signature)
    except Exception as exc:
        raise ValueError("توقيع غير صالح") from exc
    if not hmac.compare_digest(expected, provided):
        raise ValueError("توقيع غير صالح")
    try:
        payload = json.loads(_b64url_decode(claims))
    except Exception as exc:
        raise ValueError("محتوى token غير صالح") from exc
    if int(payload.get("exp", 0)) < int(time.time()):
        raise ValueError("انتهت صلاحية token")
    return payload
