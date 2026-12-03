"""Owner-authorized Google Workspace OAuth connector for BIXO.

Tokens are encrypted with the existing owner Vault Fernet key. OAuth state and
PKCE verifier are short-lived server-side records; Google passwords are never
seen or stored by BIXO. Each service group is authorized incrementally.
"""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
import time
import hmac
from urllib.parse import urlencode

import httpx
import psycopg
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import RedirectResponse

SCOPES = {
    # Full operational access, excluding Gmail permanent-delete scope.
    "gmail": ["https://www.googleapis.com/auth/gmail.modify"],
    "drive": ["https://www.googleapis.com/auth/drive"],
    "sheets": ["https://www.googleapis.com/auth/spreadsheets"],
    "calendar": ["https://www.googleapis.com/auth/calendar"],
    "contacts": ["https://www.googleapis.com/auth/contacts"],
    "tasks": ["https://www.googleapis.com/auth/tasks"],
    "docs": ["https://www.googleapis.com/auth/documents"],
    "slides": ["https://www.googleapis.com/auth/presentations"],
}
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS bixo_google_oauth_states (
        state_hash TEXT PRIMARY KEY, owner_id BIGINT NOT NULL REFERENCES bixo_accounts(id) ON DELETE CASCADE,
        verifier_enc TEXT NOT NULL, service TEXT NOT NULL, expires_at BIGINT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    """CREATE TABLE IF NOT EXISTS bixo_google_workspace_tokens (
        owner_id BIGINT NOT NULL REFERENCES bixo_accounts(id) ON DELETE CASCADE,
        service TEXT NOT NULL, email TEXT NOT NULL, access_token_enc TEXT NOT NULL,
        refresh_token_enc TEXT, scopes TEXT[] NOT NULL DEFAULT '{}', expires_at BIGINT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY(owner_id, service))""",
    """CREATE TABLE IF NOT EXISTS bixo_google_workspace_audit (
        id BIGSERIAL PRIMARY KEY, owner_id BIGINT NOT NULL, service TEXT NOT NULL,
        action TEXT NOT NULL, detail JSONB NOT NULL DEFAULT '{}'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
)


def build_router(*, owner_dependency, database_url, encrypt, decrypt, owner_id_provider):
    router = APIRouter(prefix="/api/integrations/google", tags=["google-workspace"])

    def client_id():
        return os.getenv("BIXOHEROAI_GOOGLE_WORKSPACE_CLIENT_ID", "").strip()

    def client_secret():
        return os.getenv("BIXOHEROAI_GOOGLE_WORKSPACE_CLIENT_SECRET", "").strip()

    def redirect_uri():
        return os.getenv("BIXOHEROAI_GOOGLE_WORKSPACE_REDIRECT_URI", "http://localhost:8035/api/integrations/google/callback").strip()

    async def ensure_schema(conn):
        for statement in SCHEMA:
            await conn.execute(statement)

    @router.get("/status")
    async def status(owner=Depends(owner_dependency)):
        async with await psycopg.AsyncConnection.connect(database_url()) as conn:
            await ensure_schema(conn)
            cur = await conn.execute(
                "SELECT service,email,scopes,expires_at,updated_at FROM bixo_google_workspace_tokens WHERE owner_id=%s ORDER BY service",
                (owner.id,),
            )
            rows = await cur.fetchall()
        return {"connected": [{"service": r[0], "email": r[1], "scopes": r[2], "expires_at": r[3], "updated_at": r[4].isoformat()} for r in rows]}

    @router.get("/start/{service}")
    async def start(service: str, owner=Depends(owner_dependency)):
        scopes = SCOPES.get(service)
        if not scopes:
            raise HTTPException(404, "Google service is not supported.")
        if not client_id() or not client_secret():
            raise HTTPException(503, "Google Workspace OAuth credentials are not configured on BIXO.")
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        async with await psycopg.AsyncConnection.connect(database_url()) as conn:
            await ensure_schema(conn)
            await conn.execute("DELETE FROM bixo_google_oauth_states WHERE expires_at < %s", (int(time.time()),))
            await conn.execute(
                "INSERT INTO bixo_google_oauth_states(state_hash,owner_id,verifier_enc,service,expires_at) VALUES (%s,%s,%s,%s,%s)",
                (hashlib.sha256(state.encode()).hexdigest(), owner.id, encrypt(verifier), service, int(time.time()) + 600),
            )
        params = {"client_id": client_id(), "redirect_uri": redirect_uri(), "response_type": "code",
                  "scope": " ".join(["openid", "email", *scopes]), "access_type": "offline",
                  "include_granted_scopes": "true", "prompt": "consent", "state": state,
                  "code_challenge": challenge, "code_challenge_method": "S256"}
        return RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params), status_code=302)

    @router.get("/callback")
    async def callback(request: Request):
        if request.query_params.get("error"):
            return RedirectResponse("/?google_connection=cancelled", status_code=303)
        code, state = request.query_params.get("code", ""), request.query_params.get("state", "")
        if not code or not state:
            raise HTTPException(400, "Google OAuth response is incomplete.")
        state_hash = hashlib.sha256(state.encode()).hexdigest()
        async with await psycopg.AsyncConnection.connect(database_url()) as conn:
            await ensure_schema(conn)
            cur = await conn.execute(
                "SELECT owner_id,verifier_enc,service FROM bixo_google_oauth_states WHERE state_hash=%s AND expires_at >= %s",
                (state_hash, int(time.time())),
            )
            pending = await cur.fetchone()
            if not pending:
                raise HTTPException(400, "Google authorization state is invalid or expired. Start again.")
            await conn.execute("DELETE FROM bixo_google_oauth_states WHERE state_hash=%s", (state_hash,))
        owner_id, verifier_enc, service = pending
        try:
            verifier = decrypt(verifier_enc)
        except Exception as exc:
            raise HTTPException(503, "BIXO Vault could not decrypt the pending authorization.") from exc
        async with httpx.AsyncClient(timeout=20) as client:
            token_response = await client.post("https://oauth2.googleapis.com/token", data={
                "code": code, "client_id": client_id(), "client_secret": client_secret(),
                "redirect_uri": redirect_uri(), "grant_type": "authorization_code", "code_verifier": verifier})
            if token_response.status_code != 200:
                raise HTTPException(502, "Google token exchange failed; check OAuth client and redirect URI.")
            token_data = token_response.json()
            access_token = token_data.get("access_token")
            if not access_token:
                raise HTTPException(502, "Google did not return an access token.")
            userinfo = await client.get("https://openidconnect.googleapis.com/v1/userinfo", headers={"Authorization": f"Bearer {access_token}"})
            if userinfo.status_code != 200 or not userinfo.json().get("email"):
                raise HTTPException(502, "Could not verify the authorized Google account.")
            email = userinfo.json()["email"]
        scopes = token_data.get("scope", "").split() or SCOPES[service]
        async with await psycopg.AsyncConnection.connect(database_url()) as conn:
            await ensure_schema(conn)
            await conn.execute(
                """INSERT INTO bixo_google_workspace_tokens(owner_id,service,email,access_token_enc,refresh_token_enc,scopes,expires_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(owner_id,service) DO UPDATE SET
                email=EXCLUDED.email,access_token_enc=EXCLUDED.access_token_enc,
                refresh_token_enc=COALESCE(EXCLUDED.refresh_token_enc,bixo_google_workspace_tokens.refresh_token_enc),
                scopes=EXCLUDED.scopes,expires_at=EXCLUDED.expires_at,updated_at=now()""",
                (owner_id, service, email, encrypt(access_token), encrypt(token_data["refresh_token"]) if token_data.get("refresh_token") else None,
                 scopes, int(time.time()) + int(token_data.get("expires_in", 3600))))
            await conn.execute("INSERT INTO bixo_google_workspace_audit(owner_id,service,action,detail) VALUES (%s,%s,'connected',jsonb_build_object('email',%s::text))", (owner_id, service, email))
        return RedirectResponse("/?google_connection=success&service=" + service, status_code=303)

    async def internal_owner_id(x_bixo_internal_token: str = Header(default="", alias="X-BIXO-Internal-Token")):
        expected = os.getenv("BIXOHEROAI_INTERNAL_API_TOKEN", "")
        if not expected or not hmac.compare_digest(x_bixo_internal_token, expected):
            raise HTTPException(403, "Internal integration authentication failed.")
        owner_id = await owner_id_provider()
        if not owner_id:
            raise HTTPException(503, "BIXO owner account is not available.")
        return int(owner_id)

    async def google_access_token(conn, owner_id: int, service: str) -> tuple[str, str]:
        cur = await conn.execute(
            "SELECT email,access_token_enc,refresh_token_enc,expires_at FROM bixo_google_workspace_tokens WHERE owner_id=%s AND service=%s",
            (owner_id, service),
        )
        row = await cur.fetchone()
        if not row:
            raise HTTPException(409, f"Google {service} account is not connected. Connect it from BIXO Web first.")
        email, access_enc, refresh_enc, expires_at = row
        if expires_at and int(expires_at) > int(time.time()) + 90:
            return decrypt(access_enc), email
        if not refresh_enc:
            raise HTTPException(409, f"Google {service} authorization expired; reconnect the account.")
        async with httpx.AsyncClient(timeout=20) as client:
            refreshed = await client.post("https://oauth2.googleapis.com/token", data={
                "client_id": client_id(), "client_secret": client_secret(),
                "refresh_token": decrypt(refresh_enc), "grant_type": "refresh_token",
            })
        if refreshed.status_code != 200:
            raise HTTPException(502, f"Google {service} token refresh failed; reconnect the account.")
        data = refreshed.json()
        access = data.get("access_token")
        if not access:
            raise HTTPException(502, "Google did not return a refreshed access token.")
        await conn.execute(
            "UPDATE bixo_google_workspace_tokens SET access_token_enc=%s,expires_at=%s,updated_at=now() WHERE owner_id=%s AND service=%s",
            (encrypt(access), int(time.time()) + int(data.get("expires_in", 3600)), owner_id, service),
        )
        return access, email

    @router.get("/internal/telegram/status")
    async def telegram_status(owner_id: int = Depends(internal_owner_id)):
        async with await psycopg.AsyncConnection.connect(database_url()) as conn:
            await ensure_schema(conn)
            cur = await conn.execute(
                "SELECT service,email,scopes,expires_at FROM bixo_google_workspace_tokens WHERE owner_id=%s ORDER BY service",
                (owner_id,),
            )
            rows = await cur.fetchall()
        return {"connected": [{"service": r[0], "email": r[1], "scopes": r[2], "expires_at": r[3]} for r in rows]}

    @router.get("/internal/telegram/gmail/search")
    async def telegram_gmail_search(q: str, max_results: int = 10, owner_id: int = Depends(internal_owner_id)):
        query = q.strip()[:500]
        if not query:
            raise HTTPException(400, "Search query is required.")
        max_results = max(1, min(int(max_results), 25))
        async with await psycopg.AsyncConnection.connect(database_url()) as conn:
            await ensure_schema(conn)
            access, email = await google_access_token(conn, owner_id, "gmail")
        async with httpx.AsyncClient(timeout=25) as client:
            response = await client.get(
                "https://gmail.googleapis.com/gmail/v1/users/me/messages",
                params={"q": query, "maxResults": max_results},
                headers={"Authorization": f"Bearer {access}"},
            )
            if response.status_code != 200:
                raise HTTPException(502, "Gmail search failed; verify the Gmail authorization.")
            messages = response.json().get("messages", [])
            results = []
            for item in messages[:max_results]:
                detail = await client.get(
                    f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{item['id']}",
                    params={"format": "metadata", "metadataHeaders": ["From", "To", "Subject", "Date"]},
                    headers={"Authorization": f"Bearer {access}"},
                )
                if detail.status_code != 200:
                    continue
                payload = detail.json()
                headers = {h.get("name", "").lower(): h.get("value", "") for h in payload.get("payload", {}).get("headers", [])}
                results.append({"id": payload.get("id"), "thread_id": payload.get("threadId"),
                                "from": headers.get("from", ""), "to": headers.get("to", ""),
                                "subject": headers.get("subject", "(بدون عنوان)"), "date": headers.get("date", ""),
                                "snippet": payload.get("snippet", "")})
        return {"account": email, "query": query, "count": len(results), "messages": results}

    # Read-only full-message bridge for BIXO Email Intelligence. Message bodies are
    # treated as untrusted email content; no Gmail mutations are exposed here.
    @router.get("/internal/agent/gmail/inbox")
    async def agent_gmail_inbox(q: str = "in:inbox", max_results: int = 15, owner_id: int = Depends(internal_owner_id)):
        import base64
        import re
        from html import unescape
        from email.utils import parsedate_to_datetime

        query = (q or "in:inbox").strip()[:500]
        max_results = max(1, min(int(max_results), 25))
        async with await psycopg.AsyncConnection.connect(database_url()) as conn:
            await ensure_schema(conn)
            access, email = await google_access_token(conn, owner_id, "gmail")
        headers_auth = {"Authorization": f"Bearer {access}"}
        def decode_part(data: str) -> str:
            try:
                raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
                return raw.decode("utf-8", errors="replace")
            except Exception:
                return ""
        def extract_body(part: dict, found: list[str]) -> None:
            mime = (part.get("mimeType") or "").lower()
            body = part.get("body") or {}
            if body.get("data") and mime in {"text/plain", "text/html"}:
                value = decode_part(body["data"])
                if mime == "text/html":
                    value = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", value)
                    value = re.sub(r"(?s)<[^>]+>", " ", value)
                    value = unescape(value)
                found.append(value)
            for child in part.get("parts", []) or []:
                extract_body(child, found)
        async with httpx.AsyncClient(timeout=30) as client:
            listed = await client.get("https://gmail.googleapis.com/gmail/v1/users/me/messages", params={"q": query, "maxResults": max_results}, headers=headers_auth)
            if listed.status_code != 200:
                raise HTTPException(502, "Gmail inbox listing failed; verify authorization.")
            messages = []
            for item in listed.json().get("messages", [])[:max_results]:
                detail = await client.get(f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{item['id']}", params={"format": "full"}, headers=headers_auth)
                if detail.status_code != 200:
                    continue
                msg = detail.json()
                payload = msg.get("payload") or {}
                hs = {h.get("name", "").lower(): h.get("value", "") for h in payload.get("headers", [])}
                chunks: list[str] = []
                extract_body(payload, chunks)
                body_text = "\n".join(x.strip() for x in chunks if x.strip())
                body_text = re.sub(r"[ \t]+", " ", body_text)
                body_text = re.sub(r"\n{3,}", "\n\n", body_text)[:7000]
                attachments = []
                def collect_attachments(part: dict) -> None:
                    filename = part.get("filename")
                    if filename:
                        attachments.append({"filename": filename[:200], "mime_type": part.get("mimeType", ""), "size": (part.get("body") or {}).get("size", 0)})
                    for child in part.get("parts", []) or []: collect_attachments(child)
                collect_attachments(payload)
                messages.append({"id": msg.get("id"), "thread_id": msg.get("threadId"), "from": hs.get("from", ""), "to": hs.get("to", ""), "subject": hs.get("subject", "(بدون عنوان)"), "date": hs.get("date", ""), "internal_date": msg.get("internalDate"), "snippet": msg.get("snippet", "")[:500], "body": body_text, "labels": msg.get("labelIds", []), "unread": "UNREAD" in msg.get("labelIds", []), "attachments": attachments})
        return {"account": email, "query": query, "count": len(messages), "messages": messages, "read_only": True}

    # Internal agent bridge: BASILLIO only receives bounded read results, never tokens.
    @router.get("/internal/agent/status")
    async def agent_google_status(owner_id: int = Depends(internal_owner_id)):
        async with await psycopg.AsyncConnection.connect(database_url()) as conn:
            await ensure_schema(conn)
            cur = await conn.execute(
                "SELECT service,email,scopes,expires_at FROM bixo_google_workspace_tokens WHERE owner_id=%s ORDER BY service",
                (owner_id,),
            )
            rows = await cur.fetchall()
        return {"connected": [{"service": r[0], "email": r[1], "scopes": r[2], "expires_at": r[3]} for r in rows]}

    @router.get("/internal/agent/gmail/search")
    async def agent_gmail_search(q: str, max_results: int = 10, owner_id: int = Depends(internal_owner_id)):
        return await telegram_gmail_search(q, max_results, owner_id)

    @router.get("/internal/agent/calendar/events")
    async def agent_calendar_events(days: int = 14, max_results: int = 50, owner_id: int = Depends(internal_owner_id)):
        days, max_results = max(1, min(int(days), 90)), max(1, min(int(max_results), 100))
        async with await psycopg.AsyncConnection.connect(database_url()) as conn:
            await ensure_schema(conn)
            access, email = await google_access_token(conn, owner_id, "calendar")
        async with httpx.AsyncClient(timeout=25) as client:
            response = await client.get(
                "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                params={"timeMin": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "timeMax": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time()+days*86400)),
                        "singleEvents": "true", "orderBy": "startTime", "maxResults": max_results},
                headers={"Authorization": f"Bearer {access}"},
            )
            if response.status_code != 200:
                raise HTTPException(502, "Google Calendar read failed; verify authorization.")
            events = []
            for e in response.json().get("items", []):
                events.append({"id": e.get("id"), "summary": e.get("summary", "(بدون عنوان)"),
                               "start": (e.get("start") or {}).get("dateTime") or (e.get("start") or {}).get("date"),
                               "end": (e.get("end") or {}).get("dateTime") or (e.get("end") or {}).get("date"),
                               "status": e.get("status")})
        return {"account": email, "count": len(events), "events": events}

    @router.get("/internal/agent/drive/files")
    async def agent_drive_files(q: str = "", max_results: int = 30, owner_id: int = Depends(internal_owner_id)):
        max_results = max(1, min(int(max_results), 100))
        query = "trashed = false"
        if q.strip():
            escaped = q.strip()[:200].replace("\\\\", "\\\\\\\\").replace("'", "\\\\'")
            query += f" and name contains '{escaped}'"
        async with await psycopg.AsyncConnection.connect(database_url()) as conn:
            await ensure_schema(conn)
            access, email = await google_access_token(conn, owner_id, "drive")
        async with httpx.AsyncClient(timeout=25) as client:
            response = await client.get(
                "https://www.googleapis.com/drive/v3/files",
                params={"q": query, "pageSize": max_results, "orderBy": "modifiedTime desc",
                        "fields": "files(id,name,mimeType,modifiedTime,webViewLink)"},
                headers={"Authorization": f"Bearer {access}"},
            )
            if response.status_code != 200:
                raise HTTPException(502, "Google Drive read failed; verify authorization.")
            files = response.json().get("files", [])
        return {"account": email, "count": len(files), "files": files}

    @router.post("/disconnect/{service}")
    async def disconnect(service: str, owner=Depends(owner_dependency)):
        if service not in SCOPES:
            raise HTTPException(404, "Google service is not supported.")
        async with await psycopg.AsyncConnection.connect(database_url()) as conn:
            await ensure_schema(conn)
            await conn.execute("DELETE FROM bixo_google_workspace_tokens WHERE owner_id=%s AND service=%s", (owner.id, service))
            await conn.execute("INSERT INTO bixo_google_workspace_audit(owner_id,service,action) VALUES (%s,%s,'disconnected')", (owner.id, service))
        return {"status": "disconnected", "service": service}

    return router
