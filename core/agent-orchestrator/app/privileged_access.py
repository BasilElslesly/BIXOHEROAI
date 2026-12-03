"""صلاحيات المالك الكاملة: مُفعّلة بالقرار، محكومة بالإثبات، ومؤرشفة بالدليل.

القرار المعتمد (2026-11-23): للمالك — عبر بوت BIXO/DIVA — صلاحيات كاملة على
النظام، بما فيها الأفعال المدمّرة. لكن «كاملة» تعني **مُوثّقة وقابلة للإنفاذ**،
لا مفتوحة بلا هوية:

1. لا فعل مدمّر بلا ``elevation_token`` صادر من ``owner_otp`` (بريد المالك).
2. لا فعل مدمّر بلا **عبارة تأكيد** يطبعها المالك بنفسه لهذا الفعل تحديدًا.
3. كل فعل مدمّر يأخذ **لقطة استرجاع** قبل التنفيذ (tar.gz) ويُسجَّل في سجل تدقيق
   append-only مع العبارة والهدف والنتيجة.
4. المفتاح الأعلى ``BIXOHEROAI_OWNER_FULL_ACCESS=1`` = تفعيل صريح من المالك،
   وإلا تبقى الأفعال المدمّرة مرفوضة حتى لو صدر التصريح.

الوحدة لا تنفّذ شيئًا بنفسها؛ تُصدر قرارًا مكتوبًا (permit/deny) يستهلكه منفّذ
واحد فقط، وتكتب الأثر.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import tarfile
import time
from pathlib import Path
from typing import Any

from app.owner_otp import verify_elevation

logger = logging.getLogger("bixo.privileged")

AUDIT_FILE = Path(
    os.getenv("BIXO_PRIVILEGED_AUDIT", "/home/basil/BIXOHEROAI/data/security/privileged_audit.jsonl")
)
SNAPSHOT_DIR = Path(
    os.getenv("BIXO_PRIVILEGED_SNAPSHOT_DIR", "/home/basil/BIXOHEROAI/backups/privileged")
)

#: الأفعال التي تُصنَّف مدمّرة وتحتاج إثباتًا + تأكيدًا + لقطة.
DESTRUCTIVE_ACTIONS: dict[str, str] = {
    "delete_path": "أؤكد الحذف",
    "move_path": "أؤكد النقل",
    "overwrite_file": "أؤكد الاستبدال",
    "stop_service": "أؤكد إيقاف الخدمة",
    "disable_service": "أؤكد تعطيل الخدمة",
    "kill_process": "أؤكد قتل العملية",
    "drop_database": "أؤكد حذف القاعدة",
    "force_git": "أؤكد إعادة الكتابة",
    "system_package": "أؤكد تثبيت الحزم",
    "root_command": "أؤكد الأمر الجذري",
}


def full_access_enabled() -> bool:
    return os.getenv("BIXOHEROAI_OWNER_FULL_ACCESS", "0").strip().lower() in {"1", "true", "yes", "on"}


def action_kind(action: str) -> str:
    return str(action or "").strip().lower()


def required_phrase(action: str) -> str:
    return DESTRUCTIVE_ACTIONS.get(action_kind(action), "أؤكد التنفيذ")


def is_destructive(action: str) -> bool:
    return action_kind(action) in DESTRUCTIVE_ACTIONS


def _current_run_id() -> str:
    """run_id الطلب الحالي إن وُجد سياق BASILLIO — وإلا فارغ (حقل اختياري)."""
    try:
        from app.basillio_runtime import current_run_id
        return (current_run_id() or "").strip()
    except Exception:  # noqa: BLE001 — التسجيل خارج دورة تشغيل صالح
        return ""


def _audit_chain_hash(payload: str) -> str:
    """سلسلة hash لمنع العبث: sha256(hash السطر السابق + السطر الجديد)."""
    import hashlib

    prev = ""
    try:
        if AUDIT_FILE.exists():
            with AUDIT_FILE.open("r", encoding="utf-8", errors="replace") as fh:
                for last in fh:
                    pass
                if last:
                    import json as _json
                    try:
                        prev = str(_json.loads(last).get("hash", ""))
                    except Exception:  # noqa: BLE001
                        prev = ""
    except OSError:
        prev = ""
    return hashlib.sha256(f"{prev}\n{payload}".encode("utf-8", errors="replace")).hexdigest()


def _audit(event: dict[str, Any]) -> bool:
    """اكتب حدث تدقيق واحد. يرجع True فقط عند نجاح الكتابة الفعلية.

    كل قيمة نصية تمر عبر _redact (لا توكنات/كلمات مرور)؛ run_id/actor
    تُضاف تلقائيًا عند توافرها؛ السجل append-only بحماية سلسلة hash.
    """
    enriched = {
        **event,
        "actor": str(event.get("actor") or "owner"),
        "run_id": str(event.get("run_id") or _current_run_id() or ""),
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    redacted = {k: (_redact(v) if isinstance(v, str) else v) for k, v in enriched.items()}
    try:
        body = json.dumps(redacted, ensure_ascii=False, sort_keys=True)
        row = {**redacted, "hash": _audit_chain_hash(body)}
        AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True)
        with AUDIT_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(AUDIT_FILE, 0o600)
        return True
    except OSError as exc:
        logger.warning("privileged audit write failed error=%s", type(exc).__name__)
        return False


def read_audit(
    limit: int = 100,
    action: str = "",
    decision: str = "",
    event: str = "",
) -> list[dict[str, Any]]:
    """قراءة سجل الامتيازات (للمالك) — الأخير أولًا مع فلترة اختيارية."""
    if not AUDIT_FILE.exists():
        return []
    rows: list[dict[str, Any]] = []
    try:
        with AUDIT_FILE.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    rows.append({"row": line[:200], "parse": "corrupt"})
                    continue
                if action and str(row.get("action", "")) != action:
                    continue
                if decision and str(row.get("decision", "")) != decision:
                    continue
                if event and str(row.get("event", "")) != event:
                    continue
                rows.append(row)
    except OSError as exc:
        logger.warning("privileged audit read failed error=%s", type(exc).__name__)
        return []
    rows.reverse()
    return rows[: max(1, min(int(limit or 100), 500))]


def link_approval(
    thread_id: str,
    task_ref: str,
    decision: str,
    *,
    actor: str = "owner",
    source: str = "",
) -> bool:
    """اربط قرار الموافقة/الرفض بالعملية المحددة (سجل موحّد)."""
    return _audit({
        "event": "owner_approval",
        "thread_id": str(thread_id or ""),
        "task_ref": str(task_ref or "")[:500],
        "decision": str(decision or ""),
        "source": str(source or ""),
        "actor": actor,
    })


def snapshot(paths: list[str], label: str = "action") -> dict[str, Any]:
    """لقطة استرجاع قبل الفعل المدمّر (ملفات/مجلدات موجودة فقط)."""
    existing = [str(p) for p in paths if Path(p).exists()]
    if not existing:
        return {"status": "skipped", "reason": "no_existing_paths"}
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    archive = SNAPSHOT_DIR / f"{stamp}-{label[:40].replace(' ', '_')}.tar.gz"
    try:
        with tarfile.open(archive, "w:gz") as tar:
            for item in existing:
                tar.add(item, arcname=Path(item).name)
    except (OSError, tarfile.TarError) as exc:
        logger.warning("snapshot failed: %s", type(exc).__name__)
        return {"status": "failed", "reason": type(exc).__name__}
    size = archive.stat().st_size if archive.exists() else 0
    return {"status": "created", "archive": str(archive), "bytes": size, "paths": existing}


def authorize(
    action: str,
    target: str,
    elevation_token: str | None,
    confirm_phrase: str = "",
    *,
    take_snapshot: bool = True,
    actor: str = "owner",
) -> dict[str, Any]:
    """قرار واحد: permit أو deny، مع سبب مكتوب وأثر في السجل."""
    kind = action_kind(action)
    if not kind:
        return {"decision": "deny", "reason": "missing_action"}
    if not is_destructive(kind):
        return {"decision": "allow", "action": kind, "reason": "not_destructive"}

    if not full_access_enabled():
        _audit({"event": "authorize", "action": kind, "target": target, "decision": "deny",
                "reason": "full_access_disabled"})
        return {
            "decision": "deny",
            "reason": "full_access_disabled",
            "message": "صلاحيات المالك الكاملة غير مفعّلة: اضبط BIXOHEROAI_OWNER_FULL_ACCESS=1 بقرار المالك.",
        }

    proof = verify_elevation(elevation_token)
    if proof is None:
        _audit({"event": "authorize", "action": kind, "target": target, "decision": "deny",
                "reason": "identity_not_proven"})
        return {
            "decision": "deny",
            "reason": "identity_not_proven",
            "message": "أثبت الهوية أولًا: اطلب رمزًا على بريد المالك وأكّده، ثم أعد المحاولة بالتصريح.",
        }

    if confirm_phrase.strip() != required_phrase(kind):
        _audit({"event": "authorize", "action": kind, "target": target, "decision": "deny",
                "reason": "confirmation_phrase_mismatch"})
        return {
            "decision": "deny",
            "reason": "confirmation_phrase_mismatch",
            "required_phrase": required_phrase(kind),
            "message": f"لازم تكتب عبارة التأكيد حرفيًا: «{required_phrase(kind)}».",
        }

    snap = {"status": "skipped", "reason": "disabled_by_caller"}
    if take_snapshot:
        snap = snapshot([target] if target else [], label=kind)
        if snap.get("status") == "failed":
            _audit({"event": "authorize", "action": kind, "target": target, "decision": "deny",
                    "reason": "snapshot_failed"})
            return {
                "decision": "deny",
                "reason": "snapshot_failed",
                "message": "تعذّر إنشاء لقطة الاسترجاع؛ لا يُسمح بفعل مدمّر بلا مسار عودة.",
            }

    allow_recorded = _audit({
        "event": "authorize",
        "action": kind,
        "target": target,
        "decision": "allow",
        "actor": actor,
        "proof_subject": proof.get("sub"),
        "elevation_exp": proof.get("exp"),
        "snapshot": snap,
        "phrase_used": required_phrase(kind),
    })
    if not allow_recorded:
        # قبول 5: تعذر التسجيل لا يسمح بفعل خطرة — رفض مغلق مع سبب مكتوب،
        # والفعل يبقى قابلاً لإعادة المحاولة بعد إصلاح مسار السجل.
        return {
            "decision": "deny",
            "reason": "audit_write_failed",
            "message": "تعذّر تسجيل الفعل في سجل الامتيازات؛ الرفض مغلق. أصلح مسار السجل وأعد المحاولة.",
        }
    return {
        "decision": "allow",
        "action": kind,
        "target": target,
        "snapshot": snap,
        "elevation_expires_at": proof.get("exp"),
        "message": "مسموح: الهوية مثبتة والعبارة مطابقة واللقطة أُنشئت.",
    }


def status() -> dict[str, Any]:
    return {
        "full_access_enabled": full_access_enabled(),
        "destructive_actions": sorted(DESTRUCTIVE_ACTIONS),
        "audit_file": str(AUDIT_FILE),
        "snapshot_dir": str(SNAPSHOT_DIR),
        "note": "الفعل المدمّر يحتاج: تفعيل المالك + تصريح بريد + عبارة تأكيد + لقطة استرجاع.",
    }


def registration(agent) -> tuple[str, ...]:
    """أدوات المالك الكاملة: قرار مصرَّح به، ولقطة استرجاع يدوية."""

    def owner_privileged_action(action: str, target: str, elevation_token: str,
                                confirm_phrase: str = "") -> str:
        """اطلب تصريحًا لفعل مدمّر (حذف/نقل/إيقاف خدمة/قتل عملية...) بهوية مثبتة وعبارة تأكيد."""
        return json.dumps(
            authorize(action, target, elevation_token, confirm_phrase),
            ensure_ascii=False,
        )

    def owner_privileged_status() -> str:
        """اعرض حالة صلاحيات المالك الكاملة والأفعال المصنّفة مدمّرة."""
        return json.dumps(status(), ensure_ascii=False)

    def create_recovery_snapshot(targets: str, label: str = "manual") -> str:
        """أنشئ لقطة استرجاع (tar.gz) لمسارات محددة قبل أي تغيير كبير."""
        paths = [item.strip() for item in str(targets).split(",") if item.strip()]
        return json.dumps(snapshot(paths, label=label), ensure_ascii=False)

    def owner_execute_command(command: str, elevation_token: str, confirm_phrase: str = "",
                              cwd: str = "/home/basil/BIXOHEROAI") -> str:
        """نفّذ أمرًا على النظام بصلاحيات المالك بعد إثبات الهوية؛ المدمّر يحتاج عبارة التأكيد."""
        return json.dumps(
            execute_owner_command(command, elevation_token=elevation_token,
                                  confirm_phrase=confirm_phrase, cwd=cwd),
            ensure_ascii=False,
        )

    agent.tool_plain(name="owner_execute_command", description=owner_execute_command.__doc__,
                     timeout=320, retries=0)(owner_execute_command)
    agent.tool_plain(name="owner_privileged_action", description=owner_privileged_action.__doc__,
                     timeout=120, retries=0)(owner_privileged_action)
    agent.tool_plain(name="owner_privileged_status", description=owner_privileged_status.__doc__,
                     timeout=15, retries=0)(owner_privileged_status)
    agent.tool_plain(name="create_recovery_snapshot", description=create_recovery_snapshot.__doc__,
                     timeout=180, retries=0)(create_recovery_snapshot)
    return ("owner_execute_command", "owner_privileged_action", "owner_privileged_status",
            "create_recovery_snapshot")


# --------------------------------------------------------------------------- #
# التنفيذ الفعلي (خلف التصريح): أمر واحد، مخرجات مُخفّرة، وأثر كامل.
# --------------------------------------------------------------------------- #

#: كلمات تجعل الأمر مدمّرًا حتى لو لم يسمِّ المالك الفعل.
_DESTRUCTIVE_HINTS: dict[str, tuple[str, ...]] = {
    "delete_path": (r"\brm\b", r"\brmdir\b", r"\bshred\b", r"\btruncate\b"),
    "force_git": (r"git\s+reset\s+--hard", r"git\s+clean", r"git\s+push\s+.*--force", r"git\s+rebase"),
    "stop_service": (r"systemctl\b.*\b(stop|disable|mask)\b", r"service\s+\S+\s+stop"),
    "kill_process": (r"\bkill\b", r"\bkillall\b", r"\bpkill\b"),
    "drop_database": (r"drop\s+database", r"\bdropdb\b", r"truncate\s+table"),
    "system_package": (r"\bdnf\b\s+(install|remove|erase)", r"\bapt(-get)?\b\s+(install|remove)", r"pip3?\s+install"),
    "root_command": (r"\bsudo\b", r"\bsu\s+-", r"chmod\s+777", r"chown\s+-R"),
}


def classify_command(command: str) -> str | None:
    """يصنّف الأمر: أعلى خطر أولًا، مع تجاهل المسافات الزائدة."""
    import re

    text = f" {str(command or '').lower()} "
    for action, patterns in _DESTRUCTIVE_HINTS.items():
        if any(re.search(pattern, text) for pattern in patterns):
            return action
    return None


def _redact(text: str) -> str:
    import re

    patterns = [
        r"(?i)(password|passwd|token|secret|api[_-]?key)(\s*[=:]\s*)\S+",
        r"(?i)(authorization:\s*bearer\s+)\S+",
    ]
    cleaned = text
    for pattern in patterns:
        cleaned = re.sub(pattern, lambda m: f"{m.group(1)}{m.group(2) if m.lastindex and m.lastindex > 1 else ''}[REDACTED]", cleaned)
    return cleaned


def execute_owner_command(
    command: str,
    *,
    elevation_token: str | None,
    confirm_phrase: str = "",
    cwd: str = "/home/basil/BIXOHEROAI",
    timeout: int = 300,
    actor: str = "owner",
) -> dict[str, Any]:
    """ينفّذ أمرًا واحدًا للمالك بعد إثبات الهوية؛ الأفعال المدمّرة تحتاج عبارة + لقطة."""
    if not full_access_enabled():
        return {"status": "denied", "reason": "full_access_disabled"}
    proof = verify_elevation(elevation_token)
    if proof is None:
        return {"status": "denied", "reason": "identity_not_proven"}

    action = classify_command(command)
    if action:
        gate = authorize(action, cwd, elevation_token, confirm_phrase, actor=actor)
        if gate["decision"] != "allow":
            return {"status": "denied", **gate}

    import subprocess as _sp

    try:
        done = _sp.run(
            ["/bin/bash", "-lc", command],
            cwd=cwd if Path(cwd).is_dir() else "/home/basil/BIXOHEROAI",
            capture_output=True, text=True, timeout=max(5, min(timeout, 900)),
        )
    except (OSError, _sp.SubprocessError) as exc:
        _audit({"event": "execute", "command": command[:500], "status": "error", "reason": type(exc).__name__})
        return {"status": "error", "reason": type(exc).__name__}

    output = _redact(f"{done.stdout}\n{done.stderr}".strip())[:8000]
    _audit({
        "event": "execute", "command": command[:500], "status": "executed",
        "exit_code": done.returncode, "classified_as": action or "non_destructive",
        "actor": actor, "proof_subject": proof.get("sub"),
    })
    return {
        "status": "executed",
        "exit_code": done.returncode,
        "output": output,
        "classified_as": action or "non_destructive",
    }
