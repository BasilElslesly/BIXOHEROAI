"""مراجعة سجل القدرات: جرد البنود، تصنيف كل بند، ترشيح مالكه، وقرار المالك.

سجل القدرات بيانات مملوكة لـBASILLIO بعد إلغاء وكيل XIRA (قرار المالك 2026-11-22).
البند بلا وكيل مخصص يظهر بمالك "unassigned" ولا يُنفَّذ.

الفكرة الحاكمة:
- الجرد **يُقاس من الملفات الفعلية** لا من تقرير قديم: وجود المصدر، حالة الكتالوج،
  نص المهارة/الإضافة، الاعتمادات المطلوبة، والمخاطر.
- التصنيف لا يعني دمجًا. تغيير الملكية أو الحالة لا يحدث إلا بقرار مالك صريح
  مسجَّل في سجل تدقيق قابل للإعادة (append-only)، ومع تحقق فعلي بعد التطبيق.
- `ported` لا تُكتب أبدًا من هنا: الدمج الفعلي يُثبت باختبار ثم يُسجَّل، لا بقرار إداري.
- كل قرار يحمل بصمة إصدار (sha256) للبند، فقرار قديم على نسخة تغيّرت يُرفض
  (`stale`) بدل تطبيقه على بيانات مختلفة. والقرار المكرر لنفس البند يُرفض
  (`duplicate`) حتى لا يُعاد النقل أو يُحسب مرتين.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app import capability_claims as xr

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
VENDOR_ROOT = WORKSPACE_ROOT / "vendor" / "hermes-agent"
SKILLS_CATALOG = WORKSPACE_ROOT / "skills" / "skills_catalog.json"
#: حالة تشغيل قابلة للكتابة داخل الخدمة: data/ وlogs/ للقراءة فقط في وحدة النظام.
REVIEW_ROOT = Path("/home/basil/BIXOHEROAI/var/capabilities")
PROPOSALS_FILE = REVIEW_ROOT / "proposals.json"
AUDIT_FILE = REVIEW_ROOT / "audit.jsonl"
REQUESTS_FILE = REVIEW_ROOT / "requests.jsonl"
MAX_TEXT = 20000

logger = logging.getLogger(__name__)

DECISIONS = ("approve", "reject", "defer")

#: تصنيفات المهمة الثمانية.
CLASSES = (
    "skill",
    "tool_integration",
    "capability",
    "infrastructure",
    "duplicate",
    "already_owned",
    "out_of_scope",
    "needs_investigation",
)

#: التصنيف الافتراضي للوكيل حسب فئة المهارة (يُستخدم فقط عند غياب مالك/قرار).
CATEGORY_OWNER = {
    "blockchain": "tiro",
    "finance": "tiro",
    "trading": "tiro",
    "mlops": "niro",
    "devops": "niro",
    "mcp": "niro",
    "autonomous-ai-agents": "niro",
    "data-science": "sira",
    "research": "sira",
    "security": "vira",
    "communication": "basillio",
    "productivity": "basillio",
    "note-taking": "basillio",
    "email": "basillio",
    "social-media": "wavica",
    "media": "diva",
    "creative": "diva",
    "software-development": "bixo",
    "web-development": "bixo",
    "web": "sira",
    "dogfood": "bixo",
}

#: إضافات Hermes: تصنيف صريح بعد قراءة وظيفتها (19 إضافة، مراجعة واحدة واحدة).
PLUGIN_CLASS = {
    "browser": "duplicate",
    "web": "duplicate",
    "image_gen": "duplicate",
    "video_gen": "duplicate",
    "config_backends": "already_owned",
    "cron_providers": "infrastructure",
    "dashboard_auth": "infrastructure",
    "disk-cleanup": "out_of_scope",
    "google_meet": "tool_integration",
    "teams_pipeline": "tool_integration",
    "platforms": "infrastructure",
    "hermes-achievements": "out_of_scope",
    "computer_use": "already_owned",
    "memory": "already_owned",
    "kanban": "already_owned",
    "delegation": "already_owned",
    "security-guidance": "already_owned",
    "context_engine": "already_owned",
    "model-providers": "already_owned",
}

#: دليل التنفيذ القائم داخل BIXO (لمنع ادّعاء تكامل غير موجود).
IMPLEMENTED_EVIDENCE = {
    "plugin:browser": "browse_page_readonly + browse_public_webpage_with_brave + desktop_commander",
    "plugin:web": "browse_page_readonly + browse_public_webpage_with_brave (app/fetch_tools.py)",
    "plugin:image_gen": "app/media_tools.py (diva_generate_image / diva_edit_image)",
    "plugin:video_gen": "app/media_tools.py (diva_generate_video)",
    "plugin:config_backends": "app/connectors.py (سجل 12 موصلًا)",
    "plugin:memory": "app/memory.py + Basil Memories",
    "plugin:kanban": "app/kanban.py + app/kanban_tools.py",
    "plugin:delegation": "app/basillio_runtime.py (delegate_to_specialist)",
    "plugin:security-guidance": "app/approval_policy.py + app/content_guard.py",
    "plugin:context_engine": "app/context_shaping.py + app/context_manager.py",
    "plugin:model-providers": "app/model_router.py",
    "plugin:computer_use": "app/computer_control.py + app/device_tools.py",
}

CREDENTIAL_RE = re.compile(
    r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*(?:KEY|TOKEN|SECRET|PASSWORD|CREDENTIALS?))\b"
)
#: عبارات تدل على أن البند *يطلب* اعتمادًا، لا أن نصه يذكر كلمة "api key" عرضًا.
CREDENTIAL_REQUIREMENT_RE = re.compile(
    r"(?:requires?|needs?|must|set|export|provide|obtain|get|create)\s+(?:an?\s+)?"
    r"(?:(?-i:[A-Z][A-Z0-9_]{3,})|api[ _]key|access[ _]token|token|credential|account|subscription)",
    re.I,
)
#: نفي صريح: "لا تحتاج مفتاحًا" أو "بلا اعتماد" لا يُحسب متطلبًا.
CREDENTIAL_NEGATION_RE = re.compile(r"(?:no|without|not?)\s+(?:an?\s+)?(?:api[ _]key|token|account|credential)", re.I)
CREDENTIAL_SIGNUP_RE = re.compile(r"\b(sign[ _]?up|register (?:for|an) (?:api|account)|create an account|free api key)\b", re.I)
BINARY_RE = re.compile(
    r"\b(xh|curl|git|gh|docker|podman|kubectl|aws|gcloud|az|ollama|n8n|ffmpeg|node|npm|npx|uv|pip|"
    r"playwright|chromium|stripe|himalaya|openhue|jq|rg|aria2|yt-dlp|whisper|manim|pandoc)\b"
)
#: الفئات التي تكون مهاراتها قدرة تشغيلية تحتاج بيئة/كودًا لا إجراءً نصيًا فقط.
CAPABILITY_CATEGORIES = {"mlops", "devops", "mcp", "autonomous-ai-agents", "data-science"}
#: الفئات التي مهاراتها تكامل مع خدمة خارجية بطبيعتها.
INTEGRATION_CATEGORIES = {"payments", "smart-home", "blockchain", "email", "social-media"}
RISK_RES = {
    "destructive": re.compile(
        r"\b(rm -rf|drop (?:table|database)|truncate (?:table|database)|wipe (?:the )?(?:disk|drive)|"
        r"reset --hard|format (?:the )?(?:disk|drive|partition)|delete (?:files?|director(?:y|ies)|bucket|records?|rows?))\b",
        re.I,
    ),
    "financial": re.compile(
        r"\b(payment link|stripe|invoice|billing|charge the card|refund|wire transfer|bank account|place (?:an )?order)\b",
        re.I,
    ),
    "security_offensive": re.compile(
        r"\b(jailbreak|exploit(?:ation)?|penetration test|pentest|payload|privilege escalation|backdoor)\b", re.I
    ),
    "system_change": re.compile(
        r"\b(systemctl|sudo |kernel module|firmware|docker daemon|iptables|firewall rule)\b", re.I
    ),
    "external_action": re.compile(
        r"\b(publish|post (?:a )?tweet|send (?:an )?(?:email|message|dm)|deploy|place (?:an )?order|"
        r"execute (?:a )?trade|join (?:the )?(?:call|meeting))\b",
        re.I,
    ),
    "personal_data": re.compile(
        r"\b(biometric|medical record|health record|precise location|contact list|email inbox|"
        r"calendar events|photo library)\b",
        re.I,
    ),
}
OUT_OF_SCOPE_CATEGORIES = {"gaming"}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _read(path: Path, limit: int = MAX_TEXT) -> str:
    try:
        if path.is_file():
            return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        pass
    return ""


def _front_matter(text: str) -> dict[str, str]:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    fields: dict[str, str] = {}
    for line in text[3:end].splitlines():
        if ":" in line and not line.startswith((" ", "\t")):
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip().strip('"')
    return fields


def _skill_path(item: dict[str, Any]) -> Path:
    return VENDOR_ROOT / str(item.get("hermes_source") or "")


def _plugin_path(item: dict[str, Any]) -> Path:
    return VENDOR_ROOT / str(item.get("hermes_source") or "")


def _source_path(item: dict[str, Any]) -> Path:
    return _skill_path(item) if item.get("kind") == "skill" else _plugin_path(item)


def _catalog() -> dict[str, dict[str, Any]]:
    try:
        payload = json.loads(SKILLS_CATALOG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {
        str(entry.get("name")): entry
        for entry in payload.get("skills", [])
        if entry.get("name")
    }


def _description(item: dict[str, Any], text: str) -> str:
    if item.get("kind") == "skill":
        described = _front_matter(text).get("description", "").strip()
        if described:
            return described
    else:
        meta = _front_matter(text)
        described = (meta.get("description") or meta.get("summary") or "").strip()
        if described:
            return described
        for line in text.splitlines()[:40]:
            line = line.strip()
            if line and not line.startswith(("#", ">", "|", "-", "*", "`")):
                return line[:240]
    return str(item.get("title") or item.get("name") or "")


def _dependencies(item: dict[str, Any], text: str) -> dict[str, Any]:
    env_vars = sorted({match for match in CREDENTIAL_RE.findall(text)})[:8]
    binaries = sorted({match for match in BINARY_RE.findall(text)})[:8]
    words: list[str] = []
    requirement = CREDENTIAL_REQUIREMENT_RE.search(text)
    if requirement and not CREDENTIAL_NEGATION_RE.search(
        text[max(0, requirement.start() - 40) : requirement.end()]
    ):
        words.append("explicit_requirement")
    if CREDENTIAL_SIGNUP_RE.search(text):
        words.append("signup")
    needs_credentials = bool(env_vars) or bool(words)
    if item.get("kind") == "plugin":
        for depth in range(2):
            yaml_text = _read(_plugin_path(item) / "plugin.yaml")
            if yaml_text:
                binaries = sorted({*binaries, *(m for m in BINARY_RE.findall(yaml_text))})[:8]
                break
            _ = depth
    return {
        "credentials": needs_credentials,
        "env_vars": env_vars,
        "credential_hints": words,
        "binaries": binaries,
    }


def _risks(item: dict[str, Any], text: str, deps: dict[str, Any]) -> list[str]:
    risks = [name for name, pattern in RISK_RES.items() if pattern.search(text)]
    if deps.get("credentials"):
        risks.append("integration_credentials")
    if item.get("kind") == "plugin" and item.get("status") != "ported":
        risks.append("new_runtime_hook")
    if item.get("status") == "held":
        risks.append("no_owner_yet")
    return sorted(set(risks))


def _classify(
    item: dict[str, Any], source_exists: bool, described: bool, text: str, deps: dict[str, Any]
) -> tuple[str, str, bool]:
    """يرجع (التصنيف، سبب التصنيف، أولوية المراجعة)."""
    name = str(item.get("name") or "")
    decision = item.get("decision") if isinstance(item.get("decision"), dict) else {}
    if decision.get("verdict") == "reject":
        return "out_of_scope", f"قرار مالك سابق بالرفض: {decision.get('rationale', '')[:160]}", False
    if not source_exists:
        return "needs_investigation", f"مصدر البند غير موجود على القرص: {item.get('hermes_source')}", True
    if not described:
        return "needs_investigation", "لا يوجد وصف مقروء (front matter/README) لتحديد الوظيفة والمخاطر", True
    if item.get("kind") == "plugin" and name in PLUGIN_CLASS:
        cls = PLUGIN_CLASS[name]
        evidence = IMPLEMENTED_EVIDENCE.get(str(item.get("id")))
        reason = {
            "duplicate": f"القدرة موجودة أصلًا في BIXO: {evidence or 'مكوّن قائم'} — لا نسخة ثانية",
            "already_owned": f"دُمج فعلًا في BIXO: {evidence or 'مكوّن قائم'}",
            "infrastructure": "إضافة بنية تحتية/تشغيل (جدولة، مصادقة لوحة، منصات، وصلات)",
            "tool_integration": "تكامل خارجي يتطلب اعتمادًا وحسابًا لدى خدمة خارجية",
            "out_of_scope": str(item.get("note") or "خارج نطاق المنتج"),
        }[cls]
        return cls, reason, cls == "needs_investigation"
    category = str(item.get("category") or "")
    leaf = category.rsplit("/", 1)[-1]
    if item.get("status") == "ported":
        evidence = IMPLEMENTED_EVIDENCE.get(str(item.get("id")), "مكوّن BIXO قائم")
        return "already_owned", f"الحالة ported: دُمج فعلًا ({evidence})", False
    if leaf in OUT_OF_SCOPE_CATEGORIES:
        return "out_of_scope", f"فئة «{leaf}» خارج نطاق BIXO (ترفيه/ألعاب)", False
    if item.get("kind") == "skill":
        if deps.get("credentials"):
            what = ", ".join([*deps.get("env_vars", [])[:3], *deps.get("credential_hints", [])[:2]])
            return "tool_integration", f"مهارة تقود خدمة خارجية باعتماد صريح ({what})", False
        if leaf in INTEGRATION_CATEGORIES:
            return "tool_integration", f"فئة «{leaf}» تكامل خارجي بطبيعتها (حساب/خدمة لدى طرف ثالث)", False
        if leaf in CAPABILITY_CATEGORIES and deps.get("binaries"):
            what = ", ".join(deps.get("binaries", [])[:4])
            return "capability", f"تحتاج بيئة تشغيل/أدوات فعلية ({what}) لا مجرد إجراء نصي", True
        return "skill", "إجراء مرجعي قابل للدمج في كتالوج المهارات بلا اعتماد خارجي", False
    return "capability", "إضافة تتطلب تنفيذًا برمجيًا داخل BIXO قبل أي تفعيل", True


def _proposed_owner(
    item: dict[str, Any], cls: str, catalog_entry: dict[str, Any] | None
) -> tuple[str, str, list[str], bool]:
    """يرجع (الوكيل المرشح، سبب الترشيح، وكلاء مساعدون، هل يعيد تأكيد قرار سابق)."""
    decision = item.get("decision") if isinstance(item.get("decision"), dict) else {}
    if cls in {"out_of_scope", "duplicate", "needs_investigation"}:
        return "unassigned", {
            "out_of_scope": "مرفوض/خارج النطاق — يبقى في سجل القدرات مرجعًا بلا تفعيل",
            "duplicate": "لا مالك جديد: القدرة موجودة، والمالك هو مالك المكوّن القائم",
            "needs_investigation": "لا يمكن ترشيح مالك بلا وقائع كافية؛ يبقى بلا مالك حتى يُفحص",
        }[cls], [], False
    if cls == "already_owned":
        owner = str(item.get("planned_owner") or "unassigned")
        return owner, f"مُدمج ومملوك بالفعل لـ{owner.upper()}؛ لا نقل مطلوب — التأكيد فقط", [], False
    prior = str(decision.get("target_owner") or "") if decision.get("verdict") == "approve" else ""
    if prior and prior in xr.SETTLE_TARGETS:
        return prior, f"يعيد تأكيد قرار سابق ({prior.upper()}) — يحتاج موافقتك عبر البوت الآن", [], True
    planned = str(item.get("planned_owner") or "unassigned").lower()
    assistants: list[str] = []
    if cls in {"tool_integration", "infrastructure", "capability"}:
        assistants.append("bixo")
    if cls == "tool_integration":
        assistants.append("vira")
    if planned in xr.SETTLE_TARGETS and planned != "unassigned":
        return planned, f"الخطة الحالية للترس {item.get('gear')} تُسنده إلى {planned.upper()}", assistants, False
    if catalog_entry and str(catalog_entry.get("owner")) not in {"", "unassigned", "None"}:
        owner = str(catalog_entry["owner"])
        return owner, f"كتالوج المهارات الفعلي يسجّل المالك {owner.upper()}", assistants, False
    leaf = str(item.get("category") or "").rsplit("/", 1)[-1]
    owner = CATEGORY_OWNER.get(leaf, "unassigned")
    if owner == "unassigned":
        return "unassigned", f"فئة «{leaf}» بلا وكيل مختص معتمد؛ تبقى بلا مالك حتى يحدد المالك", assistants, False
    return owner, f"فئة «{leaf}» تُوجَّه إلى {owner.upper()} بحسب نطاقه المعتمد", assistants, False


def _proposed_decision(
    item: dict[str, Any], cls: str, owner: str, deps: dict[str, Any], risks: list[str]
) -> tuple[str, str]:
    if cls in {"out_of_scope", "duplicate"}:
        return "reject", "لا نقل ملكية ولا دمج؛ البند يبقى مرجعًا في سجل القدرات"
    if cls in {"needs_investigation"}:
        return "defer", "تأجيل: معلومة ناقصة — يُطلَب فحص إضافي قبل أي قرار"
    if owner == "unassigned":
        return "defer", "تأجيل: لا وكيل مختص مناسب — لا يُخترع مالك لاستكمال الجدول"
    gates = []
    if deps.get("credentials"):
        gates.append("اعتماد/مفتاح خارجي")
    if "financial" in risks or "financial" in str(risks):
        gates.append("بوابة موافقة مالية")
    if "destructive" in risks:
        gates.append("بوابة موافقة للفعل غير القابل للعكس")
    if item.get("kind") == "plugin":
        gates.append("تنفيذ برمجي داخل BIXO قبل التفعيل")
    reason = f"نقل الملكية إلى {owner.upper()} مع إبقاء الحالة غير مدمجة"
    if gates:
        reason += "؛ البوابات: " + "، ".join(gates)
    return "approve", reason


def _version(item: dict[str, Any]) -> str:
    payload = json.dumps(
        {
            key: item.get(key)
            for key in (
                "id",
                "kind",
                "name",
                "title",
                "category",
                "hermes_source",
                "gear",
                "status",
                "planned_owner",
            )
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _proposal(item: dict[str, Any], catalog_entry: dict[str, Any] | None) -> dict[str, Any]:
    source = _source_path(item)
    exists = source.is_file() if item.get("kind") == "skill" else source.is_dir()
    text = _read(source if item.get("kind") == "skill" else source / "README.md")
    if item.get("kind") == "plugin" and not text:
        text = _read(source / "SKILL.md")
        if not text:
            text = _read(source / "plugin.yaml")
    described = bool(_description(item, text).strip()) and exists
    deps = _dependencies(item, text)
    risks = _risks(item, text, deps)
    cls, cls_reason, needs_action = _classify(item, exists, described, text, deps)
    owner, reason, assistants, reconfirm = _proposed_owner(item, cls, catalog_entry)
    decision, decision_reason = _proposed_decision(item, cls, owner, deps, risks)
    return {
        "item_id": str(item.get("id")),
        "name": str(item.get("name")),
        "title": str(item.get("title") or item.get("name")),
        "kind": str(item.get("kind")),
        "gear": str(item.get("gear") or ""),
        "category": str(item.get("category") or ""),
        "hermes_source": str(item.get("hermes_source") or ""),
        "description": _description(item, text),
        "source_path": str(source),
        "source_exists": exists,
        "catalog_state": {
            "present": catalog_entry is not None,
            "owner": (catalog_entry or {}).get("owner"),
            "status": (catalog_entry or {}).get("status"),
            "path": (catalog_entry or {}).get("path"),
        },
        "merge_state": (
            "merged" if item.get("status") == "ported"
            else "indexed_only" if exists and catalog_entry and catalog_entry.get("status") == "active"
            else "present_not_indexed" if exists
            else "missing_source"
        ),
        "existing_implementation": IMPLEMENTED_EVIDENCE.get(str(item.get("id")), ""),
        "requires_credentials": deps["credentials"],
        "credential_env_vars": deps["env_vars"],
        "binaries": deps["binaries"],
        "risks": risks,
        "classification": cls,
        "classification_reason": cls_reason,
        "proposed_owner": owner,
        "assistant_agents": assistants,
        "owner_reason": reason,
        "proposed_decision": decision,
        "decision_reason": decision_reason,
        "reconfirms_previous_decision": reconfirm,
        "action_priority": (
            "informational" if cls in {"duplicate", "already_owned"}
            else "now" if str(item.get("planned_owner")) == "unassigned"
            else "confirm_rejection" if cls == "out_of_scope" and
            str((item.get("decision") or {}).get("verdict")) != "reject"
            else "merge_queue"
        ),
        "needs_owner_action": (
            str(item.get("planned_owner")) == "unassigned"
            or (cls == "out_of_scope" and str((item.get("decision") or {}).get("verdict")) != "reject")
        ),
        "pending_investigation": bool(needs_action),
        "version": _version(item),
        "registry_status": str(item.get("status")),
        "registry_owner": str(item.get("planned_owner")),
    }


def build_review(*, persist: bool = True) -> dict[str, Any]:
    """يبني الجرد الكامل (200 بند) من الواقع ويعيده مع ملخصات."""
    xr.load_catalog(refresh=True)
    items = xr.all_items()
    catalog = _catalog()
    proposals = [_proposal(item, catalog.get(str(item.get("name")))) for item in items]
    decided: dict[str, dict[str, Any]] = {}
    for record in audit_records(5000):
        if record.get("status") == "applied":
            decided[str(record.get("item_id"))] = record
    for proposal in proposals:
        record = decided.get(proposal["item_id"])
        proposal["owner_decision"] = (
            {
                "verdict": record.get("verdict"),
                "at": record.get("at"),
                "owner": record.get("owner"),
            }
            if record
            else None
        )
    by_class: dict[str, int] = {name: 0 for name in CLASSES}
    by_owner: dict[str, int] = {}
    by_decision: dict[str, int] = {name: 0 for name in DECISIONS}
    for proposal in proposals:
        by_class[proposal["classification"]] = by_class.get(proposal["classification"], 0) + 1
        by_owner[proposal["proposed_owner"]] = by_owner.get(proposal["proposed_owner"], 0) + 1
        by_decision[proposal["proposed_decision"]] = by_decision.get(proposal["proposed_decision"], 0) + 1
    review = {
        "generated_at": _now(),
        "total": len(proposals),
        "by_class": dict(sorted(by_class.items(), key=lambda kv: -kv[1])),
        "by_owner": dict(sorted(by_owner.items(), key=lambda kv: -kv[1])),
        "by_decision": by_decision,
        "needs_owner_action": sum(1 for proposal in proposals if proposal["needs_owner_action"]),
        "items": proposals,
    }
    if persist:
        try:
            REVIEW_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = PROPOSALS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(review, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.chmod(0o600)
            tmp.replace(PROPOSALS_FILE)
        except OSError as exc:  # noqa: BLE001 - اللقطة للقراءة، وفقدها لا يُسقط المراجعة
            logger.warning("Capability review snapshot not persisted: %s", type(exc).__name__)
    return review


def log_request(record: dict[str, Any]) -> None:
    """يسجّل إرسال طلب موافقة عبر قناة (تيليجرام) مع معرّف الرسالة كإثبات."""

    _append_jsonl(REQUESTS_FILE, {"at": _now(), **record})


def proposal_for(item_id: str) -> dict[str, Any] | None:
    item = xr.find_item(item_id)
    if item is None:
        return None
    proposal = _proposal(item, _catalog().get(str(item.get("name"))))
    record = _last_decision(item_id)
    proposal["owner_decision"] = (
        {"verdict": record.get("verdict"), "at": record.get("at"), "owner": record.get("owner")}
        if record
        else None
    )
    return proposal


# ------------------------------------------------------------------ التدقيق


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    REVIEW_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def audit_records(limit: int = 200) -> list[dict[str, Any]]:
    if not AUDIT_FILE.is_file():
        return []
    lines = AUDIT_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]
    records: list[dict[str, Any]] = []
    for line in lines:
        try:
            records.append(json.loads(line))
        except ValueError:
            continue
    return records


def _last_decision(item_id: str) -> dict[str, Any] | None:
    for record in reversed(audit_records(2000)):
        if record.get("item_id") == item_id and record.get("status") == "applied":
            return record
    return None


def _load_registry() -> dict[str, Any]:
    return json.loads(xr.catalog_path().read_text(encoding="utf-8"))


def _write_registry(data: dict[str, Any]) -> None:
    tmp = xr.catalog_path().with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(xr.catalog_path())


def _set_catalog_owner(name: str, owner: str) -> dict[str, Any] | None:
    try:
        catalog = json.loads(SKILLS_CATALOG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for entry in catalog.get("skills", []):
        if entry.get("name") == name:
            previous = entry.get("owner")
            entry["owner"] = owner
            tmp = SKILLS_CATALOG.with_suffix(".tmp")
            tmp.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(SKILLS_CATALOG)
            return {"previous": previous, "applied": owner}
    return None


def _verify_visibility(owner: str, name: str) -> dict[str, Any]:
    """اختبار ظهور المهارة واستدعائها فعليًا لدى الوكيل المستلم."""
    try:
        from app import skill_registry as sr

        sr.reload_catalog()
        text = sr.read_skill_for_agent(owner, name)
    except Exception as exc:  # noqa: BLE001 - الفشل هنا يمنع إعلان النجاح
        return {"visible": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
    return {
        "visible": True,
        "loaded_chars": len(text),
        "mentions_skill": name in text,
        "lists_skill": name in sr.list_skills_for_agent(owner),
    }


def decide(
    item_id: str,
    verdict: str,
    *,
    version: str = "",
    comment: str = "",
    actor: str = "owner",
    channel: str = "telegram",
) -> dict[str, Any]:
    """يطبّق قرار المالك على بند واحد، بتدقيق ومع تحقق وإمكانية تراجع."""
    verdict = str(verdict or "").strip().lower()
    if verdict not in {"approve", "reject"}:
        return {"status": "invalid_decision", "allowed": ["approve", "reject"]}
    item = xr.find_item(item_id)
    if item is None:
        return {"status": "not_found", "item_id": item_id}
    proposal = _proposal(item, _catalog().get(str(item.get("name"))))
    if proposal is None:
        return {"status": "not_found", "item_id": item_id}
    if version and version != proposal["version"]:
        return {"status": "stale", "item_id": item_id, "current_version": proposal["version"]}
    previous = _last_decision(item_id)
    if previous and previous.get("version") == proposal["version"] and previous.get("verdict") == verdict:
        return {"status": "duplicate", "item_id": item_id, "verdict": verdict, "audit_at": previous.get("at")}
    record: dict[str, Any] = {
        "at": _now(),
        "item_id": item_id,
        "name": proposal["name"],
        "verdict": verdict,
        "version": proposal["version"],
        "proposed_owner": proposal["proposed_owner"],
        "classification": proposal["classification"],
        "actor": actor,
        "channel": channel,
        "comment": str(comment or "")[:500],
        "status": "applied",
    }
    if verdict == "reject":
        item = xr.find_item(item_id) or {}
        registry = _load_registry()
        for row in registry.get("items", []):
            if row.get("id") == item_id:
                row["decision"] = {
                    "verdict": "reject",
                    "target_owner": None,
                    "decided_by": actor,
                    "decided_at": record["at"],
                    "rationale": f"رفض المالك عبر {channel}" + (f": {comment}" if comment else ""),
                }
                row["planned_owner"] = str(item.get("planned_owner") or "unassigned")
                break
        _write_registry(registry)
        record["registry_change"] = "decision_only_no_transfer"
        _append_jsonl(AUDIT_FILE, record)
        return {"status": "applied", "verdict": "reject", "item_id": item_id, "owned_by": "unassigned"}

    owner = str(proposal["proposed_owner"])
    if owner not in xr.SETTLE_TARGETS or owner == "unassigned":
        return {
            "status": "no_rightful_owner",
            "item_id": item_id,
            "proposed_owner": owner,
            "hint": "لا وكيل مناسب؛ يحتاج قرارًا أو فحصًا قبل الموافقة.",
        }
    if proposal["version"] != _version(xr.find_item(item_id) or {}):
        return {"status": "stale", "item_id": item_id}

    registry_bytes = xr.catalog_path().read_bytes()
    catalog_bytes = SKILLS_CATALOG.read_bytes()
    try:
        catalog_change = None
        if proposal["kind"] == "skill":
            catalog_change = _set_catalog_owner(proposal["name"], owner)
        registry = _load_registry()
        for row in registry.get("items", []):
            if row.get("id") != item_id:
                continue
            row["planned_owner"] = owner
            if row.get("status") == "held":
                row["status"] = "planned"
            row["decision"] = {
                "verdict": "approve",
                "target_owner": owner,
                "decided_by": actor,
                "decided_at": record["at"],
                "rationale": f"موافقة المالك عبر {channel}" + (f": {comment}" if comment else ""),
            }
            break
        _write_registry(registry)
        verification = (
            _verify_visibility(owner, proposal["name"])
            if proposal["kind"] == "skill"
            else {"visible": True, "note": "إضافة: التحقق الفعلي يتم عند تنفيذها في BIXO"}
        )
        if proposal["kind"] == "skill" and not verification.get("visible"):
            raise RuntimeError(f"visibility check failed: {verification.get('error')}")
    except Exception as exc:  # noqa: BLE001 - التراجع قبل أي ادّعاء نجاح
        xr.catalog_path().write_bytes(registry_bytes)
        SKILLS_CATALOG.write_bytes(catalog_bytes)
        failed = {**record, "status": "failed", "error": f"{type(exc).__name__}: {exc}"[:300]}
        _append_jsonl(AUDIT_FILE, failed)
        return {
            "status": "failed",
            "item_id": item_id,
            "error": failed["error"],
            "rolled_back": True,
        }
    record["owner"] = owner
    record["ownership_before"] = proposal["catalog_state"]["owner"]
    record["catalog_change"] = catalog_change
    record["verification"] = verification
    record["merge_state"] = "not_merged"
    _append_jsonl(AUDIT_FILE, record)
    return {
        "status": "applied",
        "verdict": "approve",
        "item_id": item_id,
        "owner": owner,
        "verification": verification,
        "merge_state": "not_merged",
        "note": "نُقلت الملكية فقط؛ الحالة بقيت غير مدمجة ولا تُعلن ported قبل الدمج والاختبار.",
    }
