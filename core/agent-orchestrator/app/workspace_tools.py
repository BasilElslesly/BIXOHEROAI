"""Safe, read-only discovery of BIXO's local project and knowledge files."""
from __future__ import annotations
import os
from pathlib import Path

WORKSPACE = Path("/home/basil/BIXOHEROAI").resolve()
MAX_FILE_BYTES = 512_000
MAX_RESULTS = 40
ALLOWED_SUFFIXES = {".py", ".md", ".rst", ".txt", ".json", ".jsonc", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".html", ".css", ".js", ".jsx", ".ts", ".tsx", ".sql", ".sh", ".xml", ".csv"}
BLOCKED_PARTS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".opencode", "secrets", "credentials", "private", "backups", "logs", "data", "models", ".kilo", ".playwright-mcp"}
BLOCKED_NAMES = {".env", ".env.local", ".env.production", "auth.json", "credentials.json", "id_rsa", "id_ed25519", "token.json"}

def _safe_path(raw: str) -> Path:
    value = raw.strip().replace("\\", "/")
    candidate = Path(value)
    if candidate.is_absolute() or not value or any(part in {"", ".", ".."} for part in value.split("/")):
        raise ValueError("المسار لازم يكون نسبي داخل BIXO.")
    if any(part.casefold() in BLOCKED_PARTS for part in candidate.parts):
        raise ValueError("المسار يحتوي مجلدًا محميًا.")
    if candidate.name.casefold() in BLOCKED_NAMES or candidate.name.casefold().startswith(".env"):
        raise ValueError("ملفات الأسرار والإعدادات الحساسة غير متاحة للقراءة.")
    if candidate.suffix.casefold() not in ALLOWED_SUFFIXES:
        raise ValueError("نوع الملف غير موجود في قائمة القراءة المسموحة.")
    unresolved = WORKSPACE / candidate
    current = WORKSPACE
    for part in candidate.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("المسارات الرمزية غير متاحة للقراءة.")
    target = unresolved.resolve(strict=True)
    if not target.is_relative_to(WORKSPACE) or any(part.casefold() in BLOCKED_PARTS for part in target.relative_to(WORKSPACE).parts) or not target.is_file():
        raise ValueError("الملف غير موجود أو خارج نطاق القراءة المسموح.")
    if target.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("الملف أكبر من حد القراءة الآمن.")
    return target

def read_workspace_file(path: str) -> str:
    target = _safe_path(path)
    try:
        return target.read_text(encoding="utf-8")[:MAX_FILE_BYTES]
    except UnicodeDecodeError as exc:
        raise ValueError("الملف ليس نص UTF-8 صالحًا.") from exc

def search_workspace(query: str, roots: str = ".") -> str:
    needle = query.strip().casefold()
    if len(needle) < 2 or len(needle) > 160:
        raise ValueError("عبارة البحث لازم تكون من 2 إلى 160 حرفًا.")
    root = (WORKSPACE / roots.strip()).resolve()
    if not root.is_relative_to(WORKSPACE) or not root.is_dir():
        raise ValueError("نطاق البحث لازم يكون مجلدًا داخل BIXO.")
    hits = []
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if d.casefold() not in BLOCKED_PARTS and not (Path(current) / d).is_symlink()]
        for name in files:
            path = Path(current) / name
            if path.is_symlink() or path.suffix.casefold() not in ALLOWED_SUFFIXES or name.casefold() in BLOCKED_NAMES or name.casefold().startswith(".env"):
                continue
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
                lines = path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            count = 0
            for line_no, line in enumerate(lines, 1):
                if needle in line.casefold():
                    hits.append(f"{path.relative_to(WORKSPACE).as_posix()}:{line_no}: {line.strip()[:300]}")
                    count += 1
                    if count >= 8 or len(hits) >= MAX_RESULTS:
                        break
            if len(hits) >= MAX_RESULTS:
                break
        if len(hits) >= MAX_RESULTS:
            break
    return "\n".join(hits) if hits else "لا توجد نتائج مطابقة في الملفات النصية المسموح بها."

def list_workspace_files(path: str = ".", limit: int = 100) -> str:
    if not 1 <= limit <= 200:
        raise ValueError("الحد لازم يكون بين 1 و200.")
    unresolved = WORKSPACE / path.strip()
    if unresolved.is_symlink():
        raise ValueError("المسارات الرمزية غير متاحة للعرض.")
    root = unresolved.resolve()
    if not root.is_relative_to(WORKSPACE) or any(part.casefold() in BLOCKED_PARTS for part in root.relative_to(WORKSPACE).parts) or not root.is_dir():
        raise ValueError("المجلد خارج مساحة BIXO أو غير موجود.")
    items = []
    for item in sorted(root.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold())):
        if item.is_symlink() or item.name.casefold() in BLOCKED_PARTS or item.name.casefold().startswith(".env"):
            continue
        if item.is_dir():
            items.append(f"[DIR] {item.name}/")
        elif item.suffix.casefold() in ALLOWED_SUFFIXES and item.name.casefold() not in BLOCKED_NAMES:
            items.append(f"[FILE] {item.name} ({item.stat().st_size} bytes)")
        if len(items) >= limit:
            break
    return "\n".join(items) if items else "المجلد لا يحتوي ملفات مسموحًا بعرضها."

def register_workspace_tools(agent) -> None:
    agent.tool_plain(name="search_bixo_workspace", description="ابحث في كود BIXO وتوثيقه وذاكرته ومكتبته المحلية. بحث نصي للقراءة فقط مع استبعاد الأسرار والبيانات التشغيلية.", timeout=30)(search_workspace)
    agent.tool_plain(name="read_bixo_workspace_file", description="اقرأ ملفًا نصيًا محددًا من مشروع BIXO بعد فحص المسار والحجم ومنع الملفات الحساسة.", timeout=15)(read_workspace_file)
    agent.tool_plain(name="list_bixo_workspace_files", description="اعرض محتويات مجلد داخل مشروع BIXO مع استبعاد الأسرار والمجلدات المحمية.", timeout=15)(list_workspace_files)

