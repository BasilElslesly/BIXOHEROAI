"""إثبات هوية المالك بالبريد: يرسل رمزًا إلى بريده ثم يصدر تصريحًا مؤقتًا.

التصميم:
- الرمز لا يُعاد أبدًا في الاستجابة ولا يُسجَّل في أي سجل؛ يُخزَّن **تجزئته** فقط
  مع مدة صلاحية (10 دقائق) وحد محاولات (5) واستخدام واحد.
- الإرسال عبر SMTP (Gmail App Password). إذا لم تُضبط بيانات SMTP، الحالة
  ``not_configured`` صريحة — ولا يوجد أي مسار بديل يعرض الرمز في السجل.
- عند النجاح يُصدر ``elevation_token`` موقّعًا HMAC بمدة 30 دقيقة، ويُستخدم
  لاحقًا في منح صلاحيات المالك الكاملة عبر ``app.privileged_access``.

لا يمنح هذا الملف أي صلاحية تنفيذ بذاته؛ هو يثبت الهوية فقط.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path
from typing import Any

logger = logging.getLogger("bixo.owner_otp")

STATE_DIR = Path(os.getenv("BIXO_OWNER_OTP_DIR", "/home/basil/BIXOHEROAI/var/owner_otp"))
STATE_FILE = STATE_DIR / "state.json"
AUDIT_FILE = STATE_DIR / "audit.jsonl"

CODE_TTL_SECONDS = 600
ELEVATION_TTL_SECONDS = 1800
MAX_ATTEMPTS = 5
RESEND_COOLDOWN_SECONDS = 30
CODE_LENGTH = 8
_UNSAFE = set("O0I1")

DEFAULT_OWNER_EMAIL = "BASILELSLESLY@GMAIL.COM"


# --------------------------------------------------------------------------- #
# الإعدادات
# --------------------------------------------------------------------------- #

def owner_email() -> str:
    return (
        os.getenv("BIXOHEROAI_OWNER_EMAIL")
        or os.getenv("BIXOHEROAI_OWNER_WEB_EMAIL")
        or DEFAULT_OWNER_EMAIL
    ).strip()


def _smtp() -> dict[str, Any]:
    return {
        "host": os.getenv("BIXOHEROAI_SMTP_HOST", "smtp.gmail.com"),
        "port": int(os.getenv("BIXOHEROAI_SMTP_PORT", "587")),
        "user": os.getenv("BIXOHEROAI_SMTP_USER", ""),
        "password": os.getenv("BIXOHEROAI_SMTP_PASSWORD", ""),
        "from": os.getenv("BIXOHEROAI_SMTP_FROM", "") or os.getenv("BIXOHEROAI_SMTP_USER", ""),
        "ssl": os.getenv("BIXOHEROAI_SMTP_SSL", "0").strip().lower() in {"1", "true", "yes"},
    }


def smtp_configured() -> bool:
    cfg = _smtp()
    return bool(cfg["host"] and cfg["user"] and cfg["password"] and cfg["from"])


def _secret() -> bytes:
    raw = os.getenv("BIXOHEROAI_OWNER_OTP_SECRET") or os.getenv("BIXOHEROAI_OWNER_API_TOKEN") or ""
    if not raw:
        raw = "bixo-owner-otp-dev-secret"
        logger.warning("owner OTP secret is unset; using process default (set BIXOHEROAI_OWNER_OTP_SECRET)")
    return hashlib.sha256(raw.encode("utf-8")).digest()


# --------------------------------------------------------------------------- #
# الحالة والتجزئة
# --------------------------------------------------------------------------- #

def _now() -> float:
    return time.time()


def _load() -> dict[str, Any]:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(state: dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(STATE_FILE)


def _audit(event: dict[str, Any]) -> None:
    event = {**event, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with AUDIT_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
    except OSError:
        logger.warning("owner OTP audit write failed")


def _hash_code(code: str, salt: str) -> str:
    return hmac.new(_secret(), f"{salt}:{code}".encode("utf-8"), hashlib.sha256).hexdigest()


def _generate_code() -> str:
    alphabet = [c for c in "ABCDEFGHJKLMNPQRSTUVWXYZ23456789" if c not in _UNSAFE]
    return "".join(secrets.choice(alphabet) for _ in range(CODE_LENGTH))


# --------------------------------------------------------------------------- #
# إرسال البريد
# --------------------------------------------------------------------------- #

def _n8n_webhook() -> str:
    return os.getenv("BIXO_OTP_MAIL_WEBHOOK", "http://127.0.0.1:5678/webhook/bixo-otp-mail")


def _resend_key() -> str:
    return os.getenv("BIXOHEROAI_RESEND_API_KEY", "")


def _post_n8n(to: str, subject: str, text: str) -> tuple[bool, str]:
    """قناة بريد عبر n8n/Gmail (بيانات الاعتماد محفوظة داخل n8n لا في الكود)."""
    import httpx

    url = _n8n_webhook()
    try:
        response = httpx.post(
            url,
            json={"to": to, "subject": subject, "text": text},
            timeout=httpx.Timeout(25.0, connect=5.0),
        )
    except httpx.HTTPError as exc:
        return False, f"n8n_unreachable:{type(exc).__name__}"
    if response.status_code not in (200, 201, 202):
        return False, f"n8n_http_{response.status_code}"
    # التريجر يعيد 200 قبل تنفيذ Gmail؛ لا نعتبر الإرسال ناجحًا إلا بعد تأكيد تنفيذ ناجح.
    return _n8n_execution_ok()


def _n8n_execution_ok(timeout_seconds: float = 12.0) -> tuple[bool, str]:
    """يتأكد من أحدث تنفيذ للوْركفلو: success فقط يعني أن الرسالة أُرسلت فعلًا."""
    import time as _time

    import httpx

    api_key = os.getenv("N8N_API_KEY", "")
    base = os.getenv("N8N_BASE_URL", "").rstrip("/")
    workflow_id = os.getenv("BIXO_OTP_N8N_WORKFLOW_ID", "")
    if not (api_key and base and workflow_id):
        return False, "n8n_verification_not_configured"
    started = _time.time()
    last_status = ""
    while _time.time() - started < timeout_seconds:
        try:
            response = httpx.get(
                f"{base}/api/v1/executions",
                params={"workflowId": workflow_id, "limit": 1},
                headers={"X-N8N-API-KEY": api_key},
                timeout=httpx.Timeout(8.0, connect=3.0),
            )
            rows = (response.json() or {}).get("data") or []
        except (httpx.HTTPError, ValueError):
            rows = []
        if rows:
            row = rows[0]
            last_status = str(row.get("status") or "")
            if last_status == "success":
                return True, "n8n"
            if last_status in {"error", "crashed", "failed"}:
                return False, f"n8n_execution_{last_status}"
        _time.sleep(1.5)
    return False, f"n8n_execution_pending:{last_status or 'unknown'}"


def _post_resend(to: str, subject: str, text: str) -> tuple[bool, str]:
    import httpx

    key = _resend_key()
    if not key:
        return False, "resend_not_configured"
    try:
        response = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "from": os.getenv("BIXOHEROAI_RESEND_FROM", "BIXO <onboarding@resend.dev>"),
                "to": [to],
                "subject": subject,
                "text": text,
            },
            timeout=httpx.Timeout(20.0, connect=5.0),
        )
    except httpx.HTTPError as exc:
        return False, f"resend_unreachable:{type(exc).__name__}"
    if response.status_code in (200, 201):
        return True, "resend"
    return False, f"resend_http_{response.status_code}"


def delivery_channels() -> dict[str, Any]:
    """القنوات المتاحة لإرسال الرمز وسبب تعطّل كل واحدة."""
    n8n_ok, n8n_reason = (lambda: (True, "configured"))() if _n8n_webhook() else (False, "unset")
    return {
        "smtp": {"configured": smtp_configured()},
        "n8n_gmail": {"configured": n8n_ok, "webhook": _n8n_webhook()},
        "resend": {"configured": bool(_resend_key())},
        "owner_email": owner_email(),
    }


def _send_email(code: str, to: str, subject: str = "") -> tuple[bool, str]:
    """يجرّب القنوات بالترتيب ويعيد (نجاح، اسم القناة أو سبب الفشل)."""
    subject = subject or "BIXO — رمز إثبات هوية المالك"
    body = (
        "طلب إثبات هوية للمالك على BIXO Hero AI.\n\n"
        f"الرمز: {code}\n\n"
        f"الصلاحية: {CODE_TTL_SECONDS // 60} دقائق، ويُستخدم مرة واحدة.\n"
        "إن لم تطلب هذا الرمز فتجاهل الرسالة، ولن يُمنح أي وصول.\n"
    )
    if smtp_configured():
        ok, reason = _send_email_smtp(subject, body, to)
        if ok:
            return True, "smtp"
        first_reason = reason
    else:
        first_reason = "smtp_not_configured"
    ok, reason = _post_n8n(to, subject, body)
    if ok:
        return True, "n8n"
    ok2, reason2 = _post_resend(to, subject, body)
    if ok2:
        return True, "resend"
    return False, f"{first_reason};{reason};{reason2}"


def _send_email_smtp(subject: str, body: str, to: str) -> tuple[bool, str]:
    cfg = _smtp()
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = cfg["from"]
    message["To"] = to
    message.set_content(body)
    try:
        if cfg["ssl"]:
            context = ssl.create_default_context()
            with smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=20, context=context) as server:
                server.login(cfg["user"], cfg["password"])
                server.send_message(message)
        else:
            with smtplib.SMTP(cfg["host"], cfg["port"], timeout=20) as server:
                server.starttls(context=ssl.create_default_context())
                server.login(cfg["user"], cfg["password"])
                server.send_message(message)
        return True, "smtp"
    except (smtplib.SMTPException, OSError) as exc:
        logger.warning("owner OTP email failed: %s", type(exc).__name__)
        return False, f"smtp_{type(exc).__name__}"


# --------------------------------------------------------------------------- #
# الواجهة
# --------------------------------------------------------------------------- #

def request_code(channel: str = "telegram", requested_by: str = "owner") -> dict[str, Any]:
    """يولّد رمزًا ويرسله إلى بريد المالك عبر أول قناة تعمل. لا يُرجع الرمز مطلقًا."""
    channels = delivery_channels()
    if not any(channels[key]["configured"] for key in ("smtp", "n8n_gmail", "resend")):
        _audit({"event": "otp_request", "channel": channel, "status": "not_configured"})
        return {
            "status": "not_configured",
            "message": (
                "لا توجد قناة بريد جاهزة. الخيارات: (أ) أعد ربط Gmail داخل n8n "
                "(Credentials → Gmail account → Reconnect)، أو (ب) ضع App Password في "
                "~/.config/bixoheroai/smtp.env، أو (ج) أضف BIXOHEROAI_RESEND_API_KEY."
            ),
            "owner_email": owner_email(),
            "channels": channels,
        }
    state = _load()
    last = float(state.get("sent_at") or 0)
    if _now() - last < RESEND_COOLDOWN_SECONDS:
        return {
            "status": "cooldown",
            "retry_after_seconds": int(RESEND_COOLDOWN_SECONDS - (_now() - last)),
            "owner_email": owner_email(),
        }
    code = _generate_code()
    salt = secrets.token_hex(8)
    delivered, detail = _send_email(code, owner_email())
    if not delivered:
        _audit({"event": "otp_request", "channel": channel, "status": "delivery_failed", "detail": detail})
        return {
            "status": "delivery_failed",
            "owner_email": owner_email(),
            "detail": detail,
            "message": "تعذّر الإرسال من كل القنوات المتاحة. السبب مذكور في detail.",
        }
    _save({
        "salt": salt,
        "digest": _hash_code(code, salt),
        "expires_at": _now() + CODE_TTL_SECONDS,
        "attempts": 0,
        "sent_at": _now(),
        "channel": channel,
        "requested_by": requested_by,
    })
    _audit({"event": "otp_request", "channel": channel, "status": "sent", "via": detail,
            "owner_email": owner_email()})
    return {
        "status": "sent",
        "via": detail,
        "owner_email": owner_email(),
        "expires_in_seconds": CODE_TTL_SECONDS,
        "note": "أرسل الرمز كما هو إلى البوت للتأكيد. الرمز لا يظهر في أي سجل.",
    }


def _sign_elevation(subject: str, expires_at: int) -> str:
    payload = base64.urlsafe_b64encode(
        json.dumps({"sub": subject, "exp": expires_at, "scope": "owner_full_access"}).encode("utf-8")
    ).rstrip(b"=")
    signature = hmac.new(_secret(), payload, hashlib.sha256).digest()
    return f"{payload.decode()}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode()}"


def verify_elevation(token: str | None) -> dict[str, Any] | None:
    """يتحقق من تصريح الترفيع ويعيد محتواه إن كان صالحًا وغير منتهٍ."""
    if not token or "." not in token:
        return None
    payload_b64, signature_b64 = token.split(".", 1)
    try:
        signature = base64.urlsafe_b64decode(signature_b64 + "=" * (-len(signature_b64) % 4))
        expected = hmac.new(_secret(), payload_b64.encode("utf-8"), hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            return None
        data = json.loads(base64.urlsafe_b64decode(payload_b64 + "=" * (-len(payload_b64) % 4)))
    except (ValueError, TypeError):
        return None
    if int(data.get("exp") or 0) < int(_now()):
        return None
    if data.get("scope") != "owner_full_access":
        return None
    return data


def verify_code(code: str, channel: str = "telegram") -> dict[str, Any]:
    """يتحقق من الرمز. النجاح مرة واحدة، ويصدر elevation_token."""
    state = _load()
    if not state.get("digest"):
        return {"status": "no_pending_request", "message": "اطلب رمزًا جديدًا أولًا."}
    if _now() > float(state.get("expires_at") or 0):
        _save({**state, "digest": ""})
        _audit({"event": "otp_verify", "channel": channel, "status": "expired"})
        return {"status": "expired", "message": "انتهت صلاحية الرمز؛ اطلب رمزًا جديدًا."}
    attempts = int(state.get("attempts") or 0) + 1
    candidate = str(code or "").strip().upper().replace(" ", "").replace("-", "")
    if not hmac.compare_digest(_hash_code(candidate, str(state.get("salt"))), str(state["digest"])):
        state["attempts"] = attempts
        locked = attempts >= MAX_ATTEMPTS
        if locked:
            state["digest"] = ""
        _save(state)
        _audit({"event": "otp_verify", "channel": channel, "status": "mismatch", "attempts": attempts})
        return {
            "status": "locked" if locked else "mismatch",
            "attempts_left": max(0, MAX_ATTEMPTS - attempts),
            "message": "رمز غير صحيح." if not locked else "تجاوزت عدد المحاولات؛ اطلب رمزًا جديدًا.",
        }
    _save({**state, "digest": "", "attempts": 0})
    expires_at = int(_now() + ELEVATION_TTL_SECONDS)
    token = _sign_elevation(owner_email(), expires_at)
    _audit({"event": "otp_verify", "channel": channel, "status": "verified"})
    return {
        "status": "verified",
        "elevation_token": token,
        "expires_at": expires_at,
        "expires_in_seconds": ELEVATION_TTL_SECONDS,
        "scope": "owner_full_access",
    }


def registration(agent) -> tuple[str, ...]:
    """أدوات التحقق لوكيل المالك (BIXO/DIVA): طلب رمز وتأكيده وفحص الحالة."""
    def request_owner_verification(channel: str = "telegram") -> str:
        """أرسل رمز إثبات هوية إلى بريد المالك المسجّل. لا يعرض الرمز أبدًا."""
        return json.dumps(request_code(channel=channel), ensure_ascii=False)

    def confirm_owner_verification(code: str) -> str:
        """أكّد رمز البريد؛ النجاح يصدر تصريح صلاحيات المالك لمدة 30 دقيقة."""
        return json.dumps(verify_code(code), ensure_ascii=False)

    def owner_verification_status(token: str = "") -> str:
        """اعرض صلاحية تصريح الترفيع الحالي (بلا كشف محتواه)."""
        data = verify_elevation(token or None)
        return json.dumps(
            {"status": "elevated" if data else "not_elevated",
             "expires_at": (data or {}).get("exp"),
             "scope": (data or {}).get("scope")},
            ensure_ascii=False,
        )

    def owner_mail_status() -> str:
        """اعرض جاهزية قناة بريد المالك وخطوة الإصلاح المطلوبة إن كانت متعطلة."""
        return json.dumps(mail_health(), ensure_ascii=False)

    def send_owner_test_email() -> str:
        """أرسل رسالة اختبار حقيقية إلى بريد المالك وأبلغ بالنتيجة الفعلية للقناة."""
        return json.dumps(send_test_mail(), ensure_ascii=False)

    agent.tool_plain(name="owner_mail_status", description=owner_mail_status.__doc__,
                     timeout=30, retries=0)(owner_mail_status)
    agent.tool_plain(name="send_owner_test_email", description=send_owner_test_email.__doc__,
                     timeout=90, retries=0)(send_owner_test_email)
    agent.tool_plain(name="request_owner_verification", description=request_owner_verification.__doc__,
                     timeout=40, retries=0)(request_owner_verification)
    agent.tool_plain(name="confirm_owner_verification", description=confirm_owner_verification.__doc__,
                     timeout=20, retries=0)(confirm_owner_verification)
    agent.tool_plain(name="owner_verification_status", description=owner_verification_status.__doc__,
                     timeout=10, retries=0)(owner_verification_status)
    return ("request_owner_verification", "confirm_owner_verification", "owner_verification_status",
            "owner_mail_status", "send_owner_test_email")


def send_test_mail() -> dict[str, Any]:
    """رسالة اختبار حقيقية لقناة البريد (بلا رمز تحقق) لتأكيد أن القناة تعمل."""
    ok, detail = _send_email(
        "TEST",
        owner_email(),
        subject="BIXO — اختبار قناة البريد",
    )
    _audit({"event": "test_mail", "status": "sent" if ok else "failed", "detail": detail})
    return {
        "status": "sent" if ok else "failed",
        "via": detail if ok else None,
        "detail": None if ok else detail,
        "owner_email": owner_email(),
        "message": (
            "القناة تعمل: افتح بريدك لتأكيد وصول الرسالة."
            if ok else "القناة لا تعمل: راجع detail ونفّذ خطوة الإصلاح المطابقة."
        ),
    }


def mail_health() -> dict[str, Any]:
    """تشخيص قناة البريد: القنوات المتاحة وآخر محاولة ونتيجتها (بلا أي سر)."""
    last: dict[str, Any] = {}
    try:
        lines = AUDIT_FILE.read_text(encoding="utf-8").strip().splitlines()
        for line in reversed(lines):
            row = json.loads(line)
            if row.get("event") in {"otp_request", "test_mail"}:
                last = {k: row.get(k) for k in ("event", "status", "detail", "via", "at")}
                break
    except (OSError, ValueError):
        last = {}
    channels = delivery_channels()
    ready = any(channels[key]["configured"] for key in ("smtp", "n8n_gmail", "resend"))
    fixes = []
    if not channels["smtp"]["configured"]:
        fixes.append("SMTP: ضع BIXOHEROAI_SMTP_USER/PASSWORD (App Password) في ~/.config/bixoheroai/smtp.env")
    fixes.append(
        "n8n Gmail: افتح http://127.0.0.1:5678 → Credentials → «Gmail account» → Reconnect "
        "(الخطأ الحالي: needs to be reconnected)"
    )
    if not channels["resend"]["configured"]:
        fixes.append("أو Resend: أضف BIXOHEROAI_RESEND_API_KEY (طبقة مجانية)")
    return {
        "status": "ready" if ready and (last.get("status") in {"sent", None}) else "needs_action",
        "channels": channels,
        "last_attempt": last,
        "fixes": fixes,
        "owner_email": owner_email(),
    }
