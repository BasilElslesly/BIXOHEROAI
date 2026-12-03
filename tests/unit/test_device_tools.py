import pytest
from app import device_tools


def test_list_workspace_files_returns_project_entries():
    result = device_tools.list_workspace_files("apps/assistant")
    assert "telegram_bot.py" in result
    assert not any(line.endswith("/.env") for line in result.splitlines())


def test_read_workspace_file_reads_project_document():
    result = device_tools.read_workspace_file("apps/assistant/README.md")
    assert "Private Telegram channel" in result


@pytest.mark.parametrize("path", [
    "../.config/bixoheroai/telegram.env",
    "/etc/passwd",
    ".env",
    "backups",
])
def test_workspace_access_rejects_paths_outside_or_sensitive(path):
    with pytest.raises((ValueError, PermissionError, FileNotFoundError)):
        device_tools._safe_path(path)


def test_device_check_uses_fixed_read_only_command():
    result = device_tools.run_device_check("system_resources")
    assert "Mem:" in result
    assert "exit_code=" in result


def test_guarded_terminal_allows_pwd_and_blocks_shell_or_destructive_commands():
    result = device_tools.run_bixo_terminal("pwd")
    assert "exit_code=0" in result
    assert "/home/basil/BIXOHEROAI" in result
    with pytest.raises(ValueError):
        device_tools.run_bixo_terminal("rm -rf .")
    with pytest.raises(ValueError):
        device_tools.run_bixo_terminal("git reset --hard")
    with pytest.raises(ValueError):
        device_tools.run_bixo_terminal("pwd && whoami")


def test_create_workspace_file_only_creates_new_files(monkeypatch, tmp_path):
    monkeypatch.setattr(device_tools, "WORKSPACE", tmp_path)
    created = device_tools.create_workspace_file("notes/new.txt", "BIXO test") if (tmp_path / "notes").mkdir() is None else ""
    assert "notes/new.txt" in created
    assert (tmp_path / "notes/new.txt").read_text() == "BIXO test"
    with pytest.raises(FileExistsError):
        device_tools.create_workspace_file("notes/new.txt", "overwrite")


def test_vscode_environment_passes_gui_session_without_api_secrets(monkeypatch):
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus")
    monkeypatch.setenv("BIXOHEROAI_OWNER_API_TOKEN", "must-not-leak")
    env = device_tools._vscode_environment()
    assert env["DISPLAY"] == ":0"
    assert env["WAYLAND_DISPLAY"] == "wayland-0"
    assert "BIXOHEROAI_OWNER_API_TOKEN" not in env
