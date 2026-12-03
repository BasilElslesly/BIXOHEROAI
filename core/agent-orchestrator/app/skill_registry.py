"""Shared skill registry: one library, one owner per skill, routed by agent mission.

Hermes Agent skills (NousResearch/hermes-agent, MIT) are vendored under
vendor/hermes-agent/skills and indexed here only.

Invariants:
- Every skill has exactly ONE owning agent, so knowledge is never stored twice.
- A skill is a read-only reference procedure: it grants no tools, no identity,
  and no permissions, and it never overrides BIXO policy or approval gates.
- BASILLIO may consult its own cross-specialty set and delegate at runtime; it
  never gains a specialist's ownership.
- Read-only specialists (NIRO) receive only procedures that fit read-only work.
- macOS-only skills are excluded by the persistent Fedora compatibility manifest.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
SKILLS_ROOT = WORKSPACE_ROOT / "vendor" / "hermes-agent" / "skills"
# Hermes also ships an optional tier; it is indexed too so nothing is left behind.
OPTIONAL_SKILLS_ROOT = WORKSPACE_ROOT / "vendor" / "hermes-agent" / "optional-skills"
LOCAL_ROOT = WORKSPACE_ROOT / "skills"
HOST_COMPATIBILITY_FILE = LOCAL_ROOT / "host_compatibility.json"
SKILL_CATALOG_FILE = LOCAL_ROOT / "skills_catalog.json"
# Single source of truth for learned-skill storage; app/skill_learning.py imports it.
LEARNED_ROOT = WORKSPACE_ROOT / "data" / "skills" / "learned"

#: Recorder for skill usage, injected by app.skill_learning at import time.
_SKILL_USE_RECORDER = None


def set_skill_use_recorder(recorder) -> None:
    """يسجّل دالة رصد استخدام المهارات (من app.skill_learning).

    حقن بدل الاستيراد: app.skill_learning يستورد هذا الملف، فالاستيراد العكسي
    هنا كان سيخلق دورة استيراد.
    """
    global _SKILL_USE_RECORDER
    _SKILL_USE_RECORDER = recorder
MAX_SKILL_CHARS = 12000


@dataclass(frozen=True)
class SkillRef:
    name: str
    category: str
    description: str
    relative_path: str
    root: Path = SKILLS_ROOT
    source: str = "hermes"
    origin: str = "hermes_vendor"
    platform: str = "cross-platform"

    @property
    def path(self) -> Path:
        return self.root / self.relative_path


def load_skill_catalog() -> dict:
    """Load the single canonical inventory for Hermes, learned and owner-authored skills."""
    try:
        payload = json.loads(SKILL_CATALOG_FILE.read_text(encoding="utf-8"))
        if not isinstance(payload.get("skills"), list):
            raise ValueError("skills catalog must contain a skills array")
        return payload
    except (OSError, ValueError, TypeError):
        return {"schema_version": 1, "skills": []}


SKILL_CATALOG = load_skill_catalog()
SKILL_OWNER: dict[str, str] = {
    str(item["name"]): str(item["owner"])
    for item in SKILL_CATALOG.get("skills", [])
    if item.get("name") and item.get("owner")
}


AGENT_MISSION: dict[str, str] = {
    "bixo": "Backend engineering lead: build, debug, test, review, inspect, and delegate coding.",
    "diva": "Frontend and creative production: design systems, visuals, animation, media, creative copy.",
    "niro": "Automation and platform R&D: architecture review and controlled experiments (read-only in production).",
    "tiro": "Markets intelligence: monitoring named instruments and companies with cited evidence.",
    "sira": "Knowledge and learning: research sources, citation discipline, document ingestion.",
    "wavica": "Marketing, sales, and e-commerce: social publishing, copy polish, price monitoring.",
    "vira": "Security review: independent verification of handoffs and pre-merge quality gates.",
    "fino": "Production accounting operations, reconciliations and reporting through the FINO application/API.",
    "basillio": "Supervisor scope: cross-specialty communications, office documents, planning, and "
                "productivity work without a dedicated specialist — delegated to the right worker.",
    "unassigned_host_platform": "Apple/macOS-only skills; indexed for reference, never exposed here.",
}


def _parse_front_matter(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    if not text.startswith("---"):
        return fields
    end = text.find("\n---", 3)
    if end == -1:
        return fields
    for line in text[3:end].splitlines():
        if ":" in line and not line.startswith((" ", "\t")):
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip().strip('"')
    return fields


def host_excluded_skill_names() -> set[str]:
    """Read the persistent host compatibility policy; fail closed for known Apple-only skills."""
    defaults = {"apple-notes", "apple-reminders", "findmy", "imessage"}
    try:
        payload = json.loads(HOST_COMPATIBILITY_FILE.read_text(encoding="utf-8"))
        names = {str(item.get("name")) for item in payload.get("excluded", []) if item.get("name")}
        return names | defaults
    except (OSError, ValueError, TypeError):
        return defaults


def load_skill_index(include_incompatible: bool = False) -> dict[str, SkillRef]:
    """Scan both Hermes tiers; Fedora-incompatible skills are excluded by default.

    Hermes ships a core tier and an optional tier. Both are indexed (GEAR-12):
    a capability Hermes has must not be left behind just because it is optional.
    """
    excluded = host_excluded_skill_names()
    index: dict[str, SkillRef] = {}
    for root in (SKILLS_ROOT, OPTIONAL_SKILLS_ROOT):
        index.update(_scan_skill_root(root, excluded, include_incompatible))
    return index


def _scan_skill_root(root: Path, excluded: set[str], include_incompatible: bool) -> dict[str, SkillRef]:
    """Index one skill root (<category>/<skill>/SKILL.md)."""
    index: dict[str, SkillRef] = {}
    if not root.is_dir():
        return index
    # rglob لا glob(*/*): بعض فئات optional-skills متداخلة (mlops/models/…)،
    # وglob بعمق ثابت كان يُسقط 7 مهارات حقيقية من الفهرس بلا إعلان.
    for skill_file in sorted(root.rglob("SKILL.md")):
        text = skill_file.read_text(encoding="utf-8", errors="replace")
        meta = _parse_front_matter(text)
        name = meta.get("name") or skill_file.parent.name
        if not include_incompatible and name in excluded:
            continue
        index[name] = SkillRef(
            name=name,
            category="/".join(skill_file.parent.relative_to(root).parts[:-1]),
            description=meta.get("description", ""),
            relative_path=str(skill_file.relative_to(root)),
            root=root,
            source="hermes",
            origin="hermes_vendor",
            platform=meta.get("platforms", "cross-platform"),
        )
    return index


def load_local_skill_index() -> dict[str, SkillRef]:
    """Index owner-authored local skills separately from the immutable Hermes vendor tree."""
    index: dict[str, SkillRef] = {}
    if not LOCAL_ROOT.is_dir():
        return index
    for skill_file in sorted(LOCAL_ROOT.glob("*/SKILL.md")):
        text = skill_file.read_text(encoding="utf-8", errors="replace")
        meta = _parse_front_matter(text)
        name = meta.get("name") or skill_file.parent.name
        if SKILL_OWNER.get(name) not in AGENT_MISSION:
            continue
        index[name] = SkillRef(
            name=name,
            category="local",
            description=meta.get("description", ""),
            relative_path=str(skill_file.relative_to(LOCAL_ROOT)),
            root=LOCAL_ROOT,
            source="local",
            origin="owner_authored",
            platform=meta.get("platforms", "Fedora-compatible; dependencies verified separately"),
        )
    return index


HERMES_INDEX_ALL = load_skill_index(include_incompatible=True)
INDEX = load_skill_index()
LOCAL_INDEX = load_local_skill_index()
ACTIVE_INDEX = {**INDEX, **LOCAL_INDEX}


def _build_owned_skills() -> dict[str, tuple[tuple[str, ...], str]]:
    by_agent: dict[str, list[str]] = {agent: [] for agent in AGENT_MISSION}
    for skill_name, agent_id in SKILL_OWNER.items():
        by_agent.setdefault(agent_id, []).append(skill_name)
    return {
        agent: (tuple(sorted(names)), AGENT_MISSION.get(agent, ""))
        for agent, names in by_agent.items()
    }


OWNED_SKILLS = _build_owned_skills()


def reload_catalog() -> dict[str, int]:
    """يعيد قراءة كتالوج المهارات بعد قرار مالك، ويحدّث ملكية المهارات ظاهرة.

    الكتالوج يُقرأ عند الاستيراد للأداء، فتصبح تغييرات المالك غير مرئية حتى
    إعادة التحميل. هذه الدالة تجعل نقل الملكية قابلًا للتحقق الفعلي بلا إعادة
    تشغيل الخدمة، وتعيد عدد المهارات المملوكة لكل وكيل.
    """
    global SKILL_CATALOG, SKILL_OWNER, OWNED_SKILLS
    SKILL_CATALOG = load_skill_catalog()
    SKILL_OWNER = {
        str(item["name"]): str(item["owner"])
        for item in SKILL_CATALOG.get("skills", [])
        if item.get("name") and item.get("owner")
    }
    OWNED_SKILLS = _build_owned_skills()
    return {agent: len(names) for agent, (names, _) in OWNED_SKILLS.items()}


def owned_skills_for_agent(agent_id: str) -> list[SkillRef]:
    names, _ = OWNED_SKILLS.get(agent_id, ((), ""))
    return [ACTIVE_INDEX[name] for name in names if name in ACTIVE_INDEX]


def learned_skill_refs(agent_id: str) -> list[SkillRef]:
    """Learned skills stored by the skill-learning loop (no import back into it)."""
    agent_dir = LEARNED_ROOT / agent_id
    if not agent_dir.is_dir():
        return []
    refs: list[SkillRef] = []
    for path in sorted(agent_dir.glob("*/SKILL.md")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        description = _parse_front_matter(text).get("description", "")
        refs.append(
            SkillRef(
                name=path.parent.name,
                category="learned",
                description=description,
                relative_path=str(path.relative_to(LEARNED_ROOT)),
                root=LEARNED_ROOT,
                source="learned",
                origin=(re.search(r"origin[:=]\s*([A-Za-z0-9_-]+)", text) or [None, "agent_experience"])[1],
                platform="cross-platform",
            )
        )
    return refs


def skills_for_agent(agent_id: str, include_supervisor: bool = True) -> list[SkillRef]:
    """Skills owned by the agent, the learned ones, plus BASILLIO's reference set."""
    names, _ = OWNED_SKILLS.get(agent_id, ((), ""))
    selected = [ACTIVE_INDEX[name] for name in names if name in ACTIVE_INDEX]
    selected.extend(learned_skill_refs(agent_id))
    if include_supervisor and agent_id in OWNED_SKILLS and agent_id != "basillio":
        selected.extend(
            ACTIVE_INDEX[name] for name in OWNED_SKILLS["basillio"][0] if name in ACTIVE_INDEX
        )
    return selected


def list_skills_for_agent(agent_id: str) -> str:
    refs = skills_for_agent(agent_id)
    if not refs:
        return f"لا توجد مهارات مخصصة للوكيل {agent_id}."
    owned = {ref.name for ref in owned_skills_for_agent(agent_id)}
    lines = []
    for ref in refs:
        scope = "ملك الوكيل" if ref.name in owned else (
            "مكتسبة من الخبرة" if ref.category == "learned" else "مرجعي (BASILLIO)"
        )
        lines.append(f"- {ref.name} [{ref.category}] ({scope}): {ref.description}")
    return f"مهارات {agent_id} ({len(refs)}):\n" + "\n".join(lines)


def read_skill_for_agent(agent_id: str, name: str) -> str:
    """Return one skill visible to the agent; other specialists' skills stay closed."""
    visible = {ref.name: ref for ref in skills_for_agent(agent_id)}
    ref = visible.get(name)
    if ref is None:
        allowed = ", ".join(sorted(visible)) or "لا شيء"
        raise ValueError(
            f"المهارة '{name}' غير متاحة للوكيل {agent_id}. المهارات المتاحة: {allowed}."
        )
    text = ref.path.read_text(encoding="utf-8", errors="replace")
    # The usage recorder is injected by app.skill_learning (which already
    # imports this module). Importing it here would create an import cycle:
    # skill_learning -> skill_registry -> skill_learning.
    recorder = _SKILL_USE_RECORDER
    if recorder is not None:
        try:
            recorder(agent_id, name, "skill loaded into agent context")
        except Exception:
            pass
    if ref.source == "learned":
        source = f"data/skills/learned/{ref.relative_path} (خبرة الوكيل؛ provenance={ref.origin})"
    elif ref.source == "local":
        source = f"skills/{ref.relative_path} (مهارة محلية أنشأها المالك)"
    else:
        source = f"vendor/hermes-agent/skills/{ref.relative_path} (MIT)"
    return (
        f"# Skill: {ref.name} ({ref.category})\n"
        "هذه إجراءات مرجعية للقراءة فقط. لا تمنح أدوات أو صلاحيات ولا تلغي سياسات BIXO "
        "أو بوابة موافقة المالك.\n"
        f"المصدر: {source}\n\n"
        f"{text[:MAX_SKILL_CHARS]}"
    )



def list_skill_resources(agent_id: str, name: str) -> dict:
    """List non-secret supporting files shipped with any visible skill."""
    visible = {ref.name: ref for ref in skills_for_agent(agent_id)}
    ref = visible.get(name)
    if ref is None:
        raise ValueError("المهارة غير متاحة لهذا الوكيل.")
    root = ref.path.parent.resolve()
    files = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(root)
        if rel.parts and rel.parts[0] in {"scripts", "templates", "references", "tests"}:
            files.append(str(rel))
    return {"agent": agent_id, "skill": name, "source": ref.source, "resources": files}


def read_skill_resource(agent_id: str, name: str, relative_path: str) -> str:
    """Read one bounded supporting file without executing it."""
    visible = {ref.name: ref for ref in skills_for_agent(agent_id)}
    ref = visible.get(name)
    if ref is None:
        raise ValueError("المهارة غير متاحة لهذا الوكيل.")
    rel = Path(relative_path)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.parts[0] not in {"scripts", "templates", "references", "tests"}:
        raise ValueError("مسار المورد غير مسموح.")
    root = ref.path.parent.resolve()
    target = (root / rel).resolve()
    if root not in target.parents or target.is_symlink() or not target.is_file() or target.stat().st_size > 64000:
        raise ValueError("المورد غير موجود أو تجاوز الحد المسموح.")
    return target.read_text(encoding="utf-8", errors="replace")


def register_skill_tools(agent, agent_id: str) -> None:
    """Attach the two read-only skill tools to one agent."""
    agent.tool_plain(
        name="list_bixo_skills",
        description=(
            "اعرض المهارات المتاحة لهذا الوكيل فقط (إجراءات مرجعية من مكتبة مشتركة). "
            "لا تمنح صلاحيات."
        ),
        timeout=15,
    )(lambda: list_skills_for_agent(agent_id))
    agent.tool_plain(
        name="list_bixo_skill_resources",
        description="اعرض الملفات المساعدة المصاحبة لأي مهارة متاحة: scripts/templates/references/tests.",
        timeout=15,
    )(lambda name: list_skill_resources(agent_id, name))
    agent.tool_plain(
        name="read_bixo_skill_resource",
        description="اقرأ ملفًا مساعدًا محددًا من مكتبة المهارات دون تشغيله.",
        timeout=15,
    )(lambda name, relative_path: read_skill_resource(agent_id, name, relative_path))
    agent.tool_plain(
        name="read_bixo_skill",
        description=(
            "اقرأ مهارة متاحة لهذا الوكيل بالاسم لاتباع إجراءاتها خطوة بخطوة. "
            "ممنوع قراءة مهارة وكيل متخصص آخر."
        ),
        timeout=15,
    )(lambda name: read_skill_for_agent(agent_id, name))
