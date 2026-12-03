"""دورة تعديل النظام: NIRO يقترح → BASILLIO يدير → VIRA يوافق أمنيًا → BIXO ينفّذ → NIRO يعيد المراجعة.

الغرض: تحويل «تعديل يجب تنفيذه» من كلام إلى سلسلة مراحل موثّقة بترتيب إلزامي
وبوابة أمنية واحدة، بحيث لا يمكن لأي وكيل أن ينفّذ أو يغلق تعديلًا خارج دوره.

المراحل (لا تُختصر):
    proposed ──(VIRA)──> vira_approved ──(BASILLIO)──> executing
                             └──(VIRA)──> vira_blocked (نهائي حتى اقتراح جديد)
    executing ──(BIXO)──> executed ──(NIRO)──> verified | verification_failed

القواعد المحفوظة في هذا الملف:
- VIRA وحده يعطي الحكم الأمني، والبند المرفوض لا يُنفَّذ.
- BASILLIO وحده يصدر أمر التنفيذ، ولا يصدره قبل موافقة VIRA.
- BIXO وحده يعلن التنفيذ.
- NIRO وحده يغلق بالتحقق، ولا يغلق قبل التنفيذ.
- كل حدث يُلحق في `var/change_requests/requests.jsonl` (append-only، قابل للتدقيق).
"""
from __future__ import annotations

import json
import os
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

STORE_DIR = Path(os.getenv("BIXO_CHANGE_REVIEW_DIR", "/home/basil/BIXOHEROAI/var/change_requests"))
STORE_FILE = STORE_DIR / "requests.jsonl"

STAGE_PROPOSED = "proposed"
STAGE_VIRA_APPROVED = "vira_approved"
STAGE_VIRA_BLOCKED = "vira_blocked"
STAGE_EXECUTING = "executing"
STAGE_EXECUTED = "executed"
STAGE_VERIFIED = "verified"
STAGE_FAILED = "verification_failed"
STAGES = (
    STAGE_PROPOSED, STAGE_VIRA_APPROVED, STAGE_VIRA_BLOCKED, STAGE_EXECUTING,
    STAGE_EXECUTED, STAGE_VERIFIED, STAGE_FAILED,
)

#: الوكيل المالك لكل انتقال.
ROLE_PROPOSER = "niro"
ROLE_SECURITY = "vira"
ROLE_SUPERVISOR = "basillio"
ROLE_EXECUTOR = "bixo"
ROLE_VERIFIER = "niro"

MAX_TEXT = 4000
_ID_RE = re.compile(r"^chg-[a-f0-9]{8}$")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _ensure() -> None:
    STORE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)


def _append(event: dict[str, Any]) -> None:
    _ensure()
    payload = {"at": _now(), **event}
    with STORE_FILE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _events() -> list[dict[str, Any]]:
    if not STORE_FILE.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in STORE_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            out.append(record)
    return out


def _state(change_id: str) -> dict[str, Any] | None:
    rows = [row for row in _events() if row.get("id") == change_id]
    if not rows:
        return None
    state: dict[str, Any] = {"id": change_id, "stage": "", "history": len(rows)}
    for row in rows:
        stage = str(row.get("stage") or "")
        if stage:
            state["stage"] = stage
        for key in ("title", "detail", "risk", "evidence", "verdict_reason",
                    "execution_order", "executed_evidence", "verification_evidence",
                    "discoverer", "registered_by", "finding_id", "evidence_source",
                    "locator", "dedupe_key", "registration_note", "correction_note",
                    "summary", "investigations"):
            if row.get(key):
                state[key] = row[key]
        state["updated_at"] = row.get("at")
        if row.get("kind") == "investigation":
            state["investigations"] = int(state.get("investigations") or 0) + 1
    return state


def _deny(reason: str) -> dict[str, Any]:
    return {"status": "refused", "reason": reason}


def _text(value: str, limit: int = MAX_TEXT) -> str:
    return str(value or "").strip()[:limit]


def submit_change(title: str, detail: str, risk: str = "", evidence: str = "",
                  actor: str = ROLE_PROPOSER) -> dict[str, Any]:
    """NIRO (أو من ينوب) يسجّل تعديلًا مقترحًا. لا تنفيذ ولا موافقة هنا."""
    if actor != ROLE_PROPOSER:
        return _deny(f"الاقتراح من {ROLE_PROPOSER} فقط؛ الطالب {actor}.")
    clean_title, clean_detail = _text(title, 240), _text(detail)
    if len(clean_title) < 8 or len(clean_detail) < 20:
        return _deny("العنوان (8 أحرف) والتفصيل (20 حرفًا) مطلوبان.")
    change_id = f"chg-{uuid.uuid4().hex[:8]}"
    _append({"id": change_id, "stage": STAGE_PROPOSED, "actor": actor,
             "title": clean_title, "detail": clean_detail,
             "risk": _text(risk, 1200), "evidence": _text(evidence, 2000),
             "dedupe_key": f"title:{_norm(clean_title)[:80]}"})
    return {"status": "proposed", "id": change_id, "stage": STAGE_PROPOSED,
            "next": f"مراجعة أمنية من {ROLE_SECURITY} ثم أمر تنفيذ من {ROLE_SUPERVISOR}."}


def security_verdict(change_id: str, verdict: str, reason: str,
                     actor: str = ROLE_SECURITY) -> dict[str, Any]:
    """VIRA يحكم أمنيًا. لا يمكن تجاوزه لأي سبب."""
    if actor != ROLE_SECURITY:
        return _deny(f"الحكم الأمني من {ROLE_SECURITY} فقط؛ الطالب {actor}.")
    state = _state(change_id)
    if state is None:
        return {"status": "not_found", "id": change_id}
    if state["stage"] != STAGE_PROPOSED:
        return _deny(f"الحكم الأمني مسموح في مرحلة {STAGE_PROPOSED} فقط؛ الحالة {state['stage']}.")
    decision = str(verdict or "").strip().lower()
    if decision not in {"approve", "block"}:
        return _deny("verdict يجب أن يكون approve أو block.")
    reason_text = _text(reason, 1500)
    if len(reason_text) < 10:
        return _deny("سبب الحكم الأمني مطلوب (10 أحرف على الأقل).")
    stage = STAGE_VIRA_APPROVED if decision == "approve" else STAGE_VIRA_BLOCKED
    _append({"id": change_id, "stage": stage, "actor": actor,
             "verdict": decision, "verdict_reason": reason_text})
    return {"status": stage, "id": change_id, "stage": stage,
            "next": ("أمر تنفيذ من BASILLIO إلى BIXO." if decision == "approve"
                     else "البند موقوف أمنيًا؛ لا تنفيذ.")}


def order_execution(change_id: str, order: str, actor: str = ROLE_SUPERVISOR) -> dict[str, Any]:
    """BASILLIO يصدر أمر التنفيذ لـBIXO بعد موافقة VIRA حصرًا."""
    if actor != ROLE_SUPERVISOR:
        return _deny(f"أمر التنفيذ من {ROLE_SUPERVISOR} فقط؛ الطالب {actor}.")
    state = _state(change_id)
    if state is None:
        return {"status": "not_found", "id": change_id}
    if state["stage"] == STAGE_VIRA_BLOCKED:
        return _deny("البند موقوف أمنيًا من VIRA؛ لا أمر تنفيذ.")
    if state["stage"] != STAGE_VIRA_APPROVED:
        return _deny(f"لا أمر تنفيذ قبل موافقة VIRA؛ الحالة {state['stage']}.")
    order_text = _text(order, 2000)
    if len(order_text) < 10:
        return _deny("نص أمر التنفيذ مطلوب.")
    _append({"id": change_id, "stage": STAGE_EXECUTING, "actor": actor,
             "execution_order": order_text, "assigned_to": ROLE_EXECUTOR})
    return {"status": "ordered", "id": change_id, "stage": STAGE_EXECUTING,
            "assigned_to": ROLE_EXECUTOR, "next": f"تنفيذ ثم إعلان من {ROLE_EXECUTOR}، ثم تحقق من {ROLE_VERIFIER}."}


def mark_executed(change_id: str, evidence: str, actor: str = ROLE_EXECUTOR) -> dict[str, Any]:
    """BIXO يعلن التنفيذ بدليل. لا إعلان بلا أمر تنفيذ سابق."""
    if actor != ROLE_EXECUTOR:
        return _deny(f"إعلان التنفيذ من {ROLE_EXECUTOR} فقط؛ الطالب {actor}.")
    state = _state(change_id)
    if state is None:
        return {"status": "not_found", "id": change_id}
    if state["stage"] != STAGE_EXECUTING:
        return _deny(f"لا تنفيذ قبل أمر BASILLIO؛ الحالة {state['stage']}.")
    evidence_text = _text(evidence, 2000)
    if len(evidence_text) < 10:
        return _deny("دليل التنفيذ مطلوب (مخرجات/اختبار).")
    _append({"id": change_id, "stage": STAGE_EXECUTED, "actor": actor,
             "executed_evidence": evidence_text})
    return {"status": "executed", "id": change_id, "stage": STAGE_EXECUTED,
            "next": f"مراجعة تحقق نهائية من {ROLE_VERIFIER}."}


def verify_result(change_id: str, ok: bool, evidence: str, actor: str = ROLE_VERIFIER) -> dict[str, Any]:
    """NIRO يعيد المراجعة ويغلق: مُتحقَّق أو فاشل (بلا إغلاق بلا مراجعة)."""
    if actor != ROLE_VERIFIER:
        return _deny(f"التحقق النهائي من {ROLE_VERIFIER} فقط؛ الطالب {actor}.")
    state = _state(change_id)
    if state is None:
        return {"status": "not_found", "id": change_id}
    if state["stage"] != STAGE_EXECUTED:
        return _deny(f"لا تحقق قبل تنفيذ معلن؛ الحالة {state['stage']}.")
    evidence_text = _text(evidence, 2000)
    if len(evidence_text) < 10:
        return _deny("دليل التحقق مطلوب.")
    stage = STAGE_VERIFIED if ok else STAGE_FAILED
    _append({"id": change_id, "stage": stage, "actor": actor,
             "verification_evidence": evidence_text})
    return {"status": stage, "id": change_id, "stage": stage}


def list_changes(stage: str = "", limit: int = 20) -> dict[str, Any]:
    """يعرض التعديلات وحالتها الحالية (قراءة)."""
    wanted = str(stage or "").strip().lower()
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in reversed(_events()):
        change_id = str(row.get("id") or "")
        if not change_id or change_id in seen or not _ID_RE.match(change_id):
            continue
        state = _state(change_id)
        if state is None:
            continue
        seen.add(change_id)
        if wanted and state["stage"] != wanted:
            continue
        rows.append(state)
        if len(rows) >= max(1, min(int(limit or 20), 100)):
            break
    return {"count": len(rows), "stage_filter": wanted or None, "changes": rows}


# --------------------------------------------------------------------------- #
# اكتشاف الفجوات: NIRO يبلّغ بدليل، وBASILLIO يتحقق ثم يسجّل — لا تسجيل تلقائي.
# --------------------------------------------------------------------------- #

#: أسماء الأدوات المقبولة كمصدر دليل (كلها قراءة عند NIRO).
EVIDENCE_TOOL_ALLOWLIST = frozenset({
    "search_bixo_workspace",
    "read_bixo_workspace_file",
    "list_bixo_workspace_files",
    "list_bixo_services",
    "list_background_processes",
    "read_process_output",
    "list_change_requests",
    "ask_sira_knowledge",
    "list_sira_tasks",
    "get_flowplan_plan",
    "probe_model_providers",
    "inspect_public_github_repository",
    "check_external_connector",
    "list_external_connectors",
})

FINDING_PENDING = "pending_verification"
FINDING_REGISTERED = "registered"
FINDING_REJECTED = "rejected"
FINDING_DUPLICATE = "duplicate"

MIN_EVIDENCE_QUOTE = 40
MIN_DESCRIPTION = 40

#: مواقع مقبولة للدليل: ملف/خدمة/مهمة/رابط — تمنع «رأي» بلا موضع.
_LOCATOR_RE = re.compile(
    r"(?:[\w./-]+\.(?:py|md|json|jsonl|service|toml|yaml|yml|env|sh))"
    r"|(?:[\w@.-]+\.service)"
    r"|(?:task\s*#?\d+)"
    r"|(?:https?://[^\s]+)",
    re.I,
)


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().casefold())


def _locator_ok(locator: str) -> bool:
    return bool(_LOCATOR_RE.search(str(locator or "")))


def _locator_tokens(locator: str) -> set[str]:
    """كلمات مميزة من الموضع ليجب أن يظهر أحدها داخل اقتباس الدليل."""
    text = str(locator or "").strip()
    tokens: set[str] = set()
    for chunk in re.split(r"[\s,;/]+", text):
        chunk = chunk.strip().strip('"\'')
        if not chunk:
            continue
        if chunk.lower().startswith("task"):
            digits = re.sub(r"\D", "", chunk)
            if digits:
                tokens.add(digits)
            continue
        name = chunk.rstrip("/").split("/")[-1]
        stem = name.split(".")[0]
        for candidate in (name, stem):
            if len(candidate) >= 6:
                tokens.add(candidate.casefold())
    return tokens


def _quote_mentions_locator(quote: str, locator: str) -> bool:
    tokens = _locator_tokens(locator)
    if not tokens:
        return True
    haystack = str(quote or "").casefold()
    return any(token in haystack for token in tokens)


def report_gap(title: str, description: str, evidence_source: str, evidence_quote: str,
               locator: str, risk: str = "", actor: str = ROLE_PROPOSER) -> dict[str, Any]:
    """NIRO يبلّغ عن فجوة بدليل. **لا يُنشئ Change Request**.

    المخرج «بانتظار تحقق BASILLIO». أي بلاغ بلا مصدر أداة معتمد أو بلا اقتباس
    دليل أو بلا موضع محدد يُرفض فورًا، حتى لا يتحول رأي أو هلوسة إلى مهمة.
    """
    if actor != ROLE_PROPOSER:
        return _deny(f"بلاغ الفجوة من {ROLE_PROPOSER} فقط؛ الطالب {actor}.")
    tool = str(evidence_source or "").strip()
    quote = _text(evidence_quote, 2000)
    where = _text(locator, 300)
    desc = _text(description)
    if tool not in EVIDENCE_TOOL_ALLOWLIST:
        return _deny(f"مصدر الدليل غير مقبول: {tool or '<empty>'} — استخدم أداة قراءة معتمدة.")
    if len(desc) < MIN_DESCRIPTION:
        return _deny(f"وصف الفجوة يجب أن يكون {MIN_DESCRIPTION} حرفًا على الأقل ومحددًا.")
    if len(quote) < MIN_EVIDENCE_QUOTE:
        return _deny(f"اقتباس الدليل من مخرج الأداة مطلوب ({MIN_EVIDENCE_QUOTE} حرفًا على الأقل).")
    if not _locator_ok(where):
        return _deny("موضع الدليل مطلوب: مسار ملف، أو وحدة systemd، أو رقم مهمة، أو رابط.")
    finding_id = f"gap-{uuid.uuid4().hex[:8]}"
    _append({
        "id": finding_id, "kind": "gap_finding", "stage": FINDING_PENDING, "actor": actor,
        "title": _text(title, 240), "detail": desc, "risk": _text(risk, 1200),
        "evidence_source": tool, "evidence_quote": quote, "locator": where,
        "dedupe_key": f"{_norm(where)}|{_norm(_text(title, 120))[:80]}",
    })
    return {
        "status": FINDING_PENDING, "id": finding_id,
        "next": f"تحقق {ROLE_SUPERVISOR}: دليل كافٍ ⇒ Change Request باسم {ROLE_PROPOSER}؛ غير كافٍ ⇒ رفض.",
    }


def _finding(finding_id: str) -> dict[str, Any] | None:
    rows = [row for row in _events() if row.get("id") == finding_id]
    if not rows:
        return None
    state: dict[str, Any] = {"id": finding_id, "stage": "", "history": len(rows)}
    for row in rows:
        for key in ("stage", "title", "detail", "risk", "evidence_source",
                    "evidence_quote", "locator", "dedupe_key", "reason", "change_id"):
            if row.get(key):
                state[key] = row[key]
        state["updated_at"] = row.get("at")
    return state


def pending_findings(limit: int = 20) -> dict[str, Any]:
    """بلاغات NIRO التي تنتظر تحقق BASILLIO."""
    rows, seen = [], set()
    for row in reversed(_events()):
        fid = str(row.get("id") or "")
        if not fid.startswith("gap-") or fid in seen:
            continue
        seen.add(fid)
        state = _finding(fid)
        if state and state.get("stage") == FINDING_PENDING:
            rows.append(state)
        if len(rows) >= max(1, min(int(limit or 20), 100)):
            break
    return {"count": len(rows), "findings": rows}


def _open_dedupe_keys() -> dict[str, str]:
    """مفاتيح التكرار للتعديلات المفتوحة (غير المنتهية)."""
    open_stages = {STAGE_PROPOSED, STAGE_VIRA_APPROVED, STAGE_EXECUTING, STAGE_EXECUTED}
    keys: dict[str, str] = {}
    seen: set[str] = set()
    for row in reversed(_events()):
        change_id = str(row.get("id") or "")
        if not change_id.startswith("chg-") or change_id in seen:
            continue
        seen.add(change_id)
        state = _state(change_id) or {}
        if state.get("stage") in open_stages and state.get("dedupe_key"):
            keys[str(state["dedupe_key"])] = change_id
    return keys


def verify_and_register_gap(finding_id: str, actor: str = ROLE_SUPERVISOR) -> dict[str, Any]:
    """BASILLIO يتحقق من الدليل ثم — فقط عند كفايته — ينشئ Change Request باسم NIRO."""
    if actor != ROLE_SUPERVISOR:
        return _deny(f"التحقق والتسجيل من {ROLE_SUPERVISOR} فقط؛ الطالب {actor}.")
    finding = _finding(finding_id)
    if finding is None:
        return {"status": "not_found", "id": finding_id}
    if finding.get("stage") != FINDING_PENDING:
        return _deny(f"البلاغ ليس قيد التحقق؛ حالته {finding.get('stage')}.")

    # (2) تحقق الدليل: مصدر أداة معتمد + اقتباس كافٍ + موضع محدد.
    problems: list[str] = []
    if str(finding.get("evidence_source")) not in EVIDENCE_TOOL_ALLOWLIST:
        problems.append("مصدر الدليل غير معتمد")
    if len(str(finding.get("evidence_quote") or "")) < MIN_EVIDENCE_QUOTE:
        problems.append("اقتباس الدليل غير كافٍ")
    if not _locator_ok(str(finding.get("locator") or "")):
        problems.append("الموضع غير محدد")
    quote = str(finding.get("evidence_quote") or "")
    detail = str(finding.get("detail") or "")
    if _norm(detail)[:60] and _norm(detail)[:60] in _norm(quote):
        problems.append("الاقتباس يعيد صياغة الوصف لا مخرج أداة")
    if not _quote_mentions_locator(quote, str(finding.get("locator") or "")):
        problems.append("الاقتباس لا يذكر الموضع المذكور (دليل غير مرتبط)")
    if problems:
        _append({"id": finding_id, "kind": "gap_finding", "stage": FINDING_REJECTED,
                 "actor": actor, "reason": "; ".join(problems)})
        return {"status": FINDING_REJECTED, "id": finding_id, "problems": problems,
                "note": "لم يُنشأ أي Change Request — الحوكمة تمنع تحويل رأي بلا دليل إلى مهمة."}

    # (3) منع التكرار: تعديل مفتوح أو بلاغ معلّق بنفس المفتاح.
    dedupe_key = str(finding.get("dedupe_key") or "")
    title_key = f"title:{_norm(str(finding.get('title') or ''))[:80]}"
    open_keys = _open_dedupe_keys()
    existing = open_keys.get(dedupe_key) or open_keys.get(title_key)
    if existing:
        _append({"id": finding_id, "kind": "gap_finding", "stage": FINDING_DUPLICATE,
                 "actor": actor, "reason": f"طلب مفتوح مطابق: {existing}"})
        return {"status": FINDING_DUPLICATE, "id": finding_id, "existing_change_id": existing}

    # (4) إنشاء الطلب باسم NIRO مع توضيح من سجّله.
    change_id = f"chg-{uuid.uuid4().hex[:8]}"
    _append({
        "id": change_id, "stage": STAGE_PROPOSED, "actor": actor,
        "discoverer": ROLE_PROPOSER, "registered_by": actor,
        "finding_id": finding_id,
        "title": finding.get("title") or "فجوة مكتشفة",
        "detail": finding.get("detail"),
        "risk": finding.get("risk"),
        "evidence_source": finding.get("evidence_source"),
        "evidence_quote": quote,
        "locator": finding.get("locator"),
        "evidence": f"[{finding.get('evidence_source')}] {quote}"[:2000],
        "dedupe_key": dedupe_key,
        "registration_note": (
            f"اكتشفها {ROLE_PROPOSER} وسجّلها {actor} بعد التحقق من الدليل؛ "
            "التسجيل لا يعني موافقة أمنية ولا أمر تنفيذ."
        ),
    })
    _append({"id": finding_id, "kind": "gap_finding", "stage": FINDING_REGISTERED,
             "actor": actor, "change_id": change_id})
    return {
        "status": FINDING_REGISTERED, "id": finding_id, "change_id": change_id,
        "stage": STAGE_PROPOSED, "discoverer": ROLE_PROPOSER, "registered_by": actor,
        "next": f"مراجعة أمنية من {ROLE_SECURITY} ثم أمر تنفيذ من {ROLE_SUPERVISOR}.",
    }


INVESTIGATION_ROLES = frozenset({ROLE_EXECUTOR, ROLE_PROPOSER, ROLE_SECURITY, ROLE_SUPERVISOR})


def record_investigation(change_id: str, actor: str, summary: str, evidence_source: str,
                         evidence_quote: str = "", locator: str = "") -> dict[str, Any]:
    """يسجّل نتيجة تحقيق دورٍ ما (قراءة فقط) دون تغيير مرحلة التعديل."""
    if actor not in INVESTIGATION_ROLES:
        return _deny(f"دور غير مخوَّل بالتحقيق: {actor}.")
    state = _state(change_id)
    if state is None:
        return {"status": "not_found", "id": change_id}
    if state.get("stage") != STAGE_PROPOSED:
        return _deny(f"التحقيق يُسجَّل في مرحلة {STAGE_PROPOSED} فقط؛ الحالية {state.get('stage')}.")
    text = _text(summary, 2000)
    if len(text) < 20:
        return _deny("ملخص التحقيق قصير جدًا؛ اذكر ما فحصته وما وجدته.")
    _append({
        "id": change_id, "kind": "investigation", "actor": actor, "stage": STAGE_PROPOSED,
        "summary": text, "evidence_source": _text(evidence_source, 120),
        "evidence_quote": _text(evidence_quote, 1200), "locator": _text(locator, 300),
        "note_only": True,
    })
    return {"status": "recorded", "id": change_id, "stage": STAGE_PROPOSED, "actor": actor}


def correct_discovery(change_id: str, actual_discoverer: str, note: str,
                      actor: str = ROLE_SUPERVISOR) -> dict[str, Any]:
    """تصحيح أمين لمن اكتشف الفجوة فعلًا (السجل append-only؛ لا محو للتاريخ)."""
    if actor != ROLE_SUPERVISOR:
        return _deny(f"تصحيح النسبة من {ROLE_SUPERVISOR} فقط؛ الطالب {actor}.")
    state = _state(change_id)
    if state is None:
        return {"status": "not_found", "id": change_id}
    actual = _text(actual_discoverer, 80)
    reason = _text(note, 800)
    if not actual or not reason:
        return _deny("التصحيح يحتاج اسم المكتشف الفعلي وسببًا مكتوبًا.")
    _append({
        "id": change_id, "kind": "provenance_correction", "actor": actor,
        "previous_discoverer": state.get("discoverer"),
        "discoverer": actual, "correction_note": reason,
    })
    return {"status": "corrected", "id": change_id, "discoverer": actual,
            "previous_discoverer": state.get("discoverer")}
