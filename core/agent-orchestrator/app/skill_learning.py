"""Skill Learning Loop (adapted from Hermes Agent's skill review + skill_manage guards).

Experience -> proposed lesson -> strict validation -> stored skill -> reused next task.

Design decisions for BIXO:
- Learned skills live in runtime storage (data/skills/learned/<agent>/<name>/SKILL.md),
  which the generic self-development patch tool cannot touch (data/ is protected).
  Only this module writes there, and only after validation.
- Knowledge is stored ONCE: a lesson that already exists is rejected (dedupe) and
  the caller must patch instead.
- Vendored Hermes skills are never modified here; learned skills are additive.
- Every write records provenance (agent, origin, evidence hash) and keeps a backup
  of the previous version, so a bad lesson is reversible.
- Nothing here grants tools, permissions, or identity.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from contextvars import ContextVar, Token
from dataclasses import dataclass
from pathlib import Path

from app.skill_registry import LEARNED_ROOT as _REGISTRY_LEARNED_ROOT

WORKSPACE = Path("/home/basil/BIXOHEROAI").resolve()
# Single source of truth lives in app/skill_registry.py (one-way dependency).
LEARNED_ROOT = _REGISTRY_LEARNED_ROOT
BACKUP_ROOT = WORKSPACE / "data" / "skills" / ".backups"
LEDGER = WORKSPACE / "data" / "skills" / "ledger.jsonl"
USAGE_LEDGER = WORKSPACE / "data" / "skills" / "usage.jsonl"

VALID_AGENTS = {
    "bixo", "diva", "niro", "tiro", "sira", "wavica", "vira", "fino", "basillio",
}

MAX_SKILL_CHARS = 8000
# A structured review must not be truncated at the short chat default (256 tokens).
REVIEW_MAX_TOKENS = 2048
MIN_SKILL_CHARS = 180
SKILL_NAME_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+){1,4}$")
# Names that describe one incident instead of a class of work.
INCIDENT_NAME_TOKENS = {
    "fix", "fixes", "bugfix", "hotfix", "debug", "issue", "issues", "ticket",
    "pr", "today", "tmp", "temp", "session", "patch", "incident", "urgent", "wip",
}
SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
    re.compile(r"\bthk_live_[A-Za-z0-9_\-]{10,}"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(api[_-]?key|password|secret|token)\s*[:=]\s*['\"]?[A-Za-z0-9._\-]{12,}"),
)
# Lessons that harden into self-imposed refusals (Hermes' do-not-capture rules).
NEGATIVE_CLAIM_PATTERNS = (
    re.compile(r"(?i)\b(does not|doesn't|did not|won't|will not)\s+work\b"),
    re.compile(r"(?i)\bis broken\b"),
    re.compile(r"(?i)\bcannot use\b"),
    re.compile(r"(?i)\bnot usable\b"),
    re.compile(r"لا\s+يعمل\b"),
    re.compile(r"معطل(ة)?\b"),
)


@dataclass(frozen=True)
class LessonValidation:
    ok: bool
    reason: str = ""
    normalized_body: str = ""
    description: str = ""


def _skill_dir(agent_id: str, name: str) -> Path:
    return LEARNED_ROOT / agent_id / name


def _skill_file(agent_id: str, name: str) -> Path:
    return _skill_dir(agent_id, name) / "SKILL.md"


def _validate_agent(agent_id: str) -> None:
    if agent_id not in VALID_AGENTS:
        raise ValueError(
            f"وكيل غير معروف: {agent_id}. الوكلاء المسموحون: {', '.join(sorted(VALID_AGENTS))}."
        )


def _validate_name(name: str) -> str:
    name = (name or "").strip()
    if not SKILL_NAME_RE.match(name):
        raise ValueError(
            "اسم المهارة لازم يكون على مستوى الفئة: حروف صغيرة وكلمات مفصولة بشرطات (2-5 كلمات)."
        )
    if any(part in INCIDENT_NAME_TOKENS for part in name.split("-")):
        raise ValueError(
            "اسم المهارة يصف حادثة/مهمة واحدة. استخدم اسمًا يصلح لفئة كاملة من المهام."
        )
    return name


def _normalize_lines(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        line = re.sub(r"^\s*[-*•\d.)]+\s*", "", raw).strip().lower()
        line = re.sub(r"\s+", " ", line)
        if len(line) >= 25:
            lines.append(line)
    return lines


def _find_secret(text: str) -> str | None:
    for pattern in SECRET_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(0)[:12] + "..."
    return None


def validate_lesson(agent_id: str, name: str, content: str) -> LessonValidation:
    """Apply every guard; a lesson is stored only when it passes all of them."""
    _validate_agent(agent_id)
    name = _validate_name(name)

    body = (content or "").strip()
    if len(body) < MIN_SKILL_CHARS:
        return LessonValidation(False, "المهارة قصيرة جدًا لتكون إجراءً قابلًا لإعادة الاستخدام.")
    if len(body) > MAX_SKILL_CHARS:
        return LessonValidation(False, f"المهارة أطول من الحد ({MAX_SKILL_CHARS} حرفًا).")

    if not body.startswith("---"):
        return LessonValidation(False, "المهارة لازم تبدأ بـfrontmatter يحتوي name وdescription.")
    end = body.find("\n---", 3)
    if end == -1:
        return LessonValidation(False, "frontmatter غير مغلق.")
    front = body[3:end]
    declared_name = re.search(r"^name:\s*(.+)$", front, re.M)
    description = re.search(r"^description:\s*(.+)$", front, re.M)
    if not declared_name or declared_name.group(1).strip().strip('"') != name:
        return LessonValidation(False, "name في frontmatter لازم يطابق اسم المهارة المطلوب.")
    if not description or len(description.group(1).strip().strip('"')) < 12:
        return LessonValidation(False, "description مطلوبة وتصف متى تُستخدم المهارة.")

    prose = body[end + 4:]
    if not re.search(r"^#{1,3}\s*When to Use|^#{1,3}\s*متى تُستخدم", prose, re.M | re.I):
        return LessonValidation(False, "المهارة لازم تحتوي قسم «When to Use» أو «متى تُستخدم».")
    if len(prose.strip()) < 120:
        return LessonValidation(False, "الإجراءات نفسها قصيرة جدًا بعد المقدمة.")

    secret = _find_secret(body)
    if secret:
        return LessonValidation(False, f"المهارة تحتوي ما يبدو سرًّا ({secret}). لا تُخزَّن الأسرار.")
    for pattern in NEGATIVE_CLAIM_PATTERNS:
        match = pattern.search(body)
        if match:
            return LessonValidation(
                False,
                f"المهارة تثبّت ادعاءً سلبيًا دائمًا ({match.group(0)}). "
                "سجّل الإصلاح أو أسلوب العمل، لا «الأداة لا تعمل».",
            )
    return LessonValidation(
        True, "ok", "\n".join(_normalize_lines(prose)), description.group(1).strip().strip('"')
    )


def _existing_lessons(agent_id: str) -> dict[str, str]:
    found: dict[str, str] = {}
    agent_dir = LEARNED_ROOT / agent_id
    if not agent_dir.is_dir():
        return found
    for path in sorted(agent_dir.glob("*/SKILL.md")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in _normalize_lines(text):
            found.setdefault(line, path.parent.name)
    return found


def find_duplicate_lesson(agent_id: str, name: str, body: str) -> str | None:
    """Return the skill that already carries this rule, so knowledge is stored once."""
    existing = _existing_lessons(agent_id)
    for line in _normalize_lines(body):
        owner = existing.get(line)
        if owner and owner != name:
            return owner
    return None


def _bump_version(content: str) -> str:
    match = re.search(r"^version:\s*(\d+)\.(\d+)\.(\d+)\s*$", content, re.M)
    if match:
        major, minor, patch = (int(match.group(i)) for i in (1, 2, 3))
        new = f"version: {major}.{minor}.{patch + 1}"
        return content[: match.start()] + new + content[match.end():]
    front_end = content.find("\n---", 3)
    return content[:front_end] + "\nversion: 1.1.0" + content[front_end:]


def _provenance_comment(agent_id: str, origin: str, evidence: str) -> str:
    digest = hashlib.sha256(evidence.encode("utf-8")).hexdigest()[:16]
    return (
        f"\n\n<!-- provenance: agent={agent_id} origin={origin} "
        f"evidence_sha256={digest} recorded_at={time.strftime('%Y-%m-%dT%H:%M:%S')} -->\n"
    )


def _append_ledger(record: dict) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with LEDGER.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def _backup_existing(agent_id: str, name: str, content: str) -> str | None:
    if not content:
        return None
    target = BACKUP_ROOT / agent_id / name / f"{time.strftime('%Y%m%d-%H%M%S')}.md"
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    target.write_text(content, encoding="utf-8")
    return str(target)


def create_learned_skill(
    agent_id: str,
    name: str,
    content: str,
    *,
    evidence: str = "",
    origin: str = "experience",
    artifacts: dict | None = None,
) -> dict:
    """Store a brand-new learned skill for one agent after full validation."""
    validation = validate_lesson(agent_id, name, content)
    if not validation.ok:
        _append_ledger({
            "action": "create", "agent": agent_id, "skill": name,
            "result": "rejected", "reason": validation.reason,
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        })
        raise ValueError(f"رُفضت المهارة: {validation.reason}")

    target = _skill_file(agent_id, name)
    if target.is_file():
        raise ValueError(
            f"المهارة '{name}' موجودة بالفعل للوكيل {agent_id}. استخدم patch_learned_skill لتحديثها."
        )
    duplicate_owner = find_duplicate_lesson(agent_id, name, content)
    if duplicate_owner:
        raise ValueError(
            f"نفس الدرس موجود بالفعل في المهارة '{duplicate_owner}'. عدّلها بدل تكرار المعرفة."
        )

    payload = content.rstrip() + _provenance_comment(agent_id, origin, evidence or content)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    target.write_text(payload, encoding="utf-8")
    target.chmod(0o600)
    artifact_files = _write_skill_artifacts(agent_id, name, artifacts)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    _append_ledger({
        "action": "create", "agent": agent_id, "skill": name, "result": "stored", "artifacts": artifact_files,
        "sha256": digest, "origin": origin, "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })
    try:
        from app.sira_bridge import schedule_lesson_ingest

        schedule_lesson_ingest(agent_id, name, payload, evidence=evidence)
    except Exception:  # noqa: BLE001 - الجسر اختياري ولا يُسقط حفظ الدرس محليًا
        pass
    return {"action": "create", "agent": agent_id, "skill": name, "path": str(target), "artifacts": artifact_files, "sha256": digest}


def patch_learned_skill(
    agent_id: str,
    name: str,
    content: str,
    *,
    evidence: str = "",
    origin: str = "experience",
    artifacts: dict | None = None,
) -> dict:
    """Replace a learned skill's content; requires the skill to exist and pass validation."""
    _validate_agent(agent_id)
    name = _validate_name(name)
    target = _skill_file(agent_id, name)
    if not target.is_file():
        raise ValueError(
            f"المهارة '{name}' غير موجودة للوكيل {agent_id}. استخدم create_learned_skill."
        )
    validation = validate_lesson(agent_id, name, content)
    if not validation.ok:
        _append_ledger({
            "action": "patch", "agent": agent_id, "skill": name,
            "result": "rejected", "reason": validation.reason,
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        })
        raise ValueError(f"رُفض التعديل: {validation.reason}")

    previous = target.read_text(encoding="utf-8")
    backup = _backup_existing(agent_id, name, previous)
    payload = _bump_version(content.rstrip()) + _provenance_comment(agent_id, origin, evidence or content)
    try:
        from app.sira_bridge import schedule_lesson_ingest

        schedule_lesson_ingest(agent_id, name, payload, evidence=evidence)
    except Exception:  # noqa: BLE001
        pass
    target.write_text(payload, encoding="utf-8")
    target.chmod(0o600)
    artifact_files = _write_skill_artifacts(agent_id, name, artifacts)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    _append_ledger({
        "action": "patch", "agent": agent_id, "skill": name, "result": "stored", "artifacts": artifact_files,
        "sha256": digest, "backup": backup, "origin": origin,
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })
    return {
        "action": "patch", "agent": agent_id, "skill": name,
        "path": str(target), "artifacts": artifact_files, "sha256": digest, "backup": backup,
    }


def list_learned_skills(agent_id: str) -> list[dict]:
    _validate_agent(agent_id)
    agent_dir = LEARNED_ROOT / agent_id
    if not agent_dir.is_dir():
        return []
    rows: list[dict] = []
    for path in sorted(agent_dir.glob("*/SKILL.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        description = re.search(r"^description:\s*(.+)$", text, re.M)
        version = re.search(r"^version:\s*(.+)$", text, re.M)
        rows.append({
            "name": path.parent.name,
            "description": (description.group(1).strip().strip('"') if description else ""),
            "version": (version.group(1).strip() if version else "1.0.0"),
            "path": str(path),
        })
    return rows


def read_learned_skill(agent_id: str, name: str) -> str | None:
    """Read one learned skill; an invalid or absent name simply yields None."""
    _validate_agent(agent_id)
    try:
        target = _skill_file(agent_id, _validate_name(name))
    except ValueError:
        return None
    if not target.is_file():
        return None
    return target.read_text(encoding="utf-8", errors="replace")



ARTIFACT_DIRS = {"scripts", "templates", "references", "tests"}
MAX_ARTIFACTS = 24
MAX_ARTIFACT_BYTES = 64000

def _write_skill_artifacts(agent_id, name, artifacts):
    if not artifacts:
        return []
    if not isinstance(artifacts, dict) or len(artifacts) > MAX_ARTIFACTS:
        raise ValueError("ملفات المهارة المساعدة لازم تكون كائنًا لا يتجاوز 24 ملفًا.")
    root = _skill_dir(agent_id, name).resolve()
    written, total = [], 0
    for relative, content in artifacts.items():
        rel = Path(str(relative))
        if rel.is_absolute() or ".." in rel.parts or len(rel.parts) < 2 or rel.parts[0] not in ARTIFACT_DIRS:
            raise ValueError(f"مسار ملف مساعد غير مسموح: {relative}")
        if not isinstance(content, str):
            raise ValueError(f"محتوى الملف لازم يكون نصًا: {relative}")
        total += len(content.encode("utf-8"))
        if total > MAX_ARTIFACT_BYTES:
            raise ValueError("إجمالي الملفات المساعدة تجاوز 64KB.")
        target = (root / rel).resolve()
        if root not in target.parents:
            raise ValueError("محاولة خروج من مجلد المهارة مرفوضة.")
        if target.exists():
            stamp = time.strftime("%Y%m%d-%H%M%S")
            backup = BACKUP_ROOT / agent_id / name / stamp / rel
            backup.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            backup.write_bytes(target.read_bytes())
            backup.chmod(0o600)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        target.write_text(content, encoding="utf-8")
        target.chmod(0o600)
        written.append(str(rel))
    return written

def list_skill_package(agent_id, name):
    _validate_agent(agent_id)
    name = _validate_name(name)
    root = _skill_dir(agent_id, name)
    if not root.is_dir():
        raise ValueError("حزمة المهارة غير موجودة.")
    files = [str(p.relative_to(root)) for p in sorted(root.rglob("*")) if p.is_file() and not p.is_symlink()]
    return {"agent": agent_id, "skill": name, "files": files, "scripts_are_executable": False}

def read_skill_artifact(agent_id, name, relative_path):
    _validate_agent(agent_id)
    name = _validate_name(name)
    rel = Path(relative_path)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.parts[0] not in ARTIFACT_DIRS:
        raise ValueError("مسار ملف مساعد غير مسموح.")
    root = _skill_dir(agent_id, name).resolve()
    target = (root / rel).resolve()
    if root not in target.parents or target.is_symlink() or not target.is_file():
        raise ValueError("الملف غير موجود أو غير مسموح.")
    if target.stat().st_size > MAX_ARTIFACT_BYTES:
        raise ValueError("الملف أكبر من الحد المسموح للقراءة.")
    return target.read_text(encoding="utf-8", errors="replace")

def extract_lesson_candidates(task: str, answer: str, outcome_markers: str = "", agent_id: str = "") -> dict:
    """Deterministic evidence digest fed to the review step (no model call)."""
    text = f"{task}\n{answer}"
    commands = sorted(set(re.findall(r"\b(?:run_bixo_project_check|apply_bixo_code_patch|rollback_bixo_last_patch|pytest|compileall)\b", text)))
    checks = sorted(set(re.findall(r"check=([a-z_]+)", text)))
    failures = len(re.findall(r"(?i)\b(failed|error|traceback|فشل|خطأ)\b", answer))
    retries = answer.count("RETRY")
    markers = outcome_markers or "NO_MARKER"
    blocked = "BLOCKED" in markers
    # A run counts as productive when an independent signal confirms a real result:
    # an explicit DONE marker, a passing test/suite, or a zero exit code from a tool.
    confirmed = (
        "DONE" in markers
        or "tests=PASSED" in answer
        or "exit_code=0" in answer
        or "TOOLS_CONFIRMED" in markers
    )
    research_urls = sorted(set(re.findall(r"https?://[^\s)\]>]+", answer)))
    research_evidence = agent_id == "sira" and len(research_urls) >= 2 and not blocked
    confirmed = confirmed or research_evidence
    return {
        "task": task[:600],
        "outcome_markers": markers,
        "tools_used": commands,
        "checks_run": checks,
        "failure_signals": failures,
        "retry_markers": retries,
        "source_evidence_count": len(research_urls),
        "evidence_backed_research": research_evidence,
        "productive": confirmed and not blocked,
        "failure_heavy": failures > 0 and not confirmed,
    }



_ACTIVE_SKILL_SCOPE: ContextVar[dict | None] = ContextVar("bixo_active_skill_scope", default=None)

def begin_skill_usage_scope(agent_id: str) -> Token:
    _validate_agent(agent_id)
    return _ACTIVE_SKILL_SCOPE.set({"agent": agent_id, "loaded": set()})

def finish_skill_usage_scope(token: Token, *, productive: bool, task_summary: str = "") -> dict:
    scope = _ACTIVE_SKILL_SCOPE.get() or {}
    agent_id = scope.get("agent", "")
    names = sorted(scope.get("loaded", set()))
    if productive and agent_id:
        for name in names:
            _append_usage_event(agent_id, name, "applied", task_summary)
    _ACTIVE_SKILL_SCOPE.reset(token)
    return {"agent": agent_id, "loaded": names, "applied": names if productive else [], "productive": productive}

def _append_usage_event(agent_id: str, name: str, event: str, task_summary: str = "") -> None:
    summary = re.sub(r"\s+", " ", (task_summary or "").strip())[:500]
    digest = hashlib.sha256(summary.encode("utf-8")).hexdigest() if summary else ""
    record = {"event": event, "agent": agent_id, "skill": name,
              "task_sha256": digest, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    USAGE_LEDGER.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = __import__("os").open(USAGE_LEDGER, __import__("os").O_WRONLY | __import__("os").O_CREAT | __import__("os").O_APPEND, 0o600)
    with __import__("os").fdopen(fd, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        stream.flush()
        __import__("os").fsync(stream.fileno())

def record_skill_use(agent_id: str, name: str, task_summary: str = "") -> dict:
    """Record an agent-confirmed skill use without storing private task text."""
    _validate_agent(agent_id)
    from app.skill_registry import skills_for_agent

    visible = {ref.name: ref for ref in skills_for_agent(agent_id)}
    ref = visible.get((name or "").strip())
    if ref is None:
        raise ValueError(f"المهارة '{name}' غير متاحة للوكيل {agent_id}.")
    _append_usage_event(agent_id, ref.name, "loaded", task_summary)
    scope = _ACTIVE_SKILL_SCOPE.get()
    if scope is not None and scope.get("agent") == agent_id:
        scope["loaded"].add(ref.name)
    return {"recorded": True, "event": "loaded", "agent": agent_id, "skill": ref.name, "source": ref.source}


def skill_usage_report(requester_agent_id: str, target_agent_id: str = "") -> dict:
    """Return bounded usage metrics; only SIRA/BASILLIO may inspect another agent."""
    _validate_agent(requester_agent_id)
    target = (target_agent_id or requester_agent_id).strip()
    _validate_agent(target)
    if target != requester_agent_id and requester_agent_id not in {"sira", "basillio"}:
        raise ValueError("الوكيل يمكنه مراجعة استخدام مهاراته فقط؛ SIRA وBASILLIO لهما صلاحية المراجعة المشتركة.")
    counts: dict[str, dict] = {}
    if USAGE_LEDGER.is_file():
        for line in USAGE_LEDGER.read_text(encoding="utf-8", errors="replace").splitlines()[-5000:]:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("event") not in {"loaded", "applied"} or row.get("agent") != target:
                continue
            name = str(row.get("skill") or "")
            if not name:
                continue
            item = counts.setdefault(name, {"skill": name, "loads": 0, "applications": 0, "last_used": "", "source": row.get("source", "")})
            item["loads"] += int(row.get("event") == "loaded")
            item["applications"] += int(row.get("event") == "applied")
            item["last_used"] = max(item["last_used"], str(row.get("at") or ""))
    rows = sorted(counts.values(), key=lambda x: (x["loads"] + x["applications"], x["last_used"]), reverse=True)
    return {"agent": target, "tracked_skills": len(rows), "total_uses": sum(x["loads"] + x["applications"] for x in rows), "total_loads": sum(x["loads"] for x in rows), "total_applications": sum(x["applications"] for x in rows), "skills": rows[:100]}


def skill_learning_graph(requester_agent_id: str) -> dict:
    """Build a read-only ownership/relationship graph across all BIXO agent skills."""
    _validate_agent(requester_agent_id)
    if requester_agent_id not in {"sira", "basillio"}:
        raise ValueError("رسم شبكة التعلم المشتركة متاح لـSIRA وBASILLIO فقط.")
    from app.skill_registry import skills_for_agent

    nodes: list[dict] = []
    edges: list[dict] = []
    # اقرأ مهارات كل وكيل مرة واحدة: الفحص المتداخل داخل الحلقة كان يعيد مسح
    # القرص لكل مرجع، فيتحول الرسم إلى O(n²) ويتوقف عند تراكم المهارات.
    skill_refs = {
        owner: skills_for_agent(owner, include_supervisor=False)
        for owner in sorted(VALID_AGENTS)
    }
    all_names = {ref.name for refs in skill_refs.values() for ref in refs}
    for owner, refs in skill_refs.items():
        for ref in refs:
            nodes.append({"id": f"{owner}:{ref.name}", "name": ref.name, "owner": owner,
                          "source": ref.source, "category": ref.category, "description": ref.description[:240]})
            try:
                body = ref.path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            match = re.search(r"^related_skills:\s*\[([^]]*)\]", body, re.M)
            if match:
                for related in re.findall(r"[A-Za-z0-9_-]+", match.group(1)):
                    if related in all_names:
                        edges.append({"from": f"{owner}:{ref.name}", "to_skill": related, "relation": "related_skill"})
    # Add evidence-backed usage edges from the append-only ledger. A load is
    # deliberately distinct from an applied skill; never infer application.
    usage_events = 0
    if USAGE_LEDGER.is_file():
        for line in USAGE_LEDGER.read_text(encoding="utf-8", errors="replace").splitlines()[-5000:]:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            owner, skill = event.get("agent"), event.get("skill")
            if owner not in VALID_AGENTS or not skill:
                continue
            if event.get("event") in {"loaded", "applied"}:
                edges.append({"from": f"{owner}:{skill}", "to": f"agent:{owner}",
                              "relation": event.get("event"), "at": event.get("at", "")})
                usage_events += 1
    for owner in sorted(VALID_AGENTS):
        nodes.append({"id": f"agent:{owner}", "name": owner, "type": "agent"})
    return {"nodes": nodes, "edges": edges, "agent_count": len(VALID_AGENTS),
            "owned_skill_count": sum(1 for n in nodes if n.get("owner")),
            "learned_skill_count": sum(1 for n in nodes if n.get("source") == "learned"),
            "usage_events": usage_events,
            "note": "Edges distinguish declared relationships, skill loads, and explicit applications; loaded does not mean applied."}


def register_skill_learning_tools(agent, agent_id: str) -> None:
    """Attach lesson-recording tools so an agent can persist reusable experience."""
    agent.tool_plain(
        name="create_skill_lesson",
        description=(
            "سجّل درسًا قابلاً لإعادة الاستخدام كمهارة جديدة لهذا الوكيل. المحتوى لازم يبدأ "
            "بـfrontmatter فيه name وdescription ويحتوي قسم «When to Use». تُرفض المهارات "
            "المكررة أو التي تحوي أسرارًا أو ادعاءات سلبية دائمة."
        ),
        timeout=20,
    )(lambda name, content, evidence="", artifacts_json="": create_learned_skill(
        agent_id, name, content, evidence=evidence,
        artifacts=json.loads(artifacts_json) if artifacts_json else None
    ))
    agent.tool_plain(
        name="patch_skill_lesson",
        description=(
            "حدّث مهارة تعلمها هذا الوكيل سابقًا بدل إنشاء نسخة ثانية (يحفظ نسخة احتياطية "
            "ويرفع رقم الإصدار)."
        ),
        timeout=20,
    )(lambda name, content, evidence="", artifacts_json="": patch_learned_skill(
        agent_id, name, content, evidence=evidence,
        artifacts=json.loads(artifacts_json) if artifacts_json else None
    ))
    agent.tool_plain(
        name="list_skill_package_files",
        description="اعرض ملفات حزمة مهارة مكتسبة بما فيها scripts/templates/references/tests.",
        timeout=15,
    )(lambda name: list_skill_package(agent_id, name))
    agent.tool_plain(
        name="read_skill_package_file",
        description="اقرأ ملفًا مساعدًا محددًا داخل حزمة مهارة مكتسبة. الملفات التنفيذية لا تُشغّل تلقائيًا.",
        timeout=15,
    )(lambda name, relative_path: read_skill_artifact(agent_id, name, relative_path))
    agent.tool_plain(
        name="list_learned_skills",
        description="اعرض المهارات المكتسبة من الخبرة لهذا الوكيل مع وصفها وإصدارها.",
        timeout=15,
    )(lambda: list_learned_skills(agent_id))
    agent.tool_plain(
        name="read_learned_skill",
        description="اقرأ مهارة مكتسبة بالكامل قبل استخدامها في مهمة مشابهة.",
        timeout=15,
    )(lambda name: read_learned_skill(agent_id, name) or "لا توجد مهارة بهذا الاسم.")
    agent.tool_plain(
        name="record_skill_use",
        description="سجّل استخدام مهارة متاحة لهذا الوكيل بعد تطبيقها فعليًا؛ يُحفظ ملخص بصمة فقط دون نص المهمة.",
        timeout=15,
    )(lambda name, task_summary="": record_skill_use(agent_id, name, task_summary))
    agent.tool_plain(
        name="get_skill_usage_report",
        description="اعرض إحصاءات استخدام المهارات لهذا الوكيل. SIRA وBASILLIO يمكنهما تحديد وكيل آخر للمراجعة المشتركة.",
        timeout=15,
    )(lambda target_agent_id="": skill_usage_report(agent_id, target_agent_id))
    if agent_id in {"sira", "basillio"}:
        agent.tool_plain(
            name="get_skill_learning_graph",
            description="اعرض شبكة ملكية المهارات والعلاقات المعلنة بين مهارات وكلاء BIXO لاكتشاف التداخل والفجوات.",
            timeout=20,
        )(lambda: skill_learning_graph(agent_id))


# ---------------------------------------------------------------------------
# Review step: turn a finished task into a validated lesson proposal.
# ---------------------------------------------------------------------------

REVIEW_INSTRUCTIONS = (
    "أنت مراجع تعلّم لوكيل {agent}. حلّل المهمة والنتيجة والأدلة التالية، وقرّر هل فيها درس "
    "قابل لإعادة الاستخدام في فئة كاملة من المهام.\n"
    "القواعد:\n"
    "1) لا تنسخ سرد الحادثة. اكتب إجراءات وقواعد عامة تصلح لمهمة مشابهة أخرى.\n"
    "2) لا تسجّل أعطالًا بيئية (حزمة ناقصة، مفتاح غير مضبوط) ولا ادعاءات سلبية دائمة عن الأدوات.\n"
    "3) لا تسجّل مهامًا عابرة (تلخيص مقال اليوم) ولا فشلًا لم يُحلّ.\n"
    "4) إن كان الدرس موجودًا في مهارة قائمة فاقترح patch على اسمها.\n"
    "5) الاسم على مستوى الفئة: حروف لاتينية صغيرة وكلمات بشرطات، بلا أرقام ولا كلمات مثل fix/issue/today.\n"
    "6) لا تكتب أي أسرار أو مفاتيح أو توكنات.\n"
    "7) أمثلة أسماء صالحة: bixo-tool-registration-convention، sira-reference-data-layout، "
    "tiro-trade-journal-fields. أي اصطلاح خاص بـBIXO (مسار تخزين، تسمية ملف، حقول سجل) هو درس جديد "
    "إلا إذا ورد اسمه حرفيًا في المهارات القائمة.\n"
    "8) القرار إلزامي: إن كان الدرس يخص قرارًا أو اصطلاحًا أو ترتيبًا خاصًا بـBIXO ولم يغطّه "
    "أي اسم من قائمة المهارات القائمة حرفيًا، فالقرار create (أو patch إن كان يوسّع مهارة مكتسبة). "
    "استخدم none فقط إذا كان الدرس إعادة صياغة واضحة لمهارة قائمة، واذكر اسمها في covered_by.\n"
    "أخرج JSON فقط بلا أي شرح أو markdown بمفاتيح: action (create|patch|none)، name، description، "
    "when_to_use، steps (قائمة)، pitfalls (قائمة)، evidence (جملة واحدة)، covered_by (اسم مهارة أو \"\")."
)


def _extract_json(text: str) -> dict | None:
    if not text:
        return None
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        payload = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def render_skill_markdown(proposal: dict, agent_id: str) -> str:
    """Build the SKILL.md body from a validated proposal."""
    name = proposal["name"]
    description = (proposal.get("description") or "").strip().replace("\n", " ")
    when = (proposal.get("when_to_use") or "").strip()
    steps = [str(s).strip() for s in (proposal.get("steps") or []) if str(s).strip()]
    pitfalls = [str(s).strip() for s in (proposal.get("pitfalls") or []) if str(s).strip()]
    lines = [
        "---",
        f"name: {name}",
        f"description: {description}",
        "version: 1.0.0",
        f"author: {agent_id} (skill learning loop)",
        "license: MIT",
        "platforms: [linux]",
        "---",
        "",
        f"# {name.replace('-', ' ').title()}",
        "",
        "## When to Use",
        "",
        when or description,
        "",
        "## Procedure",
        "",
    ]
    lines.extend(f"{index}. {step}" for index, step in enumerate(steps, 1))
    if pitfalls:
        lines.extend(["", "## Pitfalls", ""])
        lines.extend(f"- {item}" for item in pitfalls)
    return "\n".join(lines) + "\n"


async def review_experience(
    factory,
    agent_id: str,
    task: str,
    answer: str,
    evidence: str = "",
    allow_cloud_memory: bool = False,
) -> dict:
    """Ask the agent's own model for a lesson proposal, then validate and store it."""
    from app.schemas import AgentOutput  # local import keeps module import-light

    digest = extract_lesson_candidates(task, answer, extract_outcome_markers(answer), agent_id=agent_id)
    if not digest["productive"]:
        return {
            "action": "none",
            "reason": "المهمة لم تنته بنتيجة متحققة؛ لا تُسجَّل محاولات فاشلة كإجراء موثوق.",
            "digest": digest,
        }

    domain = _review_domain_for(agent_id)
    try:
        from app.skill_registry import skills_for_agent

        existing = ", ".join(
            f"{ref.name}" for ref in skills_for_agent(agent_id)
        ) or "لا شيء"
    except Exception:  # noqa: BLE001 - listing must not block learning
        existing = "غير متاح"
    prompt = (
        REVIEW_INSTRUCTIONS.format(agent=agent_id)
        + f"\n\nالمهارات القائمة لهذا الوكيل:\n{existing}"
        + f"\n\nالمهمة:\n{task[:2500]}\n\nالنتيجة:\n{answer[:5000]}"
        + f"\n\nالأدلة الآلية:\n{json.dumps(digest, ensure_ascii=False)}"
        + f"\n\nالأدلة الإضافية:\n{evidence[:1500]}"
    )
    try:
        output: AgentOutput = await factory.run(
            domain, prompt, "", assistant="bixo",
            allow_cloud_memory=allow_cloud_memory, max_tokens_override=REVIEW_MAX_TOKENS,
        )
    except Exception as exc:  # noqa: BLE001 - a failed review must not break the task
        return {"action": "none", "reason": f"تعذر تشغيل مراجعة التعلّم ({type(exc).__name__}).", "digest": digest}

    proposal = _extract_json(output.answer or "")
    if not proposal:
        # One bounded repair attempt: some providers wrap or truncate JSON.
        repair_prompt = (
            prompt
            + "\n\nمخرجاتك السابقة لم تكن JSON صالحًا. أعد الإخراج الآن: كائن JSON واحد فقط، "
            'بلا أي نص قبله أو بعده وبلا markdown. المفاتيح المطلوبة: action وname وdescription '
            'وwhen_to_use وsteps وpitfalls وevidence وcovered_by.'
        )
        try:
            repaired = await factory.run(
                domain, repair_prompt, "", assistant="bixo",
                allow_cloud_memory=allow_cloud_memory, max_tokens_override=REVIEW_MAX_TOKENS,
            )
            proposal = _extract_json(repaired.answer or "")
        except Exception:  # noqa: BLE001 - repair is best-effort
            proposal = None
    if not proposal:
        return {"action": "none", "reason": "لم يرجع المراجع اقتراحًا صالحًا.", "digest": digest}
    action = str(proposal.get("action", "none")).lower()
    if action not in {"create", "patch"}:
        covered = str(proposal.get("covered_by") or "").strip()
        reason = (
            f"الدرس مغطّى بالمهارة القائمة: {covered}." if covered
            else "المراجع لم يجد درسًا قابلًا للحفظ."
        )
        return {"action": "none", "reason": reason, "digest": digest}

    try:
        proposal["name"] = _validate_name(str(proposal.get("name", "")))
    except ValueError as exc:
        corrected = await _retry_with_rejection(factory, domain, proposal, str(exc), prompt, allow_cloud_memory)
        if corrected is None:
            return {"action": "none", "reason": str(exc), "digest": digest}
        proposal = corrected
        try:
            proposal["name"] = _validate_name(str(proposal.get("name", "")))
        except ValueError as exc2:
            return {"action": "none", "reason": str(exc2), "digest": digest}
    name = proposal["name"]
    content = render_skill_markdown(proposal, agent_id)
    try:
        if action == "patch":
            return {**patch_learned_skill(agent_id, name, content, evidence=evidence or task, origin="experience_review"), "digest": digest}
        return {**create_learned_skill(agent_id, name, content, evidence=evidence or task, origin="experience_review"), "digest": digest}
    except ValueError as exc:
        return {"action": "rejected", "reason": str(exc), "skill": name, "digest": digest}


async def _retry_with_rejection(
    factory, domain: str, proposal: dict, reason: str, original_prompt: str, allow_cloud_memory: bool
) -> dict | None:
    """Ask once more, quoting the exact rule that was violated."""
    retry_prompt = (
        original_prompt
        + "\n\nمحاولتك السابقة رُفضت: "
        + reason
        + "\nأعد الإخراج بصيغة JSON فقط مع اسم مهارة إنجليزي على مستوى الفئة: "
        "حروف لاتينية صغيرة وكلمات مفصولة بشرطة (مثال: arabic-digit-normalization)، "
        "بلا أرقام ولا كلمات fix/issue/today/debug. لا تكرر نفس الاسم المرفوض."
    )
    try:
        output = await factory.run(
            domain, retry_prompt, "", assistant="bixo", allow_cloud_memory=allow_cloud_memory
        )
    except Exception:  # noqa: BLE001 - retry is best-effort
        return None
    corrected = _extract_json(output.answer or "")
    if not corrected or str(corrected.get("action", "")).lower() not in {"create", "patch"}:
        return None
    return corrected


def extract_outcome_markers(answer: str) -> str:
    markers = []
    for marker, label in (
        ("[[BIXO_STATUS: DONE]]", "DONE"),
        ("[[BIXO_STATUS: BLOCKED]]", "BLOCKED"),
        ("[[BIXO_REVIEW: APPROVED]]", "REVIEW_APPROVED"),
        ("[[BIXO_REVIEW: CHANGES]]", "REVIEW_CHANGES"),
    ):
        if marker in answer:
            markers.append(label)
    if "tests=PASSED" in answer or "exit_code=0" in answer:
        markers.append("TOOLS_CONFIRMED")
    return "+".join(markers) if markers else "NO_MARKER"


def _review_domain_for(agent_id: str) -> str:
    return {
        "bixo": "coding", "diva": "content_design", "niro": "niro", "tiro": "trading",
        "sira": "sira", "wavica": "accounting", "vira": "vira", "fino": "fino",
        "basillio": "general",
    }.get(agent_id, "general")


# app.skill_registry cannot import this module (that would create a cycle),
# so the usage recorder is injected in the other direction.
try:
    from app.skill_registry import set_skill_use_recorder as _set_recorder

    _set_recorder(record_skill_use)
except Exception:  # noqa: BLE001 - the recorder is optional telemetry
    pass
