"""Tests for FINO Accounting sandbox tools."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app import fino_accounting as pa
from app import project_workspace as pw


@pytest.fixture()
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setattr(pw, "PROJECTS_ROOT", root)
    monkeypatch.setattr(pw, "AUDIT_FILE", tmp_path / "audit" / "projects.jsonl")
    return root


def _ledger(root: Path, balanced: bool) -> Path:
    db = root / "data" / "app.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db)
    connection.executescript(
        "CREATE TABLE journal_entries (id INTEGER PRIMARY KEY, entry_date TEXT, memo TEXT);"
        "CREATE TABLE journal_lines (id INTEGER PRIMARY KEY, entry_id INTEGER, account_code TEXT,"
        " debit TEXT, credit TEXT);"
    )
    connection.execute("INSERT INTO journal_entries (id, entry_date, memo) VALUES (1, '2026-11-20', 'sale')")
    connection.execute(
        "INSERT INTO journal_lines (entry_id, account_code, debit, credit) VALUES (1, '1000', '100', '0')"
    )
    connection.execute(
        "INSERT INTO journal_lines (entry_id, account_code, debit, credit) VALUES"
        f" (1, '4000', '0', '{'100' if balanced else '90'}')"
    )
    connection.commit()
    connection.close()
    return db


def test_accounting_template_ships_toolkit_and_tests(sandbox: Path) -> None:
    pw.create_project("acc-demo", "accounting-service")
    pa.install_fino_accounting_toolkit("acc-demo")
    assert (sandbox / "acc-demo" / "bixo_accounting" / "__init__.py").is_file()
    assert (sandbox / "acc-demo" / "tests" / "test_bixo_accounting.py").is_file()
    assert pw.run_project_tests("acc-demo").startswith("tests=PASSED")


def test_install_toolkit_into_plain_project(sandbox: Path) -> None:
    pw.create_project("plain", "blank")
    message = pa.install_fino_accounting_toolkit("plain")
    assert "bixo_accounting" in message
    assert (sandbox / "plain" / "bixo_accounting" / "journal.py").is_file()


def test_audit_passes_balanced_ledger(sandbox: Path) -> None:
    pw.create_project("acc-demo", "accounting-service")
    pa.install_fino_accounting_toolkit("acc-demo")
    _ledger(sandbox / "acc-demo", balanced=True)
    result = pa.run_fino_accounting_audit("acc-demo")
    assert result.startswith("audit=PASSED"), result


def test_audit_fails_unbalanced_ledger(sandbox: Path) -> None:
    pw.create_project("acc-demo", "accounting-service")
    pa.install_fino_accounting_toolkit("acc-demo")
    _ledger(sandbox / "acc-demo", balanced=False)
    result = pa.run_fino_accounting_audit("acc-demo")
    assert result.startswith("audit=FAILED")
    assert "unbalanced" in result


def test_provision_sqlite_and_backup(sandbox: Path) -> None:
    pw.create_project("acc-demo", "accounting-service")
    assert "sqlite ready" in pa.provision_fino_project_database("acc-demo")
    assert "backup=" in pa.backup_fino_project_database("acc-demo")


def test_migrations_initialise_schema(sandbox: Path) -> None:
    pw.create_project("acc-demo", "accounting-service")
    result = pa.run_fino_project_migrations("acc-demo")
    assert result.startswith("migrations=PASSED"), result
    db = sandbox / "acc-demo" / "data" / "app.db"
    connection = sqlite3.connect(db)
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    connection.close()
    assert {"accounts", "journal_entries", "journal_lines"} <= tables
