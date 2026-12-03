"""Audit a SQLite ledger: every journal entry must balance, totals must agree.

Usage: python -m bixo_accounting.audit path/to/app.db [--table-prefix ""]
Exit code 0 when all invariants hold, 1 otherwise.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from decimal import Decimal


def _table(connection: sqlite3.Connection, name: str) -> bool:
    row = connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def audit(path: str) -> list:
    problems = []
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        if not (_table(connection, "journal_entries") and _table(connection, "journal_lines")):
            return ["missing journal_entries or journal_lines table"]
        rows = connection.execute(
            "SELECT entry_id, SUM(debit) AS debit, SUM(credit) AS credit "
            "FROM journal_lines GROUP BY entry_id"
        ).fetchall()
        entry_count = connection.execute("SELECT COUNT(*) AS n FROM journal_entries").fetchone()["n"]
        if not rows and entry_count:
            problems.append(f"{entry_count} journal entr(ies) have no lines")
        for row in rows:
            debit = Decimal(str(row["debit"] or 0))
            credit = Decimal(str(row["credit"] or 0))
            if debit != credit:
                problems.append(f"entry {row['entry_id']} unbalanced: debit={debit} credit={credit}")
        totals = connection.execute(
            "SELECT SUM(debit) AS debit, SUM(credit) AS credit FROM journal_lines"
        ).fetchone()
        debit = Decimal(str(totals["debit"] or 0))
        credit = Decimal(str(totals["credit"] or 0))
        if debit != credit:
            problems.append(f"ledger totals differ: debit={debit} credit={credit}")
        orphans = connection.execute(
            "SELECT COUNT(*) AS n FROM journal_lines l "
            "LEFT JOIN journal_entries e ON e.id = l.entry_id WHERE e.id IS NULL"
        ).fetchone()["n"]
        if orphans:
            problems.append(f"{orphans} journal line(s) reference a missing entry")
    finally:
        connection.close()
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Audit a SQLite double-entry ledger")
    parser.add_argument("database")
    args = parser.parse_args(argv)
    problems = audit(args.database)
    if problems:
        for problem in problems:
            print(f"FAIL {problem}")
        return 1
    print("PASS ledger balances and has no orphan lines (an empty ledger is valid)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
