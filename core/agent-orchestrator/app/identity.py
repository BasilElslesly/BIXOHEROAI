"""Account identity layer for BIXO Hero AI web and Telegram surfaces.

Design rules (server-side only, never client-trusted):
- Accounts live in PostgreSQL (``bixo_accounts``). Passwords use PBKDF2-HMAC-SHA256.
- A web account may become ``owner`` only when BOTH hold:
  1. its email matches the configured owner allowlist email, AND
  2. it has been linked to the configured owner Telegram user ID through a
     one-time code delivered by the owner Telegram bot.
- Unlinked owner-email accounts stay ``pending_owner``: they can start the
  Telegram link and manage their own password, nothing else.
- Family accounts are ``diva``: created by the owner, DIVA-level privileges.
- Download approvals are persisted so an owner decision is auditable.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import psycopg

PBKDF2_ITERATIONS = 600_000
SESSION_TTL_SECONDS = 12 * 60 * 60
LINK_CODE_TTL_MINUTES = 15
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ROLES = {"pending_owner", "owner", "diva"}

ACCOUNTS_DDL = """
CREATE TABLE IF NOT EXISTS bixo_accounts (
    id BIGSERIAL PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL,
    diva_user TEXT,
    telegram_user_id BIGINT,
    telegram_username TEXT,
    telegram_linked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    disabled BOOLEAN NOT NULL DEFAULT false
)
"""

LINK_CODES_DDL = """
CREATE TABLE IF NOT EXISTS bixo_telegram_link_codes (
    code TEXT PRIMARY KEY,
    account_id BIGINT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ
)
"""

FETCH_REQUESTS_DDL = """
CREATE TABLE IF NOT EXISTS bixo_fetch_requests (
    id BIGSERIAL PRIMARY KEY,
    url TEXT NOT NULL,
    requested_by TEXT NOT NULL DEFAULT 'bixo_agent',
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at TIMESTAMPTZ,
    approved BOOLEAN,
    downloaded_at TIMESTAMPTZ,
    saved_path TEXT,
    note TEXT
)
"""


@dataclass(frozen=True)
class Account:
    id: int
    email: str
    role: str
    diva_user: str | None
    telegram_user_id: int | None
    telegram_username: str | None
    telegram_linked_at: datetime | None
    disabled: bool


def normalize_email(raw: str) -> str:
    email = raw.strip().casefold()
    if not EMAIL_RE.fullmatch(email) or len(email) > 254:
        raise ValueError("بريد إلكتروني غير صالح.")
    return email


def hash_password(password: str) -> str:
    if len(password) < 8 or len(password) > 512:
        raise ValueError("كلمة المرور لازم 8 أحرف على الأقل.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


def _sign(secret: bytes, message: str) -> str:
    return hmac.new(secret, message.encode(), hashlib.sha256).hexdigest()


def issue_session_token(account_id: int, secret: str, ttl_seconds: int = SESSION_TTL_SECONDS) -> str:
    expires_at = int(datetime.now(UTC).timestamp()) + max(300, min(ttl_seconds, 7 * 24 * 60 * 60))
    message = f"bixo-account:{account_id}:{expires_at}"
    return f"{account_id}:{expires_at}:{_sign(secret.encode(), message)}"


def parse_session_token(token: str | None, secret: str) -> int | None:
    if not token or not secret:
        return None
    parts = token.split(":")
    if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    account_id, raw_expiry, signature = parts
    if int(raw_expiry) < int(datetime.now(UTC).timestamp()):
        return None
    expected = _sign(secret.encode(), f"bixo-account:{account_id}:{raw_expiry}")
    if not hmac.compare_digest(signature, expected):
        return None
    return int(account_id)


def generate_link_code() -> str:
    return secrets.token_hex(4).upper()


def resolve_initial_role(email: str, owner_email: str) -> str:
    """Role assigned at creation time. Telegram linking is what grants 'owner'."""
    if owner_email and email == owner_email:
        return "pending_owner"
    return "diva"


def can_become_owner(email: str, owner_email: str, telegram_user_id: int, owner_telegram_id: int) -> bool:
    return bool(owner_email) and email == owner_email and owner_telegram_id > 0 and telegram_user_id == owner_telegram_id


async def ensure_tables(database_url: str) -> None:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        for ddl in (ACCOUNTS_DDL, LINK_CODES_DDL, FETCH_REQUESTS_DDL):
            await cur.execute(ddl)
        await conn.commit()


def _row_to_account(row) -> Account:
    return Account(
        id=int(row[0]),
        email=row[1],
        role=row[2],
        diva_user=row[3],
        telegram_user_id=row[4],
        telegram_username=row[5],
        telegram_linked_at=row[6],
        disabled=bool(row[7]),
    )


_ACCOUNT_COLUMNS = "id,email,role,diva_user,telegram_user_id,telegram_username,telegram_linked_at,disabled"


async def verify_login(database_url: str, email: str, password: str) -> Account:
    """Fetch the account with its hash and verify; never exposes the hash."""
    email = normalize_email(email)
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT " + _ACCOUNT_COLUMNS + ", password_hash FROM bixo_accounts WHERE email=%s",  # nosec B608 -- constant column list; email is bound
            (email,),
        )
        row = await cur.fetchone()
    if not row or bool(row[7]):
        raise ValueError("البريد الإلكتروني أو كلمة المرور غير صحيحة.")
    if not verify_password(password, row[8]):
        raise ValueError("البريد الإلكتروني أو كلمة المرور غير صحيحة.")
    return _row_to_account(row)


async def get_account_by_email(database_url: str, email: str) -> Account | None:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            f"SELECT {_ACCOUNT_COLUMNS} FROM bixo_accounts WHERE email=%s",  # nosec B608 -- constant column list; email is bound  # nosec VIRA-SQL-STRING-FORMAT
            (normalize_email(email),),
        )
        row = await cur.fetchone()
    return _row_to_account(row) if row else None


async def get_account_by_id(database_url: str, account_id: int) -> Account | None:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            f"SELECT {_ACCOUNT_COLUMNS} FROM bixo_accounts WHERE id=%s",  # nosec B608 -- constant column list; id is bound
            (account_id,),
        )
        row = await cur.fetchone()
    return _row_to_account(row) if row else None


async def accounts_count(database_url: str) -> int:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute("SELECT COUNT(*) FROM bixo_accounts")
        row = await cur.fetchone()
    return int(row[0]) if row else 0


async def create_account(
    database_url: str,
    email: str,
    password: str,
    role: str,
) -> Account:
    if role not in ROLES:
        raise ValueError("دور الحساب غير معروف.")
    email = normalize_email(email)
    password_hash = hash_password(password)
    diva_user = f"diva:{secrets.token_hex(16)}" if role in {"diva"} else None
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "INSERT INTO bixo_accounts(email,password_hash,role,diva_user) VALUES(%s,%s,%s,%s) "  # nosec B608 -- all values are bound; returned columns are constant
            "ON CONFLICT (email) DO NOTHING RETURNING " + _ACCOUNT_COLUMNS,
            (email, password_hash, role, diva_user),
        )
        row = await cur.fetchone()
        await conn.commit()
    if not row:
        raise ValueError("البريد الإلكتروني مسجل بالفعل.")
    return _row_to_account(row)


async def create_or_refresh_bootstrap_account(
    database_url: str,
    owner_email: str,
    password: str,
) -> Account:
    """Used only while the accounts table is empty: seed the owner-email account."""
    if await accounts_count(database_url) > 0:
        raise RuntimeError("Bootstrap مسموح فقط عندما تكون قائمة الحسابات فاضية.")
    return await create_account(database_url, owner_email, password, "pending_owner")


async def list_accounts(database_url: str, limit: int = 50) -> list[dict]:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT " + _ACCOUNT_COLUMNS + " FROM bixo_accounts ORDER BY id LIMIT %s",  # nosec B608 -- constant column list; limit is bound
            (max(1, min(limit, 100)),),
        )
        rows = await cur.fetchall()
    return [
        {
            "email": row[1],
            "role": row[2],
            "diva_user": row[3],
            "telegram_user_id": row[4],
            "telegram_username": row[5],
            "telegram_linked_at": row[6],
            "disabled": bool(row[7]),
        }
        for row in rows
    ]


async def update_account_password(database_url: str, account_id: int, new_password: str) -> None:
    password_hash = hash_password(new_password)
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "UPDATE bixo_accounts SET password_hash=%s WHERE id=%s", (password_hash, account_id)
        )
        await conn.commit()


async def issue_link_code(database_url: str, account_id: int) -> str:
    code = generate_link_code()
    expires_at = datetime.now(UTC) + timedelta(minutes=LINK_CODE_TTL_MINUTES)
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "INSERT INTO bixo_telegram_link_codes(code,account_id,expires_at) VALUES(%s,%s,%s)",
            (code, account_id, expires_at),
        )
        await conn.commit()
    return code


async def confirm_telegram_link(
    database_url: str,
    code: str,
    telegram_user_id: int,
    telegram_username: str,
    owner_email: str,
    owner_telegram_id: int,
) -> Account:
    """Consume a one-time code and grant ownership when the server-side rules hold."""
    normalized_code = code.strip().upper()
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT account_id,expires_at,used_at FROM bixo_telegram_link_codes WHERE code=%s",
            (normalized_code,),
        )
        row = await cur.fetchone()
        if not row:
            raise ValueError("كود الربط غير معروف.")
        account_id, expires_at, used_at = int(row[0]), row[1], row[2]
        if used_at is not None:
            raise ValueError("الكود مستخدم بالفعل.")
        if expires_at and expires_at < datetime.now(UTC):
            raise ValueError("الكود انتهت صلاحيته. اطلب كودًا جديدًا.")
        await cur.execute(
            "SELECT " + _ACCOUNT_COLUMNS + " FROM bixo_accounts WHERE id=%s",  # nosec B608 -- constant column list; id is bound (account_id,)
        )
        account_row = await cur.fetchone()
        if not account_row:
            raise ValueError("الحساب المرتبط بالكود غير موجود.")
        email = account_row[1]

        becomes_owner = can_become_owner(
            email, owner_email, int(telegram_user_id), int(owner_telegram_id)
        )
        new_role = "owner" if becomes_owner else account_row[2]
        await cur.execute(
            "UPDATE bixo_accounts SET telegram_user_id=%s, telegram_username=%s, "
            "telegram_linked_at=now(), role=%s WHERE id=%s",
            (int(telegram_user_id), telegram_username[:120], new_role, account_id),
        )
        await cur.execute(
            "UPDATE bixo_telegram_link_codes SET used_at=now() WHERE code=%s", (normalized_code,)
        )
        await conn.commit()
        await cur.execute(
            f"SELECT {_ACCOUNT_COLUMNS} FROM bixo_accounts WHERE id=%s",  # nosec B608 -- constant column list; id is bound
            (account_id,),
        )
        final_row = await cur.fetchone()
    return _row_to_account(final_row)


# ---------------------------------------------------------------- fetch approvals
async def create_fetch_request(database_url: str, url: str, note: str = "") -> int:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "INSERT INTO bixo_fetch_requests(url,note) VALUES(%s,%s) RETURNING id",
            (url, note[:500]),
        )
        row = await cur.fetchone()
        await conn.commit()
    return int(row[0])


async def fetch_request_state(database_url: str, url: str) -> dict | None:
    """Latest request state for a URL: pending / approved / downloaded / rejected."""
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT id,approved,downloaded_at,saved_path FROM bixo_fetch_requests "
            "WHERE url=%s ORDER BY id DESC LIMIT 1",
            (url,),
        )
        row = await cur.fetchone()
    if not row:
        return None
    return {
        "id": int(row[0]),
        "approved": row[1],
        "downloaded": row[2] is not None,
        "saved_path": row[3],
    }


async def list_pending_fetch_requests(database_url: str, limit: int = 10) -> list[dict]:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "SELECT id,url,requested_at,note FROM bixo_fetch_requests "
            "WHERE approved IS NULL AND downloaded_at IS NULL ORDER BY id DESC LIMIT %s",
            (max(1, min(limit, 25)),),
        )
        rows = await cur.fetchall()
    return [
        {
            "id": int(row[0]),
            "url": row[1],
            "requested_at": row[2].isoformat() if row[2] else None,
            "note": row[3],
        }
        for row in rows
    ]


async def decide_fetch_request(database_url: str, request_id: int, approved: bool) -> bool:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "UPDATE bixo_fetch_requests SET approved=%s, decided_at=now() "
            "WHERE id=%s AND approved IS NULL",
            (approved, request_id),
        )
        updated = cur.rowcount
        await conn.commit()
    return updated > 0


async def mark_fetch_downloaded(database_url: str, request_id: int, saved_path: str) -> None:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            "UPDATE bixo_fetch_requests SET downloaded_at=now(), saved_path=%s WHERE id=%s",
            (saved_path, request_id),
        )
        await conn.commit()
