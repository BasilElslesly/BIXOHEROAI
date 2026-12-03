"""جرد موحّد لكل ما يخصّ الوكلاء: مهارات Hermes والمحلية والمتعلَّمة والإضافات.

الغرض: بطاقة واحدة لكل قدرة، تحت كل بطاقة أسماء الوكلاء العشرة لاختيار الأنسب.
- الجرد **مقيس من القرص** (ملفات SKILL.md وplugin.yaml) ومن السجل والكتالوج.
- الاختيار يطبّق نقل ملكية فقط، بتدقيق، ومع تحقق فعلي لقراءة المهارة لدى الوكيل.
- ما لا يمكن نقله بأمان (خبرة تعلّمها وكيل بنفسه) يُعلن أنه غير قابل للنقل بدل
  ادّعاء نقل لم يحدث.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app import capability_claims as xr
from app import capability_review as rev

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
VENDOR_ROOT = WORKSPACE_ROOT / "vendor" / "hermes-agent"
LOCAL_ROOT = WORKSPACE_ROOT / "skills"
LEARNED_ROOT = WORKSPACE_ROOT / "data" / "skills" / "learned"
INVENTORY_ROOT = Path("/home/basil/BIXOHEROAI/var/capabilities")
INVENTORY_FILE = INVENTORY_ROOT / "inventory.json"
SEQ_MAP_FILE = INVENTORY_ROOT / "seq_map.json"
TOOL_OWNERS_FILE = INVENTORY_ROOT / "tool_owners.json"

#: استبعاد مالك صريح: مهارات لا تُعرض في الفرز أصلًا (خارج النطاق أو غير متوافقة مع المضيف).
#: المصدر: قرار المالك + skills/host_compatibility.json.
EXCLUDED_ITEMS = {
    "skill:minecraft-modpack-server": "خارج نطاق BIXO (ألعاب) — قرار مالك بالاستبعاد",
    "skill:pokemon-player": "خارج نطاق BIXO (ألعاب) — قرار مالك بالاستبعاد",
    "skill:apple-notes": "macOS-only (سياسة المضيف) — مستبعدة",
    "skill:apple-reminders": "macOS-only (سياسة المضيف) — مستبعدة",
    "skill:findmy": "macOS-only (سياسة المضيف) — مستبعدة",
    "skill:imessage": "macOS-only (سياسة المضيف) — مستبعدة",
}
EXCLUDED_CATEGORIES = {"gaming"}


def _exclusion_reason(row: dict[str, Any]) -> str:
    reason = EXCLUDED_ITEMS.get(str(row.get("key")))
    if reason:
        return reason
    category = str(row.get("category") or "").rsplit("/", 1)[-1]
    if category in EXCLUDED_CATEGORIES:
        return f"فئة «{category}» خارج نطاق BIXO — مستبعدة من الفرز"
    name = str(row.get("name") or "")
    try:
        policy = json.loads((LOCAL_ROOT / "host_compatibility.json").read_text(encoding="utf-8"))
        blocked = {str(entry.get("name")) for entry in policy.get("excluded", []) if entry.get("name")}
    except (OSError, ValueError):
        blocked = set()
    if name in blocked:
        return "غير متوافقة مع المضيف (macOS-only) — مستبعدة"
    return ""

#: ترتيب أزرار الاختيار في البطاقة (يجب أن يطابق تطبيق البوت).
AGENT_CHOICES = ("basillio", "bixo", "niro", "sira", "vira", "fino", "tiro", "wavica", "diva")

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _read(path: Path, limit: int = 12000) -> str:
    try:
        if path.is_file():
            return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        pass
    return ""


#: مالك افتراضي لكل وحدة أدوات (يُقرأ من توجيه agents.py)، وليس سلطة جديدة.
MODULE_OWNER = {
    "capability_claims": "basillio",
    "sira_tools": "sira",
    "vira_security": "vira",
    "niro": "niro",
    "niro_tools": "niro",
    "flowplan_bridge": "niro",
    "tiro": "tiro",
    "media_tools": "diva",
    "content_guard": "vira",
    "basillio_runtime": "basillio",
    "kanban_tools": "basillio",
    "scheduler_tools": "basillio",
    "coding_agent": "bixo",
    "self_development": "bixo",
    "project_workspace": "bixo",
    "workspace_tools": "bixo",
    "github_reference": "bixo",
    "process_tools": "bixo",
    "fino_accounting": "fino",
    "project_accounting": "fino",
    "connectors": "basillio",
    "clarify": "basillio",
    "session_todo_tools": "basillio",
    "session_search": "basillio",
    "memory_profile_tools": "basillio",
    "skill_learning": "basillio",
    "skill_registry": "basillio",
    "device_tools": "bixo",
    "device_filesystem": "bixo",
    "computer_control": "bixo",
    "fetch_tools": "sira",
    "learning_tools": "sira",
}

TOOL_RE = re.compile(
    r'tool_plain\(\s*name="([a-z0-9_]+)"\s*,\s*description=\(?\s*(?:"""(.*?)"""|"([^"]*)")',
    re.S,
)
APP_DIR = WORKSPACE_ROOT / "core" / "agent-orchestrator" / "app"


def _tool_items() -> list[dict[str, Any]]:
    """أدوات الوكيل المسجَّلة فعليًا في كود المنسق (tool_plain)، أداة واحدة لكل اسم."""
    try:
        owners = json.loads(TOOL_OWNERS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        owners = {}
    found: dict[str, dict[str, Any]] = {}
    for source in sorted(APP_DIR.glob("*.py")):
        text = _read(source, 400000)
        for match in TOOL_RE.finditer(text):
            name = match.group(1)
            description = (match.group(2) or match.group(3) or "").strip().replace("\n", " ")
            description = " ".join(description.split())[:400]
            module = source.stem
            entry = found.setdefault(
                name,
                {
                    "key": f"tool:{name}",
                    "seq_source": f"tool:{name}",
                    "kind": "tool",
                    "name": name,
                    "title": name,
                    "description": description or "أداة مسجَّلة في المنسق",
                    "source_path": str(source),
                    "source_kind": "agent_tool",
                    "registry_id": "",
                    "current_owner": str((owners.get(name) or {}).get("agent") or MODULE_OWNER.get(module, "basillio")),
                    "catalog_present": False,
                    "classification": "capability",
                    "classification_reason": f"أداة مسجَّلة عبر tool_plain في app/{module}.py",
                    "proposed_owner": MODULE_OWNER.get(module, "basillio"),
                    "requires_credentials": False,
                    "credential_env_vars": [],
                    "risks": ["runtime_tool"],
                    "actionable": True,
                    "immutable": False,
                    "merge_state": "registered_tool",
                    "effect": "attribution_only",
                    "registered_in": [f"app/{module}.py"],
                },
            )
            if f"app/{module}.py" not in entry["registered_in"]:
                entry["registered_in"].append(f"app/{module}.py")
    return list(found.values())


def _load_seq_map() -> dict[str, int]:
    try:
        payload = json.loads(SEQ_MAP_FILE.read_text(encoding="utf-8"))
        return {str(k): int(v) for k, v in payload.items()}
    except (OSError, ValueError, TypeError):
        return {}


def _save_seq_map(mapping: dict[str, int]) -> None:
    try:
        INVENTORY_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = SEQ_MAP_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(mapping, ensure_ascii=False), encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(SEQ_MAP_FILE)
    except OSError as exc:  # noqa: BLE001
        logger.warning("Seq map not persisted: %s", type(exc).__name__)


def _hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]


def _local_items(catalog: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for skill_file in sorted(LOCAL_ROOT.glob("*/SKILL.md")):
        name = skill_file.parent.name
        meta = rev._front_matter(_read(skill_file, 4000))
        entry = catalog.get(name) or {}
        items.append(
            {
                "key": f"local:{name}",
                "seq_source": f"local:{name}",
                "kind": "local_skill",
                "name": name,
                "title": meta.get("name") or name,
                "description": meta.get("description") or name,
                "source_path": str(skill_file),
                "source_kind": "owner_authored",
                "registry_id": "",
                "current_owner": str(entry.get("owner") or "unassigned"),
                "catalog_present": bool(entry),
                "classification": "skill",
                "classification_reason": "مهارة محلية أنشأها المالك وتُقرأ كإجراء مرجعي",
                "proposed_owner": str(entry.get("owner") or "unassigned"),
                "requires_credentials": False,
                "credential_env_vars": [],
                "risks": ["owner_authored"],
                "actionable": True,
                "immutable": False,
                "merge_state": "indexed_only",
            }
        )
    return items


def _learned_items() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if not LEARNED_ROOT.is_dir():
        return items
    for agent_dir in sorted(path for path in LEARNED_ROOT.iterdir() if path.is_dir()):
        for skill_file in sorted(agent_dir.glob("*/SKILL.md")):
            meta = rev._front_matter(_read(skill_file, 4000))
            items.append(
                {
                    "key": f"learned:{agent_dir.name}:{skill_file.parent.name}",
                    "seq_source": f"learned:{agent_dir.name}:{skill_file.parent.name}",
                    "kind": "learned_skill",
                    "name": skill_file.parent.name,
                    "title": meta.get("name") or skill_file.parent.name,
                    "description": meta.get("description") or "خبرة تعلّمها الوكيل من تنفيذ حقيقي",
                    "source_path": str(skill_file),
                    "source_kind": "learned_experience",
                    "registry_id": "",
                    "current_owner": agent_dir.name,
                    "catalog_present": False,
                    "classification": "skill",
                    "classification_reason": "خبرة متعلَّمة مخزَّنة في مجلد الوكيل نفسه",
                    "proposed_owner": agent_dir.name,
                    "requires_credentials": False,
                    "credential_env_vars": [],
                    "risks": ["learned_experience"],
                    "actionable": False,
                    "immutable": True,
                    "merge_state": "learned",
                }
            )
    return items


def _unregistered_plugins(registry_ids: set[str]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if not VENDOR_ROOT.is_dir():
        return items
    for plugin_dir in sorted(path for path in (VENDOR_ROOT / "plugins").iterdir() if path.is_dir()):
        key = f"plugin:{plugin_dir.name}"
        if key in registry_ids:
            continue
        text = _read(plugin_dir / "README.md", 6000) or _read(plugin_dir / "SKILL.md", 6000)
        description = ""
        for line in text.splitlines():
            line = line.strip()
            if line and not line.startswith(("#", ">", "|", "-", "*", "`")):
                description = line[:240]
                break
        items.append(
            {
                "key": key,
                "seq_source": key,
                "kind": "plugin",
                "name": plugin_dir.name,
                "title": plugin_dir.name,
                "description": description or "إضافة Hermes غير مسجَّلة في سجل القدرات",
                "source_path": str(plugin_dir),
                "source_kind": "hermes_plugin_dir",
                "registry_id": "",
                "current_owner": "unassigned",
                "catalog_present": False,
                "classification": "needs_investigation",
                "classification_reason": "إضافة موجودة على القرص وغير مسجَّلة في سجل القدرات — تحتاج فحصًا قبل أي قرار",
                "proposed_owner": "unassigned",
                "requires_credentials": False,
                "credential_env_vars": [],
                "risks": ["unregistered_plugin"],
                "actionable": True,
                "immutable": False,
                "merge_state": "present_not_indexed",
            }
        )
    return items


def build_inventory(*, persist: bool = True) -> dict[str, Any]:
    """يجمع السجل (200) + المحلي + المتعلَّم + الإضافات غير المسجَّلة في جرد واحد."""
    xr.load_catalog(refresh=True)
    registry_items = xr.all_items()
    catalog = rev._catalog()
    rows: list[dict[str, Any]] = []
    registry_ids = {str(item.get("id")) for item in registry_items}

    for item in registry_items:
        proposal = rev._proposal(item, catalog.get(str(item.get("name"))))
        rows.append(
            {
                "key": proposal["item_id"],
                "seq_source": proposal["item_id"],
                "kind": proposal["kind"],
                "name": proposal["name"],
                "title": proposal["title"],
                "description": proposal["description"],
                "source_path": proposal["source_path"],
                "source_kind": "capability_claims",
                "registry_id": proposal["item_id"],
                "current_owner": proposal["registry_owner"],
                "catalog_present": bool(proposal["catalog_state"]["present"]),
                "classification": proposal["classification"],
                "classification_reason": proposal["classification_reason"],
                "proposed_owner": proposal["proposed_owner"],
                "requires_credentials": proposal["requires_credentials"],
                "credential_env_vars": proposal["credential_env_vars"],
                "risks": proposal["risks"],
                "actionable": True,
                "immutable": False,
                "merge_state": proposal["merge_state"],
            }
        )
    rows.extend(_local_items(catalog))
    rows.extend(_learned_items())
    rows.extend(_unregistered_plugins(registry_ids))
    rows.extend(_tool_items())

    # الترقيم ثابت عبر الدورات: البطاقات المُرسلة تحمل أرقامًا، فلا يجوز أن تتحرك.
    seq_map = _load_seq_map()
    fresh = sorted(
        (row for row in rows if row["key"] not in seq_map),
        key=lambda row: (row["kind"], row["name"].casefold(), row["key"]),
    )
    next_seq = max(seq_map.values(), default=0) + 1
    for row in fresh:
        seq_map[row["key"]] = next_seq
        next_seq += 1
    _save_seq_map(seq_map)
    for row in rows:
        row["seq"] = seq_map[row["key"]]
        reason = _exclusion_reason(row)
        row["excluded"] = bool(reason)
        row["exclusion_reason"] = reason
        row["version"] = _hash(
            {
                "key": row["key"],
                "current_owner": row["current_owner"],
                "proposed_owner": row["proposed_owner"],
                "kind": row["kind"],
                "classification": row["classification"],
            }
        )
    inventory = {
        "generated_at": _now(),
        "total": len(rows),
        "counts": {
            "capability_claims": sum(1 for r in rows if r["source_kind"] == "capability_claims"),
            "owner_authored": sum(1 for r in rows if r["source_kind"] == "owner_authored"),
            "learned": sum(1 for r in rows if r["source_kind"] == "learned_experience"),
            "tools": sum(1 for r in rows if r["source_kind"] == "agent_tool"),
            "excluded": sum(1 for r in rows if r.get("excluded")),
            "unregistered_plugins": sum(1 for r in rows if r["source_kind"] == "hermes_plugin_dir"),
        },
        "agents": list(AGENT_CHOICES),
        "items": rows,
    }
    if persist:
        try:
            INVENTORY_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = INVENTORY_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(inventory, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.chmod(0o600)
            tmp.replace(INVENTORY_FILE)
        except OSError as exc:  # noqa: BLE001
            logger.warning("Inventory snapshot not persisted: %s", type(exc).__name__)
    return inventory


def item_by_seq(seq: int) -> dict[str, Any] | None:
    for row in build_inventory()["items"]:
        if row["seq"] == int(seq):
            return row
    return None


def assign(seq: int, agent: str, *, version: str = "", channel: str = "telegram", actor: str = "owner") -> dict[str, Any]:
    """يعيّن قدرة لوكيل اختاره المالك، بتدقيق وتحقق فعلي وتراجع عند الفشل."""
    agent = str(agent or "").strip().lower()
    if agent not in AGENT_CHOICES:
        return {"status": "invalid_agent", "allowed": list(AGENT_CHOICES)}
    row = item_by_seq(seq)
    if row is None:
        return {"status": "not_found", "seq": seq}
    if version and version != row["version"]:
        return {"status": "stale", "seq": seq, "current_version": row["version"]}
    if row.get("excluded"):
        return {
            "status": "excluded",
            "seq": seq,
            "key": row["key"],
            "reason": row.get("exclusion_reason") or "مستبعدة من الفرز بقرار المالك",
        }
    if row["immutable"]:
        return {
            "status": "immutable",
            "seq": seq,
            "owner": row["current_owner"],
            "reason": "مهارة متعلَّمة محفوظة في مجلد الوكيل الذي تعلّمها؛ نقلها يعني نقل ملفات خبرة، ويتم بطلب مالك صريح لا بزر.",
        }
    if agent == row["current_owner"] and row["kind"] != "tool":
        return {"status": "already_owner", "seq": seq, "agent": agent}
    # الأداة: حتى اختيار المالك نفسه يُسجَّل تأكيدًا موثَّقًا (لا صلاحية تُمنح).
    record: dict[str, Any] = {
        "at": _now(),
        "component": "inventory_assignment",
        "seq": seq,
        "key": row["key"],
        "name": row["name"],
        "agent": agent,
        "previous_owner": row["current_owner"],
        "version": row["version"],
        "channel": channel,
        "actor": actor,
        "status": "applied",
    }
    if row["kind"] == "tool":
        # الأداة ليست ملف ملكية: توثيق المالك فقط، ومنحها لوكيل يبقى تغييرًا برمجيًا.
        try:
            owners = json.loads(TOOL_OWNERS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            owners = {}
        owners[row["name"]] = {"agent": agent, "at": record["at"], "channel": channel, "seq": seq}
        INVENTORY_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = TOOL_OWNERS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(owners, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(TOOL_OWNERS_FILE)
        record["effect"] = "attribution_only"
        rev._append_jsonl(rev.AUDIT_FILE, record)
        return {
            "status": "applied",
            "seq": seq,
            "key": row["key"],
            "agent": agent,
            "previous_owner": row["current_owner"],
            "effect": "attribution_only",
            "note": "وُثِّقت ملكية الأداة؛ منحها لوكيل آخر يبقى تعديلًا برمجيًا بمراجعة واختبار.",
        }
    registry_bytes = xr.catalog_path().read_bytes()
    catalog_bytes = rev.SKILLS_CATALOG.read_bytes()
    try:
        catalog_change = None
        if row["kind"] in {"skill", "local_skill"}:
            catalog_change = rev._set_catalog_owner(row["name"], agent)
            if row["kind"] == "skill" and catalog_change is None:
                raise RuntimeError("catalog_entry_missing")
        if row["registry_id"]:
            registry = rev._load_registry()
            for entry in registry.get("items", []):
                if entry.get("id") != row["registry_id"]:
                    continue
                entry["planned_owner"] = agent
                if entry.get("status") == "held":
                    entry["status"] = "planned"
                entry["decision"] = {
                    "verdict": "approve",
                    "target_owner": agent,
                    "decided_by": actor,
                    "decided_at": record["at"],
                    "rationale": f"اختيار المالك للوكيل عبر {channel} (جرد الوكلاء)",
                }
                break
            rev._write_registry(registry)
        verification: dict[str, Any] = {"visible": True, "note": "إضافة: التحقق عند التنفيذ داخل BIXO"}
        if row["kind"] in {"skill", "local_skill"}:
            verification = rev._verify_visibility(agent, row["name"])
            if not verification.get("visible"):
                raise RuntimeError(f"visibility check failed: {verification.get('error')}")
    except Exception as exc:  # noqa: BLE001 - تراجع كامل قبل أي ادّعاء نجاح
        xr.catalog_path().write_bytes(registry_bytes)
        rev.SKILLS_CATALOG.write_bytes(catalog_bytes)
        rev._append_jsonl(
            rev.AUDIT_FILE,
            {**record, "status": "failed", "error": f"{type(exc).__name__}: {exc}"[:300]},
        )
        return {"status": "failed", "seq": seq, "error": f"{type(exc).__name__}: {exc}"[:200], "rolled_back": True}
    record["catalog_change"] = catalog_change
    record["verification"] = verification
    record["merge_state"] = "not_merged"
    rev._append_jsonl(rev.AUDIT_FILE, record)
    return {
        "status": "applied",
        "seq": seq,
        "key": row["key"],
        "agent": agent,
        "previous_owner": row["current_owner"],
        "verification": verification,
        "merge_state": "not_merged",
    }
