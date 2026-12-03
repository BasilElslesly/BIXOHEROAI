"""Incremental, allowlisted multimodal-document text index for Basil Memories."""
from __future__ import annotations

import csv
import hashlib
import io
import os
import re
from pathlib import Path

from app.config import Settings
from app.knowledge import ingest_document

ROOT = Path("/home/basil/BIXOHEROAI").resolve()
ALLOWED_ROOTS = (
    "core", "apps", "docs", "kernel", "packages", "plugins",
    "shared", "integrations", "library/references", "library/local-resources",
    "library/documents", "library/knowledge",
)
TEXT_SUFFIXES = {
    ".py", ".md", ".rst", ".txt", ".toml", ".yaml", ".yml",
    ".ts", ".tsx", ".js", ".jsx", ".html", ".css", ".sql", ".sh",
}
DOCUMENT_SUFFIXES = {".pdf", ".docx", ".xlsx", ".pptx", ".csv"}
ALLOWED_SUFFIXES = TEXT_SUFFIXES | DOCUMENT_SUFFIXES
CODE_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".css", ".sql", ".sh", ".toml", ".yaml", ".yml"}
EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    ".ruff_cache", "secrets", "private", "credentials", "backups", "data",
    "models", "logs", "archive", ".bixo-lab", ".config", ".local", "media",
}
SENSITIVE_NAME = re.compile(r"(secret|credential|token|password|private.?key|\.env)", re.I)
SENSITIVE_CONTENT = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|"
    r"(?:api[_-]?key|access[_-]?token|client[_-]?secret)\s*[:=]\s*['\"]?[A-Za-z0-9_./+:-]{16,}",
    re.IGNORECASE,
)
MAX_FILE_BYTES = 12_000_000
MAX_TOTAL_BYTES_PER_RUN = 120_000_000
MAX_FILES_PER_RUN = 1200
MAX_EXTRACTED_CHARS_PER_FILE = 5_000_000


def _extract_text(path: Path) -> tuple[str, str] | None:
    """Return (text, parser) for safe allowlisted files; never follows symlinks."""
    suffix = path.suffix.lower()
    if suffix not in ALLOWED_SUFFIXES or SENSITIVE_NAME.search(path.name):
        return None
    try:
        if path.is_symlink() or path.stat().st_size > MAX_FILE_BYTES:
            return None
        if suffix in TEXT_SUFFIXES:
            text = path.read_text(encoding="utf-8")
            parser = "utf8_text"
        elif suffix == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(str(path), strict=False)
            text = "\n\n".join(page.extract_text() or "" for page in reader.pages[:2000])
            parser = "pypdf"
        elif suffix == ".docx":
            from docx import Document
            doc = Document(str(path))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                parts.extend(" | ".join(cell.text.strip() for cell in row.cells) for row in table.rows)
            text, parser = "\n".join(parts), "python_docx"
        elif suffix == ".xlsx":
            from openpyxl import load_workbook
            workbook = load_workbook(path, read_only=True, data_only=True)
            parts = []
            cells = 0
            for sheet in workbook.worksheets:
                parts.append(f"[Sheet: {sheet.title}]")
                for row in sheet.iter_rows(values_only=True):
                    values = [str(value)[:2000] if value is not None else "" for value in row]
                    if any(values):
                        parts.append(" | ".join(values))
                    cells += len(values)
                    if cells >= 200_000:
                        break
                if cells >= 200_000:
                    break
            workbook.close()
            text, parser = "\n".join(parts), "openpyxl"
        elif suffix == ".pptx":
            from pptx import Presentation
            presentation = Presentation(str(path))
            parts = []
            for index, slide in enumerate(presentation.slides, start=1):
                parts.append(f"[Slide {index}]")
                for shape in slide.shapes:
                    if getattr(shape, "has_text_frame", False) and shape.text.strip():
                        parts.append(shape.text.strip())
                    if getattr(shape, "has_table", False):
                        for row in shape.table.rows:
                            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
            text, parser = "\n".join(parts), "python_pptx"
        else:  # CSV
            raw = path.read_text(encoding="utf-8-sig")
            rows = csv.reader(io.StringIO(raw))
            text, parser = "\n".join(" | ".join(cell.strip() for cell in row) for row in rows), "csv"
    except (OSError, UnicodeDecodeError, ValueError, ImportError, KeyError, RuntimeError):
        return None
    if not text or "\x00" in text or len(text) > MAX_EXTRACTED_CHARS_PER_FILE:
        return None
    if SENSITIVE_CONTENT.search(text):
        return None
    return text, parser


async def index_workspace(settings: Settings) -> dict:
    indexed = skipped = failed = seen = total_bytes = 0
    present_sources: list[str] = []
    for relative_root in ALLOWED_ROOTS:
        base = (ROOT / relative_root).resolve()
        if ROOT not in base.parents or not base.is_dir():
            continue
        for current, dirs, files in os.walk(base, followlinks=False):
            dirs[:] = sorted(
                d for d in dirs
                if d not in EXCLUDED_DIRS and not d.startswith(".")
                and not (Path(current) / d).is_symlink()
            )
            for filename in sorted(files):
                path = Path(current) / filename
                if path.is_symlink():
                    skipped += 1
                    continue
                if path.suffix.lower() not in ALLOWED_SUFFIXES:
                    continue
                seen += 1
                if seen > MAX_FILES_PER_RUN:
                    return {"status": "partial", "indexed": indexed, "skipped": skipped,
                            "failed": failed, "scanned": seen - 1, "limit": MAX_FILES_PER_RUN,
                            "total_bytes": total_bytes}
                rel = path.relative_to(ROOT).as_posix()
                present_sources.append(rel)
                try:
                    size = path.stat().st_size
                except OSError:
                    skipped += 1
                    continue
                if size > MAX_FILE_BYTES:
                    skipped += 1
                    continue
                if total_bytes + size > MAX_TOTAL_BYTES_PER_RUN:
                    return {"status": "partial", "indexed": indexed, "skipped": skipped + 1,
                            "failed": failed, "scanned": seen, "limit": MAX_TOTAL_BYTES_PER_RUN,
                            "total_bytes": total_bytes}
                total_bytes += size
                extracted = _extract_text(path)
                if extracted is None or not extracted[0].strip():
                    skipped += 1
                    continue
                text, parser = extracted
                digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
                try:
                    await ingest_document(
                        settings, title=path.name, content=text, source=rel,
                        metadata={
                            "source_key": rel, "file_sha256": digest,
                            "source_label": "BIXO workspace document index",
                            "confidence": "source_file", "indexer": "workspace",
                            "parser": parser, "file_size_bytes": size,
                            "skip_embedding": path.suffix.lower() in CODE_SUFFIXES,
                        },
                    )
                    indexed += 1
                except Exception:
                    failed += 1
    # Reconcile stale index rows only after a complete, successful scan.
    if failed == 0:
        import psycopg
        if not settings.database_url:
            raise RuntimeError("BIXOHEROAI_DATABASE_URL is not configured")
        async with await psycopg.AsyncConnection.connect(settings.database_url) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "DELETE FROM bixo_memories WHERE user_id='basil' "
                    "AND memory_type='knowledge' AND metadata->>'indexer'='workspace' "
                    "AND NOT (metadata->>'source_key'=ANY(%s))",
                    (present_sources,),
                )
                deleted_chunks = cur.rowcount
                await conn.commit()
    else:
        deleted_chunks = 0
    return {"status": "completed" if failed == 0 else "completed_with_errors",
            "indexed": indexed, "skipped": skipped, "failed": failed,
            "scanned": seen, "total_bytes": total_bytes,
            "deleted_stale_chunks": deleted_chunks, "roots": list(ALLOWED_ROOTS)}
