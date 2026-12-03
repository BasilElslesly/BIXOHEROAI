"""Guarded device file discovery and organization for BIXO.

Read/search/list span approved user-data roots. Copy/move stay inside those
roots, never overwrite, never follow symlinks, and exclude credentials/runtime.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

HOME = Path("/home/basil").resolve()
ALLOWED_ROOTS = {
    "BIXOHEROAI", "BasilAI", "Documents", "Downloads", "Desktop",
    "Projects", "Public", "Pictures", "Videos",
}
BLOCKED_PARTS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    ".config", ".local", ".ssh", ".gnupg", ".pki", ".mozilla", ".var",
    ".thunderbird", "credentials", "secrets", "private", "backups", "logs",
    "data", "models", "cache", "caches", "Trash",
}
BLOCKED_NAMES = {
    ".env", ".env.local", ".env.production", "auth.json", "credentials.json",
    "token.json", "id_rsa", "id_ed25519", "known_hosts", "config",
}
TEXT_SUFFIXES = {
    ".py", ".md", ".rst", ".txt", ".json", ".jsonc", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".html", ".css", ".js", ".jsx", ".ts", ".tsx",
    ".sql", ".sh", ".xml", ".csv", ".go", ".rs", ".java", ".cs", ".php",
    ".rb", ".swift", ".kt", ".c", ".h", ".cpp", ".hpp", ".vue", ".svelte",
}
MAX_READ_BYTES = 1_000_000
MAX_SEARCH_FILE_BYTES = 1_000_000


def _is_blocked_name(name: str) -> bool:
    n = name.casefold()
    return n in BLOCKED_NAMES or n.startswith(".env") or n.endswith((".pem", ".key", ".p12", ".pfx"))


def _safe_path(raw: str, *, must_exist: bool = True) -> Path:
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = HOME / candidate
    try:
        lexical = candidate.relative_to(HOME)
    except ValueError as exc:
        raise ValueError("المسار خارج مجلد المستخدم المسموح.") from exc
    if not lexical.parts or lexical.parts[0] not in ALLOWED_ROOTS:
        raise ValueError("النطاق المسموح هو مجلدات المشاريع وملفات المستخدم المحددة فقط.")
    if any(p.casefold() in BLOCKED_PARTS or _is_blocked_name(p) for p in lexical.parts):
        raise ValueError("المسار يحتوي مجلدًا أو ملفًا حساسًا مستبعدًا.")
    current = HOME
    for part in lexical.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("المسارات الرمزية غير مسموح بها.")
    target = candidate.resolve(strict=must_exist)
    if not target.is_relative_to(HOME) or target == HOME:
        raise ValueError("المسار غير مسموح.")
    rel = target.relative_to(HOME)
    if not rel.parts or rel.parts[0] not in ALLOWED_ROOTS:
        raise ValueError("المسار خارج النطاق المسموح.")
    if any(p.casefold() in BLOCKED_PARTS or _is_blocked_name(p) for p in rel.parts):
        raise ValueError("المسار يحتوي محتوى حساسًا مستبعدًا.")
    return target


def list_device_directory(path: str = "/home/basil", offset: int = 0, limit: int = 100) -> str:
    if offset < 0 or not 1 <= limit <= 500:
        raise ValueError("offset لازم يكون صفر أو أكثر وlimit بين 1 و500.")
    root = HOME if path.rstrip("/") == str(HOME) else _safe_path(path)
    if not root.is_dir():
        raise ValueError("المسار المطلوب ليس مجلدًا.")
    items = []
    for item in sorted(root.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold())):
        if item.is_symlink() or item.name.casefold() in BLOCKED_PARTS or _is_blocked_name(item.name):
            continue
        if root == HOME and item.name not in ALLOWED_ROOTS:
            continue
        kind = "DIR" if item.is_dir() else "FILE"
        try:
            size = item.stat().st_size
        except OSError:
            size = -1
        items.append(f"[{kind}] {item} ({size} bytes)")
    page = items[offset:offset + limit]
    return f"total={len(items)} offset={offset} returned={len(page)}\n" + ("\n".join(page) if page else "لا توجد عناصر في هذه الصفحة.")


def read_device_file(path: str, offset: int = 0, length: int = 500) -> str:
    if offset < 0 or not 1 <= length <= 2000:
        raise ValueError("offset غير صالح أو length خارج النطاق 1..2000.")
    target = _safe_path(path)
    if not target.is_file() or target.suffix.casefold() not in TEXT_SUFFIXES:
        raise ValueError("القراءة متاحة للملفات النصية المعروفة فقط.")
    if target.stat().st_size > MAX_READ_BYTES:
        raise ValueError("الملف أكبر من حد القراءة الآمن؛ استخدم أداة تحليل متخصصة.")
    try:
        lines = target.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise ValueError("الملف ليس نص UTF-8 صالحًا.") from exc
    return f"file={target} total_lines={len(lines)} offset={offset}\n" + "\n".join(lines[offset:offset + length])


def search_device_files(query: str, path: str = "/home/basil", mode: str = "name", offset: int = 0, limit: int = 100) -> str:
    needle = query.strip().casefold()
    if len(needle) < 2 or len(needle) > 200 or mode not in {"name", "content"}:
        raise ValueError("حدد عبارة بحث من 2 إلى 200 حرفًا وmode=name أو content.")
    if offset < 0 or not 1 <= limit <= 500:
        raise ValueError("offset لازم يكون صفر أو أكثر وlimit بين 1 و500.")
    root = HOME if path.rstrip("/") == str(HOME) else _safe_path(path)
    if not root.is_dir():
        raise ValueError("نطاق البحث ليس مجلدًا.")
    hits: list[str] = []
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if d.casefold() not in BLOCKED_PARTS and not _is_blocked_name(d) and not (Path(current) / d).is_symlink()]
        for name in files:
            p = Path(current) / name
            if p.is_symlink() or _is_blocked_name(name):
                continue
            if mode == "name":
                if needle in name.casefold():
                    hits.append(str(p))
            elif p.suffix.casefold() in TEXT_SUFFIXES:
                try:
                    if p.stat().st_size > MAX_SEARCH_FILE_BYTES:
                        continue
                    with p.open("r", encoding="utf-8", errors="strict") as handle:
                        for line_no, line in enumerate(handle, 1):
                            if needle in line.casefold():
                                hits.append(f"{p}:{line_no}: {line.strip()[:240]}")
                                if len(hits) >= offset + limit + 500:
                                    break
                except (OSError, UnicodeDecodeError):
                    continue
    page = hits[offset:offset + limit]
    return f"matches_seen={len(hits)} offset={offset} returned={len(page)} mode={mode}\n" + ("\n".join(page) if page else "لا توجد نتائج مطابقة ضمن النطاق المفحوص.")


def _validate_tree(path: Path) -> None:
    if path.is_symlink():
        raise ValueError("لا يمكن نسخ أو نقل مسار رمزي.")
    if path.is_dir():
        for current, dirs, files in os.walk(path, followlinks=False):
            base = Path(current)
            if any(d.casefold() in BLOCKED_PARTS or _is_blocked_name(d) for d in dirs):
                raise ValueError("المجلد يحتوي مجلدات مستبعدة؛ اختر مجلدًا فرعيًا آمنًا بدل نسخ الشجرة كاملة.")
            if any((base / d).is_symlink() for d in dirs):
                raise ValueError("المجلد يحتوي روابط رمزية.")
            for name in files:
                child = base / name
                if child.is_symlink() or _is_blocked_name(name) or any(part.casefold() in BLOCKED_PARTS for part in child.relative_to(path).parts):
                    raise ValueError("المجلد يحتوي عناصر حساسة أو روابط رمزية؛ العملية مرفوضة.")
    elif _is_blocked_name(path.name):
        raise ValueError("الملف مستبعد لحماية الأسرار.")


def _transfer(source: str, destination: str, move: bool) -> str:
    src = _safe_path(source)
    if not src.exists():
        raise FileNotFoundError("المصدر غير موجود.")
    dst = _safe_path(destination, must_exist=False)
    if dst.exists() or dst.is_symlink():
        raise FileExistsError("الوجهة موجودة بالفعل؛ لن يتم الاستبدال.")
    parent = dst.parent
    if not parent.is_dir():
        raise ValueError("مجلد الوجهة لازم يكون موجودًا بالفعل.")
    _validate_tree(src)
    if src == dst or src in dst.parents:
        raise ValueError("لا يمكن نقل/نسخ مجلد إلى داخل نفسه.")
    if move:
        shutil.move(str(src), str(dst))
        action = "نقل"
    else:
        if src.is_dir():
            shutil.copytree(src, dst, symlinks=False)
        else:
            shutil.copy2(src, dst, follow_symlinks=False)
        action = "نسخ"
    return f"تم {action} العنصر إلى: {dst}"


def copy_device_item(source: str, destination: str) -> str:
    return _transfer(source, destination, False)


def move_device_item(source: str, destination: str) -> str:
    return _transfer(source, destination, True)


def register_device_filesystem_tools(agent) -> None:
    agent.tool_plain(name="list_device_directory", description="استعرض مجلدات وملفات المستخدم والمشاريع على الجهاز. استخدم pagination عبر offset وlimit. يستبعد مجلدات الأسرار والإعدادات الحساسة.", timeout=30)(list_device_directory)
    agent.tool_plain(name="search_device_files", description="ابحث في أسماء الملفات أو محتويات الملفات النصية عبر مجلدات المشاريع وملفات المستخدم المسموحة. استخدم mode=name أو content وصفحات offset/limit. البحث لا يضع حدًا إجماليًا ثابتًا للنتائج لكنه يستبعد البيانات الحساسة والملفات الثنائية.", timeout=120)(search_device_files)
    agent.tool_plain(name="read_device_file", description="اقرأ ملفًا نصيًا محددًا على الجهاز مع تقسيم القراءة إلى صفحات.", timeout=20)(read_device_file)
    agent.tool_plain(name="copy_device_item", description="انسخ ملفًا أو مجلدًا بين المسارات المسموحة داخل مجلد المستخدم. لا يستبدل الوجهات الموجودة ويرفض الأسرار والروابط الرمزية.", timeout=60)(copy_device_item)
    agent.tool_plain(name="move_device_item", description="انقل أو أعد تسمية ملف أو مجلد داخل المسارات المسموحة فقط. لا يستبدل الوجهات الموجودة ويرفض الأسرار والروابط الرمزية.", timeout=60)(move_device_item)
