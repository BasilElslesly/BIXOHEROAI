"""FINO Accounting sandbox tools for BIXO.

These tools install and audit a reusable double-entry accounting engine in
isolated BIXO projects. They do not connect to the production apps/fino
application or its database.
"""
from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

from app.project_workspace import (
    _exec,
    _existing_project,
    _sandbox_env,
    _state_dir,
    _venv,
    _write_json,
)

TOOLKIT_SOURCE = Path(__file__).parent / "bixo_accounting"
DB_NAME_PREFIX = "bixo_proj_"
SELF_TEST = '''"""Toolkit self-tests: these must pass in every accounting project."""

from datetime import date
from decimal import Decimal

import pytest

from bixo_accounting import (
    Entry,
    Line,
    UnbalancedEntry,
    fifo_cost,
    invoice_totals,
    trial_balance,
    validate_entry,
    vat_split,
)


def test_balanced_entry_passes() -> None:
    entry = Entry(date(2026, 1, 1), "sale", (
        Line("cash", debit="115"),
        Line("sales", credit="100"),
        Line("vat", credit="15"),
    ))
    validate_entry(entry)
    assert trial_balance([entry])["__totals__"]["balanced"] is True


def test_unbalanced_entry_is_rejected() -> None:
    entry = Entry(date(2026, 1, 1), "bad", (Line("cash", debit="100"), Line("sales", credit="90")))
    with pytest.raises(UnbalancedEntry):
        validate_entry(entry)


def test_vat_inclusive_and_exclusive() -> None:
    assert vat_split("114", "0.14", inclusive=True)["vat"] == Decimal("14.00")
    assert vat_split("100", "0.14")["gross"] == Decimal("114.00")


def test_invoice_and_inventory_math() -> None:
    totals = invoice_totals([{"qty": 2, "unit_price": "50", "discount": "0.1", "tax_rate": "0.14"}])
    assert totals == {"net": Decimal("90.00"), "vat": Decimal("12.60"), "gross": Decimal("102.60")}
    assert fifo_cost([(10, "5"), (5, "6")], 12)["cost"] == Decimal("62.00")
'''


def _toolkit_installed(root: Path) -> Path:
    target = root / "bixo_accounting"
    if not (target / "__init__.py").is_file():
        raise ValueError("مكتبة المحاسبة غير مثبتة؛ شغّل install_fino_accounting_toolkit أولًا.")
    return target


def install_fino_accounting_toolkit(project: str) -> str:
    """Copy the verified double-entry toolkit and its self-tests into the project."""
    root = _existing_project(project)
    target = root / "bixo_accounting"
    shutil.copytree(TOOLKIT_SOURCE, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    tests = root / "tests"
    tests.mkdir(exist_ok=True)
    (tests / "test_bixo_accounting.py").write_text(SELF_TEST, encoding="utf-8")
    _write_json(
        _state_dir(root) / "accounting.json",
        {"installed_at": time.strftime("%Y-%m-%d %H:%M:%S"), "version": "1.0"},
    )
    return (
        "تم تثبيت bixo_accounting داخل المشروع مع اختبارات ذاتية.\n"
        "الاستخدام: from bixo_accounting import D, Entry, Line, validate_entry, trial_balance, vat_split, invoice_totals, fifo_cost.\n"
        "الخطوة التالية: ثبّت المكتبات ثم run_project_tests للتأكد من نجاح الاختبارات الذاتية."
    )


def run_fino_accounting_audit(project: str, database: str = "data/app.db") -> str:
    """Audit the project's SQLite ledger: entries balanced, totals equal, no orphans."""
    root = _existing_project(project)
    _toolkit_installed(root)
    db_path = (root / database).resolve()
    if not db_path.is_relative_to(root):
        raise ValueError("مسار قاعدة البيانات خارج المشروع.")
    if not db_path.is_file():
        raise ValueError("ملف قاعدة البيانات غير موجود؛ أنشئه أو شغّل provision_fino_project_database.")
    env = _sandbox_env(root, _venv(root))
    env["PYTHONPATH"] = str(root)
    python = str((_venv(root) or Path("")).joinpath("bin", "python")) if _venv(root) else "python3"
    code, output = _exec([python, "-m", "bixo_accounting.audit", str(db_path)], root, env, 60)
    _write_json(
        _state_dir(root) / "last_audit.json",
        {"exit": code, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "output": output[-2000:]},
    )
    return f"audit={'PASSED' if code == 0 else 'FAILED'} exit={code}\n{output.strip() or '(بدون مخرجات)'}"


def provision_fino_project_database(project: str, kind: str = "sqlite") -> str:
    """Create the project database: a local SQLite file or a bixo_proj_* Postgres database."""
    root = _existing_project(project)
    choice = kind.strip().lower()
    if choice == "sqlite":
        data = root / "data"
        data.mkdir(parents=True, exist_ok=True)
        db_path = data / "app.db"
        db_path.touch(exist_ok=True)
        return f"sqlite ready: {db_path.relative_to(root)}"
    if choice != "postgres":
        raise ValueError("kind يجب أن يكون sqlite أو postgres.")
    name = DB_NAME_PREFIX + "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in root.name)[:40]
    createdb = shutil.which("createdb")
    psql = shutil.which("psql")
    if not createdb or not psql:
        raise ValueError("أدوات PostgreSQL غير مثبتة على الجهاز.")
    exists = subprocess.run(
        [psql, "-Atc", "SELECT 1 FROM pg_database WHERE datname=current_database();"],
        env={**_sandbox_env(root), "PGDATABASE": name},
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if exists.returncode == 0:
        return f"postgres database already available: {name}\nDSN=postgresql:///{name}"
    result = subprocess.run(
        [createdb, name], env=_sandbox_env(root), capture_output=True, text=True, timeout=30, check=False
    )
    if result.returncode != 0:
        raise ValueError(f"تعذر إنشاء قاعدة PostgreSQL: {(result.stderr or result.stdout).strip()[:300]}")
    _write_json(_state_dir(root) / "database.json", {"engine": "postgres", "name": name})
    return f"postgres ready: {name}\nDSN=postgresql:///{name}\n(peer auth محلي؛ لا تُستخدم بيانات اعتماد داخل المشروع)"


def backup_fino_project_database(project: str, database: str = "data/app.db") -> str:
    """Copy the project's SQLite database into .bixo/backups with a timestamp."""
    root = _existing_project(project)
    source = (root / database).resolve()
    if not source.is_relative_to(root) or not source.is_file():
        raise ValueError("ملف قاعدة البيانات غير موجود داخل المشروع.")
    backups = _state_dir(root) / "backups"
    backups.mkdir(exist_ok=True, mode=0o700)
    target = backups / f"{time.strftime('%Y%m%d-%H%M%S')}-{source.name}"
    shutil.copy2(source, target)
    target.chmod(0o600)
    return f"backup={target.relative_to(root)} size={target.stat().st_size}B"


def run_fino_project_migrations(project: str) -> str:
    """Run Alembic upgrade head, or scripts/init_db.py, or app.db init inside the project."""
    root = _existing_project(project)
    venv = _venv(root)
    python = str(venv / "bin" / "python") if venv else "python3"
    env = _sandbox_env(root, venv)
    env["PYTHONPATH"] = str(root)
    if (root / "alembic.ini").is_file():
        argv = [python, "-m", "alembic", "upgrade", "head"]
    elif (root / "scripts" / "init_db.py").is_file():
        argv = [python, "scripts/init_db.py"]
    elif (root / "app" / "db.py").is_file():
        argv = [python, "-c", "from app.db import init_db; init_db(); print('init_db done')"]
    else:
        raise ValueError("لم أجد alembic.ini أو scripts/init_db.py أو app/db.py.")
    code, output = _exec(argv, root, env, 180)
    _write_json(
        _state_dir(root) / "last_migration.json",
        {"exit": code, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "argv": argv, "output": output[-2000:]},
    )
    return f"migrations={'PASSED' if code == 0 else 'FAILED'} exit={code}\n{output.strip() or '(بدون مخرجات)'}"


def register_fino_accounting_tools(agent) -> None:
    """Attach FINO Accounting sandbox tools; never connect to the production FINO database."""
    agent.tool_plain(
        name="install_fino_accounting_toolkit",
        description=(
            "ثبّت محرك FINO Accounting (حزمة bixo_accounting الداخلية) المُختبر داخل المشروع (Decimal، قيود متوازنة، ضريبة، "
            "تكلفة FIFO/متوسط، ميزان مراجعة) مع اختباراتها الذاتية."
        ),
        timeout=45,
    )(install_fino_accounting_toolkit)
    agent.tool_plain(
        name="run_fino_accounting_audit",
        description="دقّق دفتر SQLite: كل قيد متوازن، الإجماليات متساوية، ولا سطور يتيمة. أعِد PASSED/FAILED.",
        timeout=70,
    )(run_fino_accounting_audit)
    agent.tool_plain(
        name="provision_fino_project_database",
        description=(
            "أنشئ قاعدة بيانات المشروع: sqlite محلي أو postgres محلي باسم bixo_proj_<المشروع>. "
            "لا يحذف قواعد ولا ينشئ مستخدمين."
        ),
        timeout=60,
    )(provision_fino_project_database)
    agent.tool_plain(
        name="backup_fino_project_database",
        description="انسخ قاعدة SQLite إلى .bixo/backups بنسخة موقّتة قبل أي تعديل خطير.",
        timeout=45,
    )(backup_fino_project_database)
    agent.tool_plain(
        name="run_fino_project_migrations",
        description="شغّل ترحيلات المشروع: alembic upgrade head أو scripts/init_db.py أو init_db من app.db.",
        timeout=190,
    )(run_fino_project_migrations)
