"""Isolated project workspace so BIXO can build and verify real software.

BIXO gets create/read/write access to a dedicated ``projects/`` sandbox, can
install dependencies into a per-project virtual environment, and can run a
small allowlist of executables (python, pytest, pip, uv, node, npm, sqlite3).
Nothing here reaches application configuration, secrets, the BIXO source tree,
Git metadata, system services, or the owner's home directory: every command
runs with a sandbox ``HOME`` inside the project, resource limits, a timeout,
and is written to an append-only audit log.
"""
from __future__ import annotations

import fcntl
from http.client import HTTPConnection
import hashlib
import hmac
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path, PurePosixPath
from contextlib import ExitStack, contextmanager

WORKSPACE = Path("/home/basil/BIXOHEROAI")
PROJECTS_ROOT = Path(
    os.getenv("BIXOHEROAI_PROJECTS_ROOT", str(WORKSPACE / "projects"))
).resolve()
# data/ is mounted read-only in the orchestrator unit, so sandbox audits live under
# the writable projects root instead of the shared data directory.
AUDIT_FILE = PROJECTS_ROOT / ".audit" / "projects.jsonl"

PROJECT_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
PACKAGE_NAME = re.compile(r"^[a-z][a-z0-9_]{1,40}$")

MAX_WRITE_BYTES = 300_000
MAX_READ_BYTES = 300_000
MAX_OUTPUT_CHARS = 12_000
MAX_TIMEOUT = 600
DEFAULT_TIMEOUT = 120
MAX_PACKAGES = 12

ALLOWED_SUFFIXES = {
    ".py", ".pyi", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".json",
    ".jsonc", ".yaml", ".yml", ".toml", ".md", ".rst", ".txt", ".html",
    ".css", ".scss", ".sql", ".sh", ".ini", ".cfg", ".xml", ".csv", ".svg",
    ".gitignore", ".example",
}
ALLOWED_NAMES = {"Dockerfile", "Makefile", "Procfile", ".gitignore"}
BLOCKED_PARTS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".bixo", ".bixo_home", ".tmp", "secrets", "credentials",
    "private", "backups", ".ssh", ".gnupg", ".env",
}
BLOCKED_NAMES = {
    ".env", ".env.local", ".env.production", "auth.json", "credentials.json",
    "token.json", "id_rsa", "id_ed25519", "known_hosts", ".npmrc", ".pypirc",
}
BLOCKED_SUFFIXES = {".log", ".db", ".sqlite", ".sqlite3", ".pem", ".key", ".p12", ".pfx"}


def _blocked_file_name(name: str) -> bool:
    lowered = name.casefold()
    return (
        lowered in BLOCKED_NAMES
        or lowered.startswith(".env")
        or lowered.startswith("cookies")
        or Path(lowered).suffix in BLOCKED_SUFFIXES
    )
ALLOWED_BINARIES = {"python", "python3", "pytest", "pip", "uv", "node", "npm", "sqlite3"}
PIP_BLOCKED_FLAGS = (
    "--target", "--prefix", "--root", "--user", "--break-system-packages",
    "--index-url", "--extra-index-url", "--trusted-host", "--python",
)
NPM_SUBCOMMANDS = {"install", "ci", "test", "run", "ls", "list", "--version"}
UV_SUBCOMMANDS = {"pip", "venv", "sync", "lock", "run", "--version"}


# --------------------------------------------------------------------------- #
# templates
# --------------------------------------------------------------------------- #
_CONFTEST = '"""Pytest bootstrap: keep the project root importable without installs."""\n'

_PY_CLI_INIT = '"""__NAME__: small command line application."""\n\n__version__ = "0.1.0"\n'

_PY_CLI_MAIN = '''"""__NAME__ command line entry point."""

from __future__ import annotations

import argparse


def greet(name: str) -> str:
    """Return a greeting; replace this with the real behaviour."""
    return f"مرحبًا {name}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="__NAME__")
    parser.add_argument("name", nargs="?", default="BIXO")
    args = parser.parse_args(argv)
    print(greet(args.name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

_PY_CLI_TEST = '''from __PKG__.main import greet, main


def test_greet_contains_name() -> None:
    assert "BIXO" in greet("BIXO")


def test_main_runs(capsys) -> None:
    assert main(["test"]) == 0
    assert "test" in capsys.readouterr().out
'''

_PY_API_MAIN = '''"""__NAME__ HTTP service."""

from __future__ import annotations

from fastapi import FastAPI

app = FastAPI(title="__NAME__")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "__NAME__"}
'''

_PY_API_TEST = '''from fastapi.testclient import TestClient

from app.main import app


def test_health() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
'''


_NODE_PACKAGE = """{
  "name": "__NAME__",
  "version": "0.1.0",
  "private": true,
  "type": "module",
  "scripts": {
    "start": "node src/main.js",
    "test": "node --test"
  }
}
"""

_NODE_MAIN = """#!/usr/bin/env node
import { readFileSync } from "node:fs";

export function stats(text) {
  const words = text.trim() ? text.trim().split(/\\s+/u).length : 0;
  return { characters: text.length, words, lines: text.split("\\n").length };
}

if (process.argv[1] && import.meta.url === `file://${process.argv[1]}`) {
  const file = process.argv[2];
  if (!file) {
    console.error("usage: text-stats <file>");
    process.exit(2);
  }
  console.log(JSON.stringify(stats(readFileSync(file, "utf8")), null, 2));
}
"""

_NODE_TEST = """import test from "node:test";
import assert from "node:assert/strict";

import { stats } from "../src/main.js";

test("counts characters, words and lines", () => {
  assert.deepEqual(stats("hello world\\nsecond line"), {
    characters: 23,
    words: 4,
    lines: 2,
  });
});

test("handles empty input", () => {
  assert.deepEqual(stats(""), { characters: 0, words: 0, lines: 1 });
});
"""

_PYPROJECT = '''[project]
name = "__NAME__"
version = "0.1.0"
description = "Built by BIXO"
requires-python = ">=3.11"

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q"
'''


_SERVICE_DB = '''"""SQLite helpers for the project service."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(os.getenv("BIXO_DB_PATH", "data/app.db"))


@contextmanager
def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


def init_db() -> None:
    with connect() as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS items ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "title TEXT NOT NULL,"
            "done INTEGER NOT NULL DEFAULT 0)"
        )
'''
_SERVICE_MAIN = '''"""__NAME__ service: FastAPI + SQLite, ready for real endpoints."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.db import connect, init_db


class ItemIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ItemOut(ItemIn):
    id: int
    done: bool = False


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="__NAME__", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "__NAME__"}


@app.get("/items", response_model=list[ItemOut])
def list_items() -> list[ItemOut]:
    with connect() as connection:
        rows = connection.execute("SELECT id, title, done FROM items ORDER BY id").fetchall()
    return [ItemOut(id=row["id"], title=row["title"], done=bool(row["done"])) for row in rows]


@app.post("/items", response_model=ItemOut, status_code=201)
def create_item(item: ItemIn) -> ItemOut:
    with connect() as connection:
        cursor = connection.execute("INSERT INTO items (title) VALUES (?)", (item.title,))
        item_id = cursor.lastrowid
    return ItemOut(id=int(item_id), title=item.title, done=False)


@app.post("/items/{item_id}/done", response_model=ItemOut)
def complete_item(item_id: int) -> ItemOut:
    with connect() as connection:
        row = connection.execute("SELECT id, title, done FROM items WHERE id=?", (item_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="item not found")
        connection.execute("UPDATE items SET done=1 WHERE id=?", (item_id,))
    return ItemOut(id=row["id"], title=row["title"], done=True)
'''
_SERVICE_TEST = '''import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_health(client) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_create_and_complete(client) -> None:
    created = client.post("/items", json={"title": "first"})
    assert created.status_code == 201
    item_id = created.json()["id"]
    assert client.get("/items").json()[0]["title"] == "first"
    done = client.post(f"/items/{item_id}/done")
    assert done.status_code == 200
    assert done.json()["done"] is True


def test_missing_item_returns_404(client) -> None:
    assert client.post("/items/999/done").status_code == 404
'''

_AGENT_MAIN = '''"""__NAME__ agent service: HTTP surface around a pluggable agent loop."""

from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel, Field

from app.agent import run_agent

app = FastAPI(title="__NAME__")


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session: str = "default"


class ChatOut(BaseModel):
    reply: str
    provider: str


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "__NAME__"}


@app.post("/chat", response_model=ChatOut)
async def chat(payload: ChatIn) -> ChatOut:
    reply, provider = await run_agent(payload.message, payload.session)
    return ChatOut(reply=reply, provider=provider)
'''
_AGENT_CORE = '''"""Provider-agnostic agent loop.

Set OPENAI_BASE_URL + OPENAI_API_KEY + OPENAI_MODEL to use a real model;
without them the service answers deterministically so tests stay offline.
"""

from __future__ import annotations

import os

import httpx


async def run_agent(message: str, session: str = "default") -> tuple[str, str]:
    base_url = os.getenv("OPENAI_BASE_URL", "").rstrip("/")
    api_key = os.getenv("OPENAI_API_KEY", "")
    model = os.getenv("OPENAI_MODEL", "")
    if not (base_url and api_key and model):
        return f"[offline:{session}] {message}", "offline-echo"
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": "You are a helpful assistant."},
                    {"role": "user", "content": message},
                ],
            },
        )
        response.raise_for_status()
        data = response.json()
    return data["choices"][0]["message"]["content"], f"openai:{model}"
'''
_AGENT_TEST = '''from fastapi.testclient import TestClient

from app.main import app


def test_health() -> None:
    assert TestClient(app).get("/health").json()["status"] == "ok"


def test_chat_falls_back_offline(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    response = TestClient(app).post("/chat", json={"message": "hello"})
    assert response.status_code == 200
    body = response.json()
    assert "hello" in body["reply"]
    assert body["provider"] == "offline-echo"
'''
_ACC_DB = '''"""SQLite schema for the accounting service (double entry)."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(os.getenv("BIXO_DB_PATH", "data/app.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS journal_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_date TEXT NOT NULL,
    memo TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS journal_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id INTEGER NOT NULL REFERENCES journal_entries(id) ON DELETE CASCADE,
    account_code TEXT NOT NULL REFERENCES accounts(code),
    debit TEXT NOT NULL DEFAULT '0',
    credit TEXT NOT NULL DEFAULT '0'
);
"""


@contextmanager
def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


def init_db() -> None:
    with connect() as connection:
        connection.executescript(SCHEMA)
        connection.execute(
            "INSERT OR IGNORE INTO accounts (code, name, kind) VALUES (?,?,?)",
            ("1000", "النقدية", "asset"),
        )
        connection.execute(
            "INSERT OR IGNORE INTO accounts (code, name, kind) VALUES (?,?,?)",
            ("4000", "المبيعات", "revenue"),
        )
        connection.execute(
            "INSERT OR IGNORE INTO accounts (code, name, kind) VALUES (?,?,?)",
            ("2100", "ضريبة القيمة المضافة", "liability"),
        )
'''
_ACC_MAIN = r'''"""Accounting service: balanced journal entries and a trial balance."""

from __future__ import annotations

from contextlib import asynccontextmanager

from bixo_accounting import Entry, Line, UnbalancedEntry, trial_balance, validate_entry
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.db import connect, init_db


class AccountIn(BaseModel):
    code: str = Field(min_length=3, max_length=12)
    name: str = Field(min_length=1, max_length=120)
    kind: str = Field(pattern="^(asset|liability|equity|revenue|expense)$")


class AccountOut(AccountIn):
    id: int


class LineIn(BaseModel):
    account_code: str
    debit: str = "0"
    credit: str = "0"


class JournalIn(BaseModel):
    entry_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    memo: str = Field(min_length=1, max_length=300)
    lines: list[LineIn] = Field(min_length=2)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="__NAME__", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "__NAME__"}


@app.get("/accounts", response_model=list[AccountOut])
def list_accounts() -> list[AccountOut]:
    with connect() as connection:
        rows = connection.execute("SELECT id, code, name, kind FROM accounts ORDER BY code").fetchall()
    return [AccountOut(**dict(row)) for row in rows]


@app.post("/accounts", response_model=AccountOut, status_code=201)
def create_account(account: AccountIn) -> AccountOut:
    with connect() as connection:
        try:
            cursor = connection.execute(
                "INSERT INTO accounts (code, name, kind) VALUES (?,?,?)",
                (account.code, account.name, account.kind),
            )
        except Exception as exc:
            raise HTTPException(status_code=409, detail="كود الحساب مستخدم بالفعل") from exc
    return AccountOut(id=int(cursor.lastrowid), **account.model_dump())


@app.post("/journal", status_code=201)
def post_journal(payload: JournalIn) -> dict[str, object]:
    from datetime import date

    entry = Entry(
        date.fromisoformat(payload.entry_date),
        payload.memo,
        tuple(Line(line.account_code, line.debit, line.credit) for line in payload.lines),
    )
    try:
        validate_entry(entry)
    except UnbalancedEntry as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with connect() as connection:
        known = {row["code"] for row in connection.execute("SELECT code FROM accounts").fetchall()}
        missing = sorted({line.account for line in entry.lines} - known)
        if missing:
            raise HTTPException(status_code=422, detail=f"حساب غير موجود: {', '.join(missing)}")
        cursor = connection.execute(
            "INSERT INTO journal_entries (entry_date, memo) VALUES (?,?)",
            (payload.entry_date, payload.memo),
        )
        entry_id = int(cursor.lastrowid)
        for line in payload.lines:
            connection.execute(
                "INSERT INTO journal_lines (entry_id, account_code, debit, credit) VALUES (?,?,?,?)",
                (entry_id, line.account_code, line.debit, line.credit),
            )
    return {"id": entry_id, "lines": len(payload.lines)}


@app.get("/trial-balance")
def get_trial_balance() -> dict[str, object]:
    from datetime import date

    from bixo_accounting import Entry as EngineEntry
    from bixo_accounting import Line as EngineLine

    with connect() as connection:
        rows = connection.execute(
            "SELECT e.id AS entry_id, e.entry_date AS entry_date, e.memo AS memo, "
            "l.account_code AS account_code, l.debit AS debit, l.credit AS credit "
            "FROM journal_entries e JOIN journal_lines l ON l.entry_id = e.id "
            "ORDER BY e.id, l.id"
        ).fetchall()
    grouped: dict[int, dict] = {}
    for row in rows:
        bucket = grouped.setdefault(
            row["entry_id"],
            {"date": row["entry_date"], "memo": row["memo"], "lines": []},
        )
        bucket["lines"].append(EngineLine(row["account_code"], row["debit"], row["credit"]))
    entries = [
        EngineEntry(date.fromisoformat(item["date"]), item["memo"], tuple(item["lines"]))
        for item in grouped.values()
    ]
    return trial_balance(entries)
'''
_ACC_TEST = '''import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_health(client) -> None:
    assert client.get("/health").json()["status"] == "ok"


def test_seeded_accounts(client) -> None:
    codes = {account["code"] for account in client.get("/accounts").json()}
    assert {"1000", "4000", "2100"} <= codes


def test_balanced_entry_posts(client) -> None:
    response = client.post(
        "/journal",
        json={
            "entry_date": "2026-11-20",
            "memo": "بيع نقدي",
            "lines": [
                {"account_code": "1000", "debit": "115.00"},
                {"account_code": "4000", "credit": "100.00"},
                {"account_code": "2100", "credit": "15.00"},
            ],
        },
    )
    assert response.status_code == 201, response.text
    trial = client.get("/trial-balance").json()
    assert trial["__totals__"]["balanced"] is True


def test_unbalanced_entry_is_rejected(client) -> None:
    response = client.post(
        "/journal",
        json={
            "entry_date": "2026-11-20",
            "memo": "قيد خاطئ",
            "lines": [
                {"account_code": "1000", "debit": "100.00"},
                {"account_code": "4000", "credit": "90.00"},
            ],
        },
    )
    assert response.status_code == 422


def test_unknown_account_is_rejected(client) -> None:
    response = client.post(
        "/journal",
        json={
            "entry_date": "2026-11-20",
            "memo": "حساب مجهول",
            "lines": [
                {"account_code": "9999", "debit": "10.00"},
                {"account_code": "4000", "credit": "10.00"},
            ],
        },
    )
    assert response.status_code == 422
'''

_TEMPLATES: dict[str, dict[str, str]] = {
    "python-cli": {
        "README.md": "# __NAME__\n\nوصف قصير + كيفية التشغيل + معايير القبول.\n",
        "pyproject.toml": _PYPROJECT,
        "requirements.txt": "# أضف الاعتماديات هنا، سطر لكل حزمة\n",
        "conftest.py": _CONFTEST,
        "__PKG__/__init__.py": _PY_CLI_INIT,
        "__PKG__/main.py": _PY_CLI_MAIN,
        "tests/test_main.py": _PY_CLI_TEST,
    },
    "python-api": {
        "README.md": "# __NAME__\n\nخدمة HTTP. التشغيل: `python -m uvicorn app.main:app`.\n",
        "pyproject.toml": _PYPROJECT,
        "requirements.txt": "fastapi\nuvicorn\nhttpx\npytest\n",
        "conftest.py": _CONFTEST,
        "app/__init__.py": "",
        "app/main.py": _PY_API_MAIN,
        "tests/test_api.py": _PY_API_TEST,
    },
    "node-cli": {
        "README.md": "# __NAME__\n\nأداة Node.js. التشغيل: `npm start -- <file>` والاختبار: `npm test`.\n",
        "package.json": _NODE_PACKAGE,
        "src/main.js": _NODE_MAIN,
        "test/main.test.js": _NODE_TEST,
    },
    "python-service": {
        "README.md": "# __NAME__\n\nخدمة FastAPI + SQLite. التشغيل: `python -m uvicorn app.main:app --port 8100`.\n",
        "pyproject.toml": _PYPROJECT,
        "requirements.txt": "fastapi\nuvicorn\nhttpx\npytest\n",
        "conftest.py": _CONFTEST,
        "app/__init__.py": "",
        "app/db.py": _SERVICE_DB,
        "app/main.py": _SERVICE_MAIN,
        "tests/test_api.py": _SERVICE_TEST,
    },
    "agent-app": {
        "README.md": "# __NAME__\n\nخدمة وكيل: /chat + provider قابل للتبديل. اختبارات تعمل دون شبكة.\n",
        "pyproject.toml": _PYPROJECT,
        "requirements.txt": "fastapi\nuvicorn\nhttpx\npytest\n",
        "conftest.py": _CONFTEST,
        "app/__init__.py": "",
        "app/agent.py": _AGENT_CORE,
        "app/main.py": _AGENT_MAIN,
        "tests/test_api.py": _AGENT_TEST,
    },
    "accounting-service": {
        "README.md": "# __NAME__\n\nخدمة محاسبية (قيد مزدوج): /accounts و/journal و/trial-balance مع bixo_accounting.\n",
        "pyproject.toml": _PYPROJECT,
        "requirements.txt": "fastapi\nuvicorn\nhttpx\npytest\n",
        "conftest.py": _CONFTEST,
        "app/__init__.py": "",
        "app/db.py": _ACC_DB,
        "app/main.py": _ACC_MAIN,
        "tests/test_api.py": _ACC_TEST,
    },
    "blank": {
        "README.md": "# __NAME__\n\nوصف المشروع.\n",
        "conftest.py": _CONFTEST,
    },
}


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _audit(event: dict[str, object]) -> None:
    try:
        AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(AUDIT_FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **event}, ensure_ascii=False) + "\n")
    except OSError:
        # Auditing must never break the tool call itself.
        pass


def _project_dir(name: str) -> Path:
    value = name.strip().casefold()
    if not PROJECT_NAME.fullmatch(value):
        raise ValueError("اسم المشروع لازم يكون بأحرف لاتينية صغيرة وأرقام وشرطات (2..41).")
    path = (PROJECTS_ROOT / value).resolve()
    if path.parent != PROJECTS_ROOT:
        raise ValueError("مسار المشروع غير مسموح.")
    return path


def _existing_project(name: str) -> Path:
    path = _project_dir(name)
    if not path.is_dir():
        raise ValueError("المشروع غير موجود. أنشئه أولًا بأداة create_project.")
    return path


def _safe_rel(raw: str, *, require_suffix: bool = True) -> PurePosixPath:
    value = raw.strip().replace("\\", "/")
    candidate = PurePosixPath(value)
    if not value or candidate.is_absolute() or any(part in {"", ".", ".."} for part in candidate.parts):
        raise ValueError("المسار لازم يكون نسبيًا داخل المشروع وبدون ‎..‎.")
    if any(part.casefold() in BLOCKED_PARTS for part in candidate.parts):
        raise ValueError("المسار يحتوي مجلدًا مستبعدًا (بيئة افتراضية، أسرار، أو مخرجات).")
    if _blocked_file_name(candidate.name):
        raise ValueError("ملفات الأسرار وملفات التشغيل/قواعد البيانات الحساسة ممنوعة داخل المشروع.")
    if require_suffix and candidate.suffix.casefold() not in ALLOWED_SUFFIXES and candidate.name not in ALLOWED_NAMES:
        raise ValueError("نوع الملف غير مسموح. استخدم ملفات الكود والتوثيق والإعداد الشائعة.")
    return candidate


def _resolve(project: Path, rel: str) -> Path:
    target = (project / _safe_rel(rel).as_posix()).resolve()
    if not target.is_relative_to(project):
        raise ValueError("المسار خرج خارج مساحة المشروع.")
    current = project
    for part in _safe_rel(rel).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("المسارات الرمزية ممنوعة.")
    return target


def _sandbox_env(project: Path, venv: Path | None = None) -> dict[str, str]:
    home = project / ".bixo_home"
    tmp = project / ".tmp"
    for directory in (home, tmp, home / "cache", home / "config", home / "data"):
        directory.mkdir(parents=True, exist_ok=True)
    path_parts = [str(venv / "bin")] if venv else []
    path_parts += ["/home/basil/.local/bin", "/usr/local/bin", "/usr/bin", "/bin"]
    return {
        "PATH": ":".join(path_parts),
        "HOME": str(home),
        "TMPDIR": str(tmp),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_CACHE_HOME": str(home / "cache"),
        "XDG_DATA_HOME": str(home / "data"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONUNBUFFERED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "UV_CACHE_DIR": str(home / "cache" / "uv"),
        "NPM_CONFIG_UPDATE_NOTIFIER": "false",
        "NO_COLOR": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }


def _limit_prefix(timeout: int, argv: list[str]) -> list[str]:
    prlimit = shutil.which("prlimit")
    if not prlimit:
        return []
    binary = Path(argv[0]).name if argv else ""
    limits = [f"--cpu={timeout + 15}", "--fsize=268435456"]
    if binary not in {"node", "npm", "npx"}:
        # RLIMIT_NPROC is per-UID and counts the whole desktop session, so it
        # breaks thread creation instead of isolating anything; only cap memory.
        limits.insert(0, "--as=3221225472")
    return [prlimit, *limits, "--"]


def _exec(argv: list[str], cwd: Path, env: dict[str, str], timeout: int, input_text: str | None = None) -> tuple[int, str]:
    """تنفيذ محلي عبر مزوّد التنفيذ الموحّد.

    التنفيذ يمرّ من `app.execution_backends` حتى يبقى هناك مكان واحد لتبديل
    مزوّد التنفيذ (محلي / SSH / Modal لاحقًا) بلا لمس الوكلاء.
    """
    from app.execution_backends import ExecutionRequest, get_registry

    backend = get_registry().get(None)
    result = backend.run(
        ExecutionRequest(
            argv=list(argv),
            cwd=cwd,
            env=dict(env) if env else None,
            timeout=timeout,
            input_text=input_text,
        )
    )
    return result.exit_code, result.output


def _clip(output: str) -> str:
    return output[-MAX_OUTPUT_CHARS:] if len(output) > MAX_OUTPUT_CHARS else output


def _venv(project: Path) -> Path | None:
    candidate = project / ".venv"
    return candidate if (candidate / "bin" / "python").exists() else None


def _validate_argv(argv: list[str], project: Path) -> list[str]:
    if not argv:
        raise ValueError("الأمر فارغ.")
    binary = Path(argv[0]).name
    if binary not in ALLOWED_BINARIES:
        raise ValueError(
            "الأمر غير مسموح. المسموح: " + ", ".join(sorted(ALLOWED_BINARIES)) + " فقط."
        )
    args = argv[1:]
    for arg in args:
        lowered = arg.casefold()
        if "://" in arg or lowered.startswith("git+"):
            raise ValueError("روابط الشبكة غير مسموحة داخل الأوامر؛ استخدم install_project_dependencies.")
    if binary in {"pip", "uv"}:
        for arg in args:
            if arg.split("=", 1)[0] in PIP_BLOCKED_FLAGS:
                raise ValueError("خيارات pip الممرِّرة للنظام أو لمصدر خارجي ممنوعة.")
    if binary == "pip" and (not args or args[0] not in {"install", "list", "freeze", "show", "--version"}):
        raise ValueError("pip مسموح لأوامر install/list/freeze/show فقط.")
    if binary == "uv" and (not args or args[0] not in UV_SUBCOMMANDS):
        raise ValueError("uv مسموح لأوامر pip/venv/sync/lock/run فقط.")
    if binary == "npm" and (not args or args[0] not in NPM_SUBCOMMANDS):
        raise ValueError("npm مسموح لأوامر install/ci/test/run/ls فقط.")
    if binary in {"python", "python3", "pytest", "node", "sqlite3"}:
        for arg in args:
            if not arg.startswith("-") and "/" in arg and Path(arg).is_absolute() and not Path(arg).resolve().is_relative_to(project):
                raise ValueError("لا يمكن تشغيل ملف خارج مساحة المشروع.")
    return [binary, *args]


# --------------------------------------------------------------------------- #
# tools
# --------------------------------------------------------------------------- #
def list_projects() -> str:
    """List sandbox projects with file counts and last modification time."""
    PROJECTS_ROOT.mkdir(parents=True, exist_ok=True)
    rows = []
    for entry in sorted(PROJECTS_ROOT.iterdir()):
        if not entry.is_dir() or entry.is_symlink() or entry.name.startswith("."):
            continue
        files = sum(1 for item in entry.rglob("*") if item.is_file() and not item.is_symlink())
        rows.append(f"{entry.name}: files={files} modified={time.strftime('%Y-%m-%d %H:%M', time.localtime(entry.stat().st_mtime))}")
    return "projects:\n" + ("\n".join(rows) if rows else "(لا مشاريع بعد)") if rows else "(لا مشاريع بعد)"


def create_project(name: str, template: str = "python-cli") -> str:
    """Create a new sandbox project from a template (python-cli, python-api, blank)."""
    project = _project_dir(name)
    if template not in _TEMPLATES:
        raise ValueError("القالب غير معروف. المتاح: " + ", ".join(sorted(_TEMPLATES)))
    if project.exists() and any(project.iterdir()):
        raise ValueError("المجلد موجود وغير فارغ؛ اختر اسمًا آخر أو عدّل الملفات مباشرة.")
    project.mkdir(parents=True, exist_ok=True)
    values = {"name": project.name, "pkg": project.name.replace("-", "_")}
    created = []
    for rel, content in _TEMPLATES[template].items():
        rendered = rel.replace("__PKG__", values["pkg"]).replace("__NAME__", values["name"])
        target = _resolve(project, rendered)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            content.replace("__NAME__", values["name"]).replace("__PKG__", values["pkg"]),
            encoding="utf-8",
        )
        created.append(str(target.relative_to(project)))
    # Accounting toolkit installation is an explicit FINO Accounting step.
    # Keeping project creation independent avoids a project_workspace/accounting cycle.
    _audit({"tool": "create_project", "project": project.name, "template": template})
    return (
        f"تم إنشاء المشروع {project} من القالب {template}.\n"
        + "الملفات: " + ", ".join(created)
        + "\nالخطوة التالية: اقرأ الملف قبل أي استبدال وخذ sha256 من read_project_file، ثم مرّره في expected_sha256 إلى أدوات التعديل/الكتابة؛ بعدها install_project_dependencies ثم run_project_tests. " 
        + ("لقالب المحاسبة: نفّذ install_fino_accounting_toolkit صراحةً قبل الاختبارات." if template == "accounting-service" else "")
    )


def list_project_files(project: str, path: str = ".", limit: int = 200) -> str:
    """List project files (paginated by a hard limit) excluding generated directories."""
    root = _existing_project(project)
    if not 1 <= limit <= 500:
        raise ValueError("limit بين 1 و500.")
    start = root if path.strip() in {"", "."} else _resolve(root, path)
    if not start.is_dir():
        raise ValueError("المسار المطلوب ليس مجلدًا داخل المشروع.")
    items = []
    for item in sorted(start.rglob("*")):
        if (
            item.is_symlink()
            or any(part.casefold() in BLOCKED_PARTS for part in item.relative_to(root).parts)
            or (item.is_file() and _blocked_file_name(item.name))
        ):
            continue
        kind = "DIR" if item.is_dir() else "FILE"
        size = item.stat().st_size if item.is_file() else 0
        items.append(f"[{kind}] {item.relative_to(root)} ({size} bytes)")
        if len(items) >= limit:
            break
    return f"root={root.name} returned={len(items)}\n" + ("\n".join(items) if items else "(المجلد فارغ)")


@contextmanager
def _project_file_lock(root: Path, target: Path):
    """Cooperative per-file lock shared by BIXO read/write tools."""
    lock_dir = root / STATE_DIR / "locks"
    lock_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    relative = target.relative_to(root).as_posix()
    lock_name = hashlib.sha256(relative.encode("utf-8")).hexdigest() + ".lock"
    fd = os.open(lock_dir / lock_name, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _assert_expected_file_state(target: Path, expected_sha256: str | None) -> None:
    """Compare-and-swap guard: existing files require the exact version just read."""
    expected = (expected_sha256 or "").strip().casefold()
    if target.exists():
        if not target.is_file():
            raise ValueError("المسار موجود لكنه ليس ملفًا عاديًا.")
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError(
                "الملف موجود؛ لازم تقرأه أولًا وتمرير sha256 المعروض في expected_sha256 لمنع الكتابة فوق تعديل أحدث."
            )
        actual = _sha256_bytes(target.read_bytes())
        if not hmac.compare_digest(actual, expected):
            raise ValueError(
                "رفضت الكتابة لأن الملف اتغير بعد آخر قراءة (stale file). اقرأ النسخة الحالية وادمج التغييرات ثم أعد المحاولة."
            )
    elif expected:
        raise ValueError("الملف غير موجود الآن رغم تمرير sha256 من قراءة سابقة؛ أعد فحص مسار المشروع.")


def _extract_patch_paths(root: Path, patch: str) -> list[Path]:
    """Return every touched path from a unified diff, validated inside the project."""
    found: dict[str, Path] = {}
    for line in patch.splitlines():
        if not (line.startswith("--- ") or line.startswith("+++ ")):
            continue
        raw = line[4:].split("\t", 1)[0].split(" ", 1)[0]
        if raw == "/dev/null":
            continue
        if raw.startswith(("a/", "b/")):
            raw = raw[2:]
        target = _resolve(root, raw)
        found[target.relative_to(root).as_posix()] = target
    if not found:
        raise ValueError("لم أتعرف على ملفات مستهدفة في unified diff.")
    return [found[key] for key in sorted(found)]


def read_project_file(project: str, path: str, offset: int = 0, limit: int = 400) -> str:
    """Read a text file and return its SHA-256 version for safe compare-and-swap writes."""
    root = _existing_project(project)
    if offset < 0 or not 1 <= limit <= 1000:
        raise ValueError("offset لازم يكون صفرًا أو أكثر، وlimit بين 1 و1000.")
    target = _resolve(root, path)
    if not target.is_file():
        raise ValueError("الملف غير موجود داخل المشروع.")
    with _project_file_lock(root, target):
        payload = target.read_bytes()
        if len(payload) > MAX_READ_BYTES:
            raise ValueError("الملف أكبر من حد القراءة الآمن؛ استخدم أدوات تحليل بدل قراءته كاملًا.")
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("الملف ليس نص UTF-8 صالحًا.") from exc
        lines = text.splitlines()
        digest = _sha256_bytes(payload)
    body = "\n".join(lines[offset:offset + limit])
    return f"file={target.relative_to(root)} total_lines={len(lines)} offset={offset} sha256={digest}\n{body}"


def write_project_file(project: str, path: str, content: str, expected_sha256: str = "") -> str:
    """Create a new file, or overwrite only the exact version previously read."""
    root = _existing_project(project)
    payload = content.encode("utf-8")
    if len(payload) > MAX_WRITE_BYTES:
        raise ValueError(f"المحتوى أكبر من الحد ({MAX_WRITE_BYTES} بايت). قسّم الملف.")
    target = _resolve(root, path)
    if target.is_dir():
        raise ValueError("المسار مجلد وليس ملفًا.")
    with _project_file_lock(root, target):
        _assert_expected_file_state(target, expected_sha256)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        digest = _sha256_bytes(payload)
    _audit({"tool": "write_project_file", "project": root.name, "path": str(target.relative_to(root)), "bytes": len(payload), "sha256": digest})
    return f"تم كتابة {target.relative_to(root)} ({len(payload)} بايت) داخل {root.name}. sha256={digest}"


def install_project_dependencies(project: str, packages: str = "") -> str:
    """Create the project virtualenv and install requirements.txt or explicit packages."""
    root = _existing_project(project)
    requested = [
        item.strip()
        for item in re.split(r"[\s,]+", packages)
        if item.strip()
    ]
    if len(requested) > MAX_PACKAGES:
        raise ValueError(f"عدد الحزم أكبر من {MAX_PACKAGES}؛ ثبّت دفعة أصغر.")
    for item in requested:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,._-]+\])?([<>=!~]=?[A-Za-z0-9.*]+)?", item):
            raise ValueError(f"اسم الحزمة غير صالح: {item}")
    requirements = root / "requirements.txt"
    package_json = root / "package.json"
    if not requested and not requirements.is_file():
        if package_json.is_file():
            env = _sandbox_env(root)
            code, output = _exec(["npm", "install", "--no-audit", "--no-fund"], root, env, 300)
            _audit({"tool": "npm_install", "project": root.name, "exit": code})
            return f"$ npm install\nexit={code}\n{_clip(output)}"
        raise ValueError("لا توجد requirements.txt ولا package.json ولا حزم محددة.")
    venv = root / ".venv"
    env = _sandbox_env(root, venv if _venv(root) else None)
    transcript: list[str] = []
    if not _venv(root):
        uv = shutil.which("uv", path=env["PATH"])
        create_argv = [uv, "venv", ".venv"] if uv else [sys.executable, "-m", "venv", ".venv"]
        code, output = _exec(create_argv, root, env, 180)
        transcript.append(f"$ {' '.join(create_argv)}\nexit={code}\n{_clip(output)}")
        if code != 0:
            return "\n\n".join(transcript)
        env = _sandbox_env(root, root / ".venv")
    uv = shutil.which("uv", path=env["PATH"])
    if uv:
        argv = [uv, "pip", "install", "--python", ".venv/bin/python"]
    else:
        argv = [".venv/bin/python", "-m", "pip", "install", "--disable-pip-version-check"]
    argv += requested if requested else ["-r", "requirements.txt"]
    code, output = _exec(argv, root, env, 300)
    if code == 0:
        # Every generated project must be verifiable, so the test runner belongs to
        # the project environment instead of being an implicit host assumption.
        pytest_probe = [".venv/bin/python", "-m", "pytest", "--version"]
        if _exec(pytest_probe, root, env, 30)[0] != 0:
            pytest_install = (
                [uv, "pip", "install", "--python", ".venv/bin/python", "pytest"]
                if uv
                else [".venv/bin/python", "-m", "pip", "install", "pytest"]
            )
            _exec(pytest_install, root, env, 180)
    transcript.append(f"$ {' '.join(argv)}\nexit={code}\n{_clip(output)}")
    _audit({"tool": "install_project_dependencies", "project": root.name, "packages": requested or ["requirements.txt"], "exit": code})
    return "\n\n".join(transcript)


def run_project_command(
    project: str,
    command: str,
    timeout: int = DEFAULT_TIMEOUT,
    backend: str = "",
    host: str = "",
) -> str:
    """Run one allowlisted command string inside the project sandbox (parsed, never a shell).

    `backend` يختار مزوّد التنفيذ من السجل الموحّد (local افتراضيًا).
    الوكلاء لا يتغيرون عند إضافة مزوّد جديد: المعطى اختياري دائمًا.
    """
    from app.execution_backends import ExecutionRequest, get_registry

    root = _existing_project(project)
    if not 5 <= timeout <= MAX_TIMEOUT:
        raise ValueError(f"timeout بين 5 و{MAX_TIMEOUT} ثانية.")
    argv = shlex.split(command)
    argv = _validate_argv(argv, root)
    env = _sandbox_env(root, _venv(root))
    selected = get_registry().get(backend or None)
    if selected.name != "local":
        result = selected.run(
            ExecutionRequest(
                argv=argv,
                cwd=None,
                env=None,
                timeout=min(timeout, MAX_TIMEOUT),
                host=host,
            )
        )
        _audit(
            {
                "tool": "run_project_command",
                "project": root.name,
                "argv": argv,
                "exit": result.exit_code,
                "backend": result.backend,
            }
        )
        return result.summary()
    code, output = _exec(argv, root, env, min(timeout, MAX_TIMEOUT))
    _audit({"tool": "run_project_command", "project": root.name, "argv": argv, "exit": code})
    return f"$ {' '.join(argv)}\nexit={code}\n{_clip(output) or '(بدون مخرجات)'}"


def run_project_tests(project: str, path: str = "tests", timeout: int = 180) -> str:
    """Run the project's pytest suite with its virtualenv when available."""
    root = _existing_project(project)
    if not 5 <= timeout <= MAX_TIMEOUT:
        raise ValueError(f"timeout بين 5 و{MAX_TIMEOUT} ثانية.")
    if (root / "package.json").is_file() and not (root / "tests").is_dir():
        env = _sandbox_env(root)
        code, output = _exec(["npm", "test"], root, env, timeout)
        _audit({"tool": "run_project_tests", "project": root.name, "runner": "npm", "exit": code})
        return f"tests={'PASSED' if code == 0 else 'FAILED'} exit={code}\n{_clip(output) or '(بدون مخرجات)'}"
    venv = _venv(root)
    if venv:
        probe = [str(venv / "bin" / "python"), "-m", "pytest", "--version"]
        if _exec(probe, root, _sandbox_env(root, venv), 30)[0] != 0:
            # pytest is the project's verifier; install it into the project venv
            # instead of failing the build on a missing test runner.
            uv = shutil.which("uv", path=_sandbox_env(root, venv)["PATH"])
            install = (
                [uv, "pip", "install", "--python", ".venv/bin/python", "pytest"]
                if uv
                else [".venv/bin/python", "-m", "pip", "install", "pytest"]
            )
            _exec(install, root, _sandbox_env(root, venv), 180)
        argv = [str(venv / "bin" / "python"), "-m", "pytest", "-q", path]
    else:
        probe = [sys.executable, "-m", "pytest", "--version"]
        if _exec(probe, root, _sandbox_env(root), 30)[0] == 0:
            argv = [sys.executable, "-m", "pytest", "-q", path]
        else:
            argv = ["python3", "-m", "pytest", "-q", path]
    env = _sandbox_env(root, venv)
    env["PYTHONPATH"] = str(root)
    code, output = _exec(argv, root, env, timeout)
    verdict = "PASSED" if code == 0 else "FAILED"
    _write_json(
        _state_dir(root) / "last_test.json",
        {"verdict": verdict, "exit": code, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "output": _clip(output)[-2000:]},
    )
    _audit({"tool": "run_project_tests", "project": root.name, "exit": code})
    return f"tests={verdict} exit={code}\n{_clip(output) or '(بدون مخرجات)'}"


def project_status(project: str) -> str:
    """Summarise a project: files, venv, dependencies file, and test entry points."""
    root = _existing_project(project)
    files = [
        str(item.relative_to(root))
        for item in sorted(root.rglob("*"))
        if item.is_file()
        and not item.is_symlink()
        and not any(part.casefold() in BLOCKED_PARTS for part in item.relative_to(root).parts)
        and not _blocked_file_name(item.name)
    ]
    venv = _venv(root)
    return (
        f"project={root.name}\nfiles={len(files)}\n"
        + "venv=" + ("ready" if venv else "missing") + "\n"
        + "requirements=" + ("present" if (root / "requirements.txt").is_file() else "absent") + "\n"
        + "tests_dir=" + ("present" if (root / "tests").is_dir() else "absent") + "\n"
        + "files:\n" + "\n".join(files[:120])
    )


STATE_DIR = ".bixo"
MAX_SERVICES = 3
PORT_MIN, PORT_MAX = 8100, 8199
GIT_SUBCOMMANDS = {"init", "status", "diff", "add", "commit", "log", "show", "ls-files", "rev-parse"}
GIT_BLOCKED = {"push", "pull", "fetch", "clone", "remote", "config", "submodule", "filter-branch"}
SERVICE_BINARIES = {"python", "python3", "node", "npm"}
MAX_NOTE_CHARS = 4000
MAX_STEPS = 60


# --------------------------------------------------------------------------- #
# planning, notes, resumption
# --------------------------------------------------------------------------- #
def _state_dir(root: Path) -> Path:
    path = root / STATE_DIR
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    path.chmod(0o600)


def _render_plan(plan: dict) -> str:
    steps = plan.get("steps") or []
    done = sum(1 for item in steps if item.get("status") == "done")
    lines = [f"goal={plan.get('goal') or '(لم يحدد بعد)'}", f"progress={done}/{len(steps)}"]
    for item in steps:
        mark = "x" if item.get("status") == "done" else " "
        lines.append(f"[{mark}] {item.get('id')}. {item.get('title')}")
    return "\n".join(lines)


def project_plan(project: str, goal: str = "", steps: str = "", complete: str = "") -> str:
    """Create or update the project plan; steps are newline-separated and ids are stable."""
    root = _existing_project(project)
    path = _state_dir(root) / "plan.json"
    plan = _read_json(path, {"goal": "", "steps": []})
    if goal.strip():
        plan["goal"] = goal.strip()[:600]
    existing = {item["title"].casefold(): item for item in plan["steps"]}
    for raw in steps.replace(";", "\n").splitlines():
        title = raw.strip().lstrip("-*0123456789. ").strip()
        if not title or title.casefold() in existing or len(plan["steps"]) >= MAX_STEPS:
            continue
        item = {"id": len(plan["steps"]) + 1, "title": title[:240], "status": "pending"}
        plan["steps"].append(item)
        existing[title.casefold()] = item
    needle = complete.strip().casefold()
    if needle:
        for item in plan["steps"]:
            if str(item["id"]) == needle or needle in item["title"].casefold():
                item["status"] = "done"
                break
    _write_json(path, plan)
    _audit({"tool": "project_plan", "project": root.name, "goal": bool(goal), "steps": len(plan["steps"])})
    return _render_plan(plan)


def project_note(project: str, note: str) -> str:
    """Append a decision/finding to the project's durable notes."""
    root = _existing_project(project)
    text = note.strip()
    if not text:
        raise ValueError("الملاحظة فارغة.")
    path = _state_dir(root) / "NOTES.md"
    entry = f"- {time.strftime('%Y-%m-%d %H:%M')} — {text[:MAX_NOTE_CHARS]}\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(entry)
    path.chmod(0o600)
    return f"تمت إضافة الملاحظة ({len(entry)} حرفًا) إلى {path.relative_to(root)}."


def project_resume(project: str) -> str:
    """Return plan, recent notes, file tree and last test result so a long build can resume."""
    root = _existing_project(project)
    plan = _render_plan(_read_json(_state_dir(root) / "plan.json", {"goal": "", "steps": []}))
    notes_path = _state_dir(root) / "NOTES.md"
    notes = notes_path.read_text(encoding="utf-8").splitlines()[-20:] if notes_path.is_file() else []
    last = _read_json(_state_dir(root) / "last_test.json", {})
    files = [
        str(item.relative_to(root))
        for item in sorted(root.rglob("*"))
        if item.is_file()
        and not item.is_symlink()
        and not any(part.casefold() in BLOCKED_PARTS for part in item.relative_to(root).parts)
        and not _blocked_file_name(item.name)
    ]
    return (
        f"project={root.name}\n\n=== الخطة ===\n{plan}\n\n"
        + "=== آخر الاختبارات ===\n"
        + (f"{last.get('verdict')} exit={last.get('exit')} at {last.get('at')}" if last else "(لم تُشغّل بعد)")
        + "\n\n=== ملاحظات ===\n"
        + ("\n".join(notes) if notes else "(لا ملاحظات)")
        + "\n\n=== الملفات ===\n"
        + "\n".join(files[:120])
    )


# --------------------------------------------------------------------------- #
# surgical file editing and search
# --------------------------------------------------------------------------- #
def edit_project_file(project: str, path: str, old: str, new: str, replace_all: bool = False, expected_sha256: str = "") -> str:
    """Replace an exact snippet only when the file still matches the version read."""
    root = _existing_project(project)
    target = _resolve(root, path)
    if not target.is_file():
        raise ValueError("الملف غير موجود؛ استخدم write_project_file لإنشائه.")
    with _project_file_lock(root, target):
        _assert_expected_file_state(target, expected_sha256)
        text = target.read_text(encoding="utf-8")
        if not old:
            raise ValueError("النص القديم فارغ.")
        hits = text.count(old)
        if hits == 0:
            raise ValueError("لم أجد النص القديم حرفيًا في الملف.")
        if hits > 1 and not replace_all:
            raise ValueError(f"النص يتكرر {hits} مرات؛ وسّعه ليكون فريدًا أو استخدم replace_all.")
        updated = text.replace(old, new) if replace_all else text.replace(old, new, 1)
        payload = updated.encode("utf-8")
        if len(payload) > MAX_WRITE_BYTES:
            raise ValueError("الناتج أكبر من الحد المسموح.")
        target.write_text(updated, encoding="utf-8")
        digest = _sha256_bytes(payload)
    _audit({"tool": "edit_project_file", "project": root.name, "path": str(target.relative_to(root)), "sha256": digest})
    return f"تم تعديل {target.relative_to(root)} ({hits} مطابقة، استُبدل {'الكل' if replace_all else 'واحد'}). sha256={digest}"


def append_project_file(project: str, path: str, content: str, expected_sha256: str = "") -> str:
    """Append text only when the existing file matches the version previously read."""
    root = _existing_project(project)
    target = _resolve(root, path)
    with _project_file_lock(root, target):
        _assert_expected_file_state(target, expected_sha256)
        current = target.read_text(encoding="utf-8") if target.is_file() else ""
        if len((current + content).encode("utf-8")) > MAX_WRITE_BYTES:
            raise ValueError("الناتج أكبر من الحد المسموح.")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(content)
        digest = _sha256_bytes(target.read_bytes())
    _audit({"tool": "append_project_file", "project": root.name, "path": str(target.relative_to(root)), "sha256": digest})
    return f"تم الإلحاق في {target.relative_to(root)} (+{len(content)} حرفًا). sha256={digest}"


def patch_project_file(project: str, patch: str, expected_files_json: str = "{}") -> str:
    """Apply unified diff only when each existing target matches a supplied SHA-256."""
    root = _existing_project(project)
    if not patch.strip() or len(patch.encode("utf-8")) > MAX_WRITE_BYTES:
        raise ValueError("التعديل فارغ أو أكبر من الحد.")
    if "GIT binary patch" in patch or "rename from " in patch or "rename to " in patch:
        raise ValueError("التعديلات الثنائية وإعادة التسمية ممنوعة؛ استخدم أدوات الملفات المخصصة.")
    try:
        expected_files = json.loads(expected_files_json or "{}")
    except json.JSONDecodeError as exc:
        raise ValueError("expected_files_json لازم يكون JSON صالحًا بمسارات الملفات وsha256.") from exc
    if not isinstance(expected_files, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in expected_files.items()):
        raise ValueError("expected_files_json لازم يكون كائنًا من path إلى sha256.")
    targets = _extract_patch_paths(root, patch)
    with ExitStack() as locks:
        for target in targets:
            locks.enter_context(_project_file_lock(root, target))
            rel = target.relative_to(root).as_posix()
            _assert_expected_file_state(target, expected_files.get(rel, ""))
        env = _sandbox_env(root)
        check_code, check_out = _exec(["git", "apply", "--check", "-p1", "-"], root, env, 30, input_text=patch)
        if check_code != 0:
            return f"لم يُطبَّق شيء؛ فشل التحقق:\n{_clip(check_out)}"
        code, output = _exec(["git", "apply", "-p1", "-"], root, env, 60, input_text=patch)
        _audit({"tool": "patch_project_file", "project": root.name, "exit": code, "files": [str(t.relative_to(root)) for t in targets]})
        if code != 0:
            return f"فشل التطبيق:\n{_clip(output)}"
    return "تم تطبيق التعديل داخل المشروع بعد التحقق من إصدارات الملفات."


def delete_project_file(project: str, path: str, expected_sha256: str = "") -> str:
    """Delete one file only when its current version matches the last read."""
    root = _existing_project(project)
    target = _resolve(root, path)
    if not target.is_file():
        raise ValueError("المسار ليس ملفًا داخل المشروع.")
    with _project_file_lock(root, target):
        _assert_expected_file_state(target, expected_sha256)
        target.unlink()
    _audit({"tool": "delete_project_file", "project": root.name, "path": str(target.relative_to(root))})
    return f"تم حذف {target.relative_to(root)} بعد مطابقة sha256 الذي قرأته."


def move_project_file(project: str, source: str, destination: str, expected_sha256: str = "") -> str:
    """Move a file only when its source still matches the last read; never overwrite."""
    root = _existing_project(project)
    src = _resolve(root, source)
    dst = _resolve(root, destination)
    if not src.is_file():
        raise ValueError("المصدر ليس ملفًا داخل المشروع.")
    if dst.exists():
        raise ValueError("الوجهة موجودة بالفعل.")
    with ExitStack() as locks:
        for target in sorted((src, dst), key=lambda item: item.relative_to(root).as_posix()):
            locks.enter_context(_project_file_lock(root, target))
        _assert_expected_file_state(src, expected_sha256)
        if dst.exists():
            raise ValueError("الوجهة أُنشئت أثناء العملية؛ لم يتم النقل.")
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
    _audit({"tool": "move_project_file", "project": root.name, "source": source, "destination": destination})
    return f"تم نقل {source} إلى {destination} بعد مطابقة إصدار المصدر."


def search_project(project: str, pattern: str, glob: str = "*.py", max_results: int = 50) -> str:
    """Regex-search project files (content), returning file:line matches."""
    root = _existing_project(project)
    if not pattern.strip() or not 1 <= max_results <= 200:
        raise ValueError("النمط فارغ أو max_results خارج 1..200.")
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"تعبير نمطي غير صالح: {exc.msg}") from exc
    hits: list[str] = []
    for item in sorted(root.rglob(glob or "*")):
        if item.is_symlink() or not item.is_file():
            continue
        rel = item.relative_to(root)
        if (
            any(part.casefold() in BLOCKED_PARTS for part in rel.parts)
            or _blocked_file_name(item.name)
            or item.suffix.casefold() not in ALLOWED_SUFFIXES
        ):
            continue
        if item.stat().st_size > MAX_READ_BYTES:
            continue
        try:
            lines = item.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for number, line in enumerate(lines, 1):
            if regex.search(line):
                hits.append(f"{rel}:{number}: {line.strip()[:200]}")
                if len(hits) >= max_results:
                    return f"matches={len(hits)} (محدود)\n" + "\n".join(hits)
    return f"matches={len(hits)}\n" + ("\n".join(hits) if hits else "لا نتائج.")


def list_project_tree(project: str, max_entries: int = 400) -> str:
    """Show the project tree with sizes, excluding generated directories."""
    root = _existing_project(project)
    if not 1 <= max_entries <= 1000:
        raise ValueError("max_entries بين 1 و1000.")
    rows = []
    for item in sorted(root.rglob("*")):
        rel = item.relative_to(root)
        if (
            item.is_symlink()
            or any(part.casefold() in BLOCKED_PARTS for part in rel.parts)
            or (item.is_file() and _blocked_file_name(item.name))
        ):
            continue
        if any(part.casefold() in BLOCKED_PARTS for part in rel.parts[:-1]):
            continue
        suffix = "/" if item.is_dir() else f" ({item.stat().st_size}B)"
        rows.append(f"{rel.as_posix()}{suffix}")
        if len(rows) >= max_entries:
            break
    return f"entries={len(rows)}\n" + "\n".join(rows)


# --------------------------------------------------------------------------- #
# sandbox git (rollback and review inside the project only)
# --------------------------------------------------------------------------- #
def git_project(project: str, args: str) -> str:
    """Run a safe read/commit git command inside the project (no remotes, no config)."""
    root = _existing_project(project)
    argv = shlex.split(args)
    if not argv or argv[0] not in GIT_SUBCOMMANDS or any(part in GIT_BLOCKED for part in argv):
        raise ValueError("أمر git غير مسموح. المسموح: " + ", ".join(sorted(GIT_SUBCOMMANDS)))
    if any("://" in part for part in argv):
        raise ValueError("عناوين Git خارجية ممنوعة.")
    env = _sandbox_env(root)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_AUTHOR_NAME"] = env["GIT_COMMITTER_NAME"] = "BIXO"
    env["GIT_AUTHOR_EMAIL"] = env["GIT_COMMITTER_EMAIL"] = "bixo@localhost"
    code, output = _exec(["git", *argv], root, env, 60)
    _audit({"tool": "git_project", "project": root.name, "args": argv, "exit": code})
    return f"$ git {' '.join(argv)}\nexit={code}\n{_clip(output) or '(بدون مخرجات)'}"


# --------------------------------------------------------------------------- #
# project services: run the built system, not just its tests
# --------------------------------------------------------------------------- #
def _services_path(root: Path) -> Path:
    return _state_dir(root) / "services.json"


def _services(root: Path) -> list[dict]:
    data = _read_json(_services_path(root), {"services": []})
    return data.get("services", [])


def _save_services(root: Path, services: list[dict]) -> None:
    _write_json(_services_path(root), {"services": services})


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _port_open(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.4)
        return probe.connect_ex((host, port)) == 0


def _free_port() -> int:
    for port in range(PORT_MIN, PORT_MAX + 1):
        if not _port_open(port):
            return port
    raise ValueError("لا يوجد منفذ شاغر في نطاق المشاريع.")


def start_project_service(project: str, command: str, name: str = "", port: int = 0) -> str:
    """Start a long-running project process on a loopback port in 8100-8199 with logs and a pidfile."""
    root = _existing_project(project)
    argv = _validate_argv(shlex.split(command), root)
    if Path(argv[0]).name not in SERVICE_BINARIES:
        raise ValueError("الخدمات تُشغَّل بـ python أو node أو npm فقط.")
    services = [item for item in _services(root) if _alive(int(item.get("pid", 0)))]
    if len(services) >= MAX_SERVICES:
        raise ValueError(f"الحد الأقصى {MAX_SERVICES} خدمات متزامنة؛ أوقف واحدة أولًا.")
    slug = (name or Path(argv[-1]).stem or "service").strip().casefold()
    slug = re.sub(r"[^a-z0-9_-]", "-", slug)[:40] or "service"
    if any(item["name"] == slug for item in services):
        raise ValueError("اسم الخدمة مستخدم بالفعل.")
    if port and not PORT_MIN <= port <= PORT_MAX:
        raise ValueError(f"المنفذ خارج النطاق {PORT_MIN}-{PORT_MAX}.")
    if "{port}" in argv:
        chosen = port or _free_port()
        argv = [str(chosen) if item == "{port}" else item for item in argv]
    else:
        if "--port" in argv:
            try:
                port = int(argv[argv.index("--port") + 1])
            except (IndexError, ValueError) as exc:
                raise ValueError("قيمة --port غير صالحة.") from exc
        chosen = port or _free_port()
    if not PORT_MIN <= chosen <= PORT_MAX:
        raise ValueError(f"المنفذ خارج النطاق {PORT_MIN}-{PORT_MAX}.")
    if _port_open(chosen):
        raise ValueError(f"المنفذ {chosen} مستخدم.")
    logs = _state_dir(root) / "logs"
    logs.mkdir(exist_ok=True, mode=0o700)
    log_path = logs / f"{slug}.log"
    env = _sandbox_env(root, _venv(root))
    env.update({"HOST": "127.0.0.1", "PORT": str(chosen), "BIXO_PORT": str(chosen), "PYTHONPATH": str(root)})
    with log_path.open("ab") as handle:
        process = subprocess.Popen(
            argv,
            cwd=str(root),
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    ready = False
    deadline = time.time() + 20
    while time.time() < deadline:
        if process.poll() is not None:
            break
        if _port_open(chosen):
            ready = True
            break
        time.sleep(0.4)
    record = {
        "name": slug,
        "pid": process.pid,
        "port": chosen,
        "command": argv,
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    services.append(record)
    _save_services(root, services)
    _audit({"tool": "start_project_service", **record, "ready": ready})
    tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-12:]
    state = "ready" if ready else ("exited" if not ready else "unknown")
    return (
        f"service={slug} pid={process.pid} port={chosen} state={state}\n"
        + f"url=http://127.0.0.1:{chosen}/\nlog={log_path.relative_to(root)}\n"
        + ("\n".join(tail) if tail else "(لا سجلات بعد)")
    )


def stop_project_service(project: str, name: str = "") -> str:
    """Stop one project service (or all of them when name is empty)."""
    root = _existing_project(project)
    services = _services(root)
    targets = [item for item in services if not name or item["name"] == name]
    if not targets:
        raise ValueError("لا توجد خدمة مطابقة.")
    lines = []
    for item in targets:
        pid = int(item.get("pid", 0))
        if pid and _alive(pid):
            try:
                os.killpg(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            deadline = time.time() + 5
            while time.time() < deadline and _alive(pid):
                time.sleep(0.2)
            if _alive(pid):
                try:
                    os.killpg(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        lines.append(f"stopped={item['name']} pid={pid}")
    remaining = [item for item in services if item not in targets]
    _save_services(root, remaining)
    _audit({"tool": "stop_project_service", "project": root.name, "stopped": [i["name"] for i in targets]})
    return "\n".join(lines)


def project_service_status(project: str) -> str:
    """Show declared services, whether they are alive, and their ports."""
    root = _existing_project(project)
    services = _services(root)
    if not services:
        return "لا خدمات مسجلة لهذا المشروع."
    lines = []
    for item in services:
        alive = _alive(int(item.get("pid", 0)))
        lines.append(
            f"{item['name']}: pid={item['pid']} port={item['port']} "
            f"alive={'yes' if alive else 'no'} url=http://127.0.0.1:{item['port']}/"
        )
    return "\n".join(lines)


def project_service_logs(project: str, name: str, lines: int = 40) -> str:
    """Read the tail of a project service log."""
    root = _existing_project(project)
    if not 1 <= lines <= 400:
        raise ValueError("lines بين 1 و400.")
    slug = re.sub(r"[^a-z0-9_-]", "-", name.strip().casefold())
    path = _state_dir(root) / "logs" / f"{slug}.log"
    if not path.is_file():
        raise ValueError("لا يوجد سجل بهذا الاسم.")
    return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])



def check_project_service(project: str, name: str = "", path: str = "/health") -> str:
    """HTTP-check a running project service on its loopback port."""
    root = _existing_project(project)
    services = _services(root)
    if name:
        services = [item for item in services if item["name"] == name]
    if not services:
        raise ValueError("لا خدمة مطابقة مسجلة.")
    target = services[0]
    if not _alive(int(target.get("pid", 0))):
        raise ValueError("الخدمة متوقفة؛ شغّلها أولًا.")
    route = path if path.startswith("/") else f"/{path}"
    if route.startswith("//") or "\r" in route or "\n" in route or "://" in route:
        raise ValueError("مسار health غير صالح؛ يُسمح بمسار محلي يبدأ بشرطة واحدة فقط.")
    port = int(target["port"])
    if not 1 <= port <= 65535:
        raise ValueError("منفذ الخدمة المسجل غير صالح.")
    url = f"http://127.0.0.1:{port}{route}"
    connection = HTTPConnection("127.0.0.1", port, timeout=8)
    try:
        connection.request("GET", route, headers={"Host": f"127.0.0.1:{port}", "User-Agent": "BIXO-Project-Health/1.0"})
        response = connection.getresponse()
        body = response.read(4000).decode("utf-8", errors="replace")
        status = response.status
    except OSError as exc:
        raise ValueError(f"فشل الاتصال بالخدمة: {type(exc).__name__}") from exc
    finally:
        connection.close()
    _audit({"tool": "check_project_service", "project": root.name, "url": url, "status": status})
    return f"GET {url} -> {status}\n{body[:2000]}"

def register_project_workspace_tools(agent) -> None:
    """Attach the isolated project building tools to BIXO's coding agent."""
    agent.tool_plain(
        name="list_projects",
        description="اعرض مشاريع BIXO المستقلة داخل projects/ مع عدد الملفات وتاريخ التعديل.",
        timeout=30,
    )(list_projects)
    agent.tool_plain(
        name="create_project",
        description=(
            "أنشئ مشروعًا جديدًا داخل projects/ من قالب python-cli أو python-api أو python-service أو agent-app أو node-cli أو blank، "
            "مع README وpyproject وtests جاهزة."
        ),
        timeout=30,
    )(create_project)
    agent.tool_plain(
        name="list_project_files",
        description="اعرض ملفات مشروع داخل projects/ باستثناء البيئات والمخازن المولّدة.",
        timeout=30,
    )(list_project_files)
    agent.tool_plain(
        name="read_project_file",
        description="اقرأ ملفًا نصيًا داخل مشروع؛ يعيد sha256 للإصدار المقروء. احتفظ به ومرره إلى expected_sha256 عند تعديل الملف.",
        timeout=30,
    )(read_project_file)
    agent.tool_plain(
        name="write_project_file",
        description="أنشئ ملفًا جديدًا، أو استبدل ملفًا موجودًا فقط بعد read_project_file وتمرير sha256 الحالي في expected_sha256؛ يرفض الكتابة فوق نسخة قديمة.",
        timeout=30,
    )(write_project_file)
    agent.tool_plain(
        name="install_project_dependencies",
        description=(
            "أنشئ بيئة افتراضية للمشروع وثبّت requirements.txt أو حزمًا محددة داخل المشروع. "
            "لا يثبت شيئًا في النظام ولا في مشروع BIXO."
        ),
        timeout=330,
    )(install_project_dependencies)
    agent.tool_plain(
        name="run_project_command",
        description=(
            "شغّل أمرًا محدودًا داخل مشروع: python أو pytest أو pip أو uv أو node أو npm أو sqlite3. "
            "بدون shell، مع مهلة وحدود موارد وسجل تدقيق؛ الشبكة متاحة فقط لاحتياجات مثل تثبيت الحزم. "
            "المعطى backend اختياري ويختار مزوّد التنفيذ من السجل الموحّد (local افتراضيًا)."
        ),
        timeout=MAX_TIMEOUT + 20,
    )(run_project_command)
    agent.tool_plain(
        name="run_project_tests",
        description="شغّل اختبارات المشروع: pytest لمشاريع بايثون أو npm test لمشاريع Node، وأعد PASSED أو FAILED مع المخرجات.",
        timeout=200,
    )(run_project_tests)
    agent.tool_plain(
        name="project_status",
        description="ملخص حالة مشروع: الملفات، البيئة الافتراضية، والاعتماديات والاختبارات.",
        timeout=30,
    )(project_status)
    agent.tool_plain(
        name="project_plan",
        description=(
            "خطة المشروع الدائمة: عيّن الهدف وأضف خطوات (سطر لكل خطوة) وعلّم خطوة كمنجزة. "
            "استخدمها قبل أي مشروع كبير ثم حدّثها بعد كل خطوة."
        ),
        timeout=30,
    )(project_plan)
    agent.tool_plain(
        name="project_note",
        description="أضف ملاحظة قرار/اكتشاف إلى سجل المشروع الدائم ليستعيدها العقل بعد انقطاع السياق.",
        timeout=30,
    )(project_note)
    agent.tool_plain(
        name="project_resume",
        description="استرجع الخطة والملاحظات وشجرة الملفات وآخر نتيجة اختبار لمتابعة عمل طويل من حيث توقف.",
        timeout=30,
    )(project_resume)
    agent.tool_plain(
        name="edit_project_file",
        description=(
            "عدّل جزءًا محددًا داخل ملف بعد read_project_file وتمرير sha256 الحالي في expected_sha256. "
            "يرفض إذا تغير الملف منذ القراءة أو كان النص غامضًا."
        ),
        timeout=30,
    )(edit_project_file)
    agent.tool_plain(
        name="append_project_file",
        description="ألحق نصًا في نهاية ملف؛ للملف الموجود مرر sha256 من آخر read_project_file في expected_sha256 وإلا يرفض التعديل.",
        timeout=30,
    )(append_project_file)
    agent.tool_plain(
        name="patch_project_file",
        description="طبّق unified diff داخل المشروع بعد dry-run، مع تمرير expected_files_json كـJSON يربط كل ملف موجود بـsha256 من آخر قراءة؛ الملفات الجديدة لا تحتاج hash.",
        timeout=60,
    )(patch_project_file)
    agent.tool_plain(
        name="delete_project_file",
        description="احذف ملفًا واحدًا بعد read_project_file وتمرير sha256 الحالي في expected_sha256 لمنع حذف نسخة تغيرت.",
        timeout=30,
    )(delete_project_file)
    agent.tool_plain(
        name="move_project_file",
        description="انقل ملفًا دون استبدال وجهة موجودة؛ مرر sha256 للمصدر من آخر read_project_file في expected_sha256.",
        timeout=30,
    )(move_project_file)
    agent.tool_plain(
        name="search_project",
        description="ابحث بتعبير نمطي في محتويات ملفات المشروع (glob اختياري) وأعد الملف والسطر.",
        timeout=45,
    )(search_project)
    agent.tool_plain(
        name="list_project_tree",
        description="اعرض شجرة المشروع الكاملة بأحجام الملفات لمراجعة الهيكل قبل التوسيع.",
        timeout=30,
    )(list_project_tree)
    agent.tool_plain(
        name="git_project",
        description=(
            "شغّل git داخل المشروع فقط: init/status/diff/add/commit/log/show/ls-files. "
            "لا remotes ولا push ولا clone؛ لعمل نقاط رجوع ومراجعة تغييرات."
        ),
        timeout=70,
    )(git_project)
    agent.tool_plain(
        name="start_project_service",
        description=(
            "شغّل المشروع كخدمة حقيقية على 127.0.0.1 بمنفذ من 8100-8199، مع سجل وpidfile "
            "والمهلة 20 ثانية للتحقق من جاهزية المنفذ. الحد 3 خدمات."
        ),
        timeout=45,
    )(start_project_service)
    agent.tool_plain(
        name="stop_project_service",
        description="أوقف خدمة مشروع بالاسم، أو كل الخدمات عندما يُترك الاسم فارغًا.",
        timeout=30,
    )(stop_project_service)
    agent.tool_plain(
        name="project_service_status",
        description="اعرض خدمات المشروع وحالتها ومنافذها وروابطها.",
        timeout=30,
    )(project_service_status)
    agent.tool_plain(
        name="check_project_service",
        description="تحقق فعليًا من خدمة مشروع عبر HTTP على 127.0.0.1 (افتراضيًا /health) وأعد الحالة والرد.",
        timeout=30,
    )(check_project_service)
    agent.tool_plain(
        name="project_service_logs",
        description="اقرأ آخر أسطر سجل خدمة المشروع لتشخيص أخطاء التشغيل.",
        timeout=30,
    )(project_service_logs)
