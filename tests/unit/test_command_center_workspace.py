"""اختبارات مستكشف الملفات وDiff والسجلات: قراءة فقط، بلا اجتياز مسار أو أسرار."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[2]
for entry in (ROOT / "apps" / "assistant", ROOT / "core" / "agent-orchestrator"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import command_center as cc  # noqa: E402

OWNER = SimpleNamespace(role="owner")


def _sandbox(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / "server.pem").write_text("key", encoding="utf-8")
    monkeypatch.setattr(cc, "WORKSPACE_ROOT", tmp_path.resolve())
    return tmp_path


def test_workspace_listing_hides_secret_and_git_entries(tmp_path, monkeypatch):
    _sandbox(tmp_path, monkeypatch)
    import asyncio

    result = asyncio.run(cc.command_center_workspace(path="", account=OWNER))
    names = {entry["name"] for entry in result["entries"]}
    assert "src" in names
    assert ".env" not in names
    assert ".git" not in names
    assert "server.pem" not in names


def test_workspace_rejects_traversal_and_absolute_paths(tmp_path, monkeypatch):
    _sandbox(tmp_path, monkeypatch)
    for bad in ("../", "../etc/passwd", "/etc/passwd", "~/secrets", "src/../../outside"):
        with pytest.raises(HTTPException):
            cc._workspace_path(bad)


def test_workspace_blocks_secret_files_even_inside_repo(tmp_path, monkeypatch):
    _sandbox(tmp_path, monkeypatch)
    for bad in (".env", ".env.local", "server.pem", ".git/config"):
        with pytest.raises(HTTPException):
            cc._workspace_path(bad)


def test_file_returns_text_and_refuses_secrets(tmp_path, monkeypatch):
    _sandbox(tmp_path, monkeypatch)
    import asyncio

    result = asyncio.run(cc.command_center_file(path="src/app.py", account=OWNER))
    assert "print" in result["content"]
    with pytest.raises(HTTPException):
        asyncio.run(cc.command_center_file(path=".env", account=OWNER))


def test_diff_is_plain_git_output_without_a_shell(tmp_path, monkeypatch):
    _sandbox(tmp_path, monkeypatch)
    import asyncio
    import subprocess

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "src/app.py"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=tmp_path, check=True)
    (tmp_path / "src" / "app.py").write_text("print('changed')\n", encoding="utf-8")
    result = asyncio.run(cc.command_center_diff(path="src/app.py", account=OWNER))
    assert "+print('changed')" in result["diff"]
    with pytest.raises(HTTPException):
        asyncio.run(cc.command_center_diff(path="../etc", account=OWNER))


def test_logs_reject_injected_unit_name(monkeypatch):
    import asyncio

    monkeypatch.setattr(cc, "LOG_UNIT", "bixo; rm -rf /")
    with pytest.raises(HTTPException):
        asyncio.run(cc.command_center_logs(lines=50, account=OWNER))

def test_http_routes_are_owner_gated_and_serve_files(tmp_path, monkeypatch):
    _sandbox(tmp_path, monkeypatch)
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(cc.router)
    app.dependency_overrides[cc.require_owner] = lambda: OWNER
    client = TestClient(app)
    listing = client.get("/api/cc/workspace")
    assert listing.status_code == 200 and any(e["name"] == "src" for e in listing.json()["entries"])
    assert client.get("/api/cc/file", params={"path": "src/app.py"}).status_code == 200
    assert client.get("/api/cc/file", params={"path": ".env"}).status_code == 403
    assert client.get("/api/cc/workspace", params={"path": "../"}).status_code in {400, 403}
