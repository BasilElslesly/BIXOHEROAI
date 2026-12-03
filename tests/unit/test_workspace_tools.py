from pathlib import Path
import pytest

from app.workspace_tools import (
    WORKSPACE,
    list_workspace_files,
    read_workspace_file,
    search_workspace,
)


def test_read_workspace_file_reads_project_memory():
    text = read_workspace_file(".project/memory/AI_RULES.md")
    assert text.strip()


def test_search_workspace_finds_code_and_memory():
    result = search_workspace("BIXO", ".project/memory")
    assert "BIXO" in result


def test_list_workspace_files_hides_sensitive_directories():
    result = list_workspace_files(".", 200)
    assert ".git/" not in result
    assert "secrets/" not in result


@pytest.mark.parametrize("path", ["/etc/passwd", "../etc/passwd", ".env", "integrations/secrets/example.py"])
def test_read_workspace_file_rejects_sensitive_or_outside_paths(path):
    with pytest.raises(ValueError):
        read_workspace_file(path)


def test_search_rejects_escape_path():
    with pytest.raises(ValueError):
        search_workspace("secret", "../")


def test_read_rejects_symlink_escape(tmp_path):
    link = WORKSPACE / "workspace-test-link.py"
    try:
        link.symlink_to(Path("/etc/passwd"))
        with pytest.raises(ValueError):
            read_workspace_file("workspace-test-link.py")
    finally:
        link.unlink(missing_ok=True)
