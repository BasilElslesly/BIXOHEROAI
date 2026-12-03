"""نسخ احتياطي واستعادة لقاعدة بيانات FINO.

الاستخدام:
    python scripts/backup_db.py backup [--output backups]
    python scripts/backup_db.py restore --file backups/fino_2026-11-20_0200.dump.gz [--yes]
    python scripts/backup_db.py list

يعمل عبر `docker exec` على حاوية FINO المستقلة (fino-postgres)، أو عبر `pg_dump` محلي
إذا كان `FINO_DB_CONTAINER` غير معرّف. لا يلمس قواعد بيانات POS أو أي خدمة خارج نطاق FINO.
"""

from __future__ import annotations

import argparse
import gzip
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

DEFAULT_BACKUP_DIR = Path(__file__).resolve().parents[2] / "backups"


def _db_name() -> str:
    return os.getenv("FINO_DB_NAME", "fino_db")


def _db_user() -> str:
    return os.getenv("FINO_DB_USER", "fino")


def _container_name() -> str | None:
    name = os.getenv("FINO_DB_CONTAINER", "fino-postgres")
    if name and shutil.which("docker"):
        result = subprocess.run(
            ["docker", "ps", "--filter", f"name=^{name}$", "--format", "{{.Names}}"],
            capture_output=True,
            check=False,
        )
        if result.stdout.decode("utf-8", "replace").strip():
            return name
    return None


def _run_docker_dump(container: str, target: Path) -> int:
    result = subprocess.run(
        [
            "docker", "exec", container, "pg_dump",
            "-U", _db_user(), "-d", _db_name(), "--clean", "--if-exists",
        ],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        sys.stderr.write(result.stderr.decode("utf-8", "replace"))
        return result.returncode
    with gzip.open(target, "wb") as handle:
        handle.write(result.stdout)
    return 0


def _run_docker_restore(container: str, source: Path) -> int:
    with gzip.open(source, "rb") as handle:
        result = subprocess.run(
            [
                "docker", "exec", "-i", container, "pg_restore",
                "-U", _db_user(), "-d", _db_name(), "--clean", "--if-exists",
            ],
            input=handle.read(),
            capture_output=True,
            check=False,
        )
    if result.returncode != 0:
        sys.stderr.write(result.stdout.decode("utf-8", "replace"))
        sys.stderr.write(result.stderr.decode("utf-8", "replace"))
    return result.returncode


def _run_local_dump(target: Path) -> int:
    url = os.getenv("FINO_DATABASE_URL")
    if not url:
        print("FINO_DATABASE_URL غير معرّف", file=sys.stderr)
        return 2
    result = subprocess.run(["pg_dump", url, "--clean", "--if-exists"], capture_output=True, check=False)
    if result.returncode != 0:
        sys.stderr.write(result.stderr.decode("utf-8", "replace"))
        return result.returncode
    with gzip.open(target, "wb") as handle:
        handle.write(result.stdout)
    return 0


def backup(output_dir: Path) -> int:
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    target = output_dir / f"fino_{stamp}.dump.gz"
    container = _container_name()
    code = _run_docker_dump(container, target) if container else _run_local_dump(target)
    if code != 0:
        print("فشل النسخ الاحتياطي", file=sys.stderr)
        return code
    print(f"تم إنشاء النسخة: {target} ({target.stat().st_size} بايت)")
    return 0


def restore(source: Path, assume_yes: bool) -> int:
    if not source.is_file():
        print(f"الملف غير موجود: {source}", file=sys.stderr)
        return 1
    if not assume_yes:
        answer = input(
            f"سيتم استبدال قاعدة بيانات FINO بالكامل من {source}. اكتب 'نعم' للمتابعة: "
        )
        if answer.strip() not in {"نعم", "yes", "y"}:
            print("أُلغي الاسترجاع")
            return 1
    container = _container_name()
    if container:
        code = _run_docker_restore(container, source)
    else:
        url = os.getenv("FINO_DATABASE_URL")
        if not url:
            print("FINO_DATABASE_URL غير معرّف", file=sys.stderr)
            return 2
        with gzip.open(source, "rb") as handle:
            result = subprocess.run(
                ["pg_restore", url, "--clean", "--if-exists"],
                input=handle.read(),
                capture_output=True,
                check=False,
            )
        code = result.returncode
        if code != 0:
            sys.stderr.write(result.stderr.decode("utf-8", "replace"))
    if code != 0:
        print("فشل الاسترجاع", file=sys.stderr)
        return code
    print(f"تمت الاستعادة من: {source}")
    return 0


def list_backups(output_dir: Path) -> int:
    if not output_dir.is_dir():
        print("لا توجد نسخ احتياطية")
        return 0
    for item in sorted(output_dir.glob("fino_*.dump.gz"), reverse=True):
        modified = datetime.fromtimestamp(item.stat().st_mtime).isoformat(timespec="seconds")
        print(f"{item} — {item.stat().st_size} بايت — {modified}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fino-backup")
    sub = parser.add_subparsers(dest="command", required=True)

    backup_parser = sub.add_parser("backup")
    backup_parser.add_argument("--output", default=str(DEFAULT_BACKUP_DIR))

    restore_parser = sub.add_parser("restore")
    restore_parser.add_argument("--file", required=True)
    restore_parser.add_argument("--yes", action="store_true")

    list_parser = sub.add_parser("list")
    list_parser.add_argument("--output", default=str(DEFAULT_BACKUP_DIR))

    args = parser.parse_args(argv)
    if args.command == "backup":
        return backup(Path(args.output))
    if args.command == "restore":
        return restore(Path(args.file), args.yes)
    return list_backups(Path(args.output))


if __name__ == "__main__":
    sys.exit(main())
