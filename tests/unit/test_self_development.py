import subprocess

import pytest
from app import self_development


def test_workspace_path_allows_project_source():
    path = self_development._validate_relative_path(
        "core/agent-orchestrator/app/main.py"
    )
    assert path.name == "main.py"


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.production",
        "backups/old.py",
        "data/customers.json",
        ".git/config",
        "../outside.py",
        "/etc/passwd",
        "credentials/token.json",
        "private/customer.csv",
    ],
)
def test_workspace_path_rejects_protected_targets(path):
    with pytest.raises(ValueError):
        self_development._validate_relative_path(path)


def test_workspace_path_rejects_symlink_escape(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    (workspace / "linked").symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(self_development, "WORKSPACE", workspace.resolve())

    with pytest.raises(ValueError):
        self_development._validate_relative_path("linked/outside.py")


def test_patch_parser_accepts_non_deleting_source_patch():
    patch = (
        "--- a/core/agent-orchestrator/app/example.py\n"
        "+++ b/core/agent-orchestrator/app/example.py\n"
        "@@ -1 +1 @@\n"
        "-old = 1\n"
        "+new = 2\n"
    )
    assert self_development._patch_paths(patch) == [
        "core/agent-orchestrator/app/example.py"
    ]


def test_apply_patch_creates_source_file_inside_workspace(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    monkeypatch.setattr(self_development, "WORKSPACE", tmp_path.resolve())
    patch = (
        "diff --git a/src/generated.py b/src/generated.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/src/generated.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+value = 42\n"
        "+print(value)\n"
    )

    result = self_development.apply_bixo_patch(patch)

    assert "تم تطبيق التعديل" in result
    assert (tmp_path / "src/generated.py").read_text() == "value = 42\nprint(value)\n"


def test_patch_parser_rejects_file_deletion():
    patch = (
        "--- a/core/agent-orchestrator/app/example.py\n"
        "+++ /dev/null\n"
        "@@ -1 +0,0 @@\n"
        "-old = 1\n"
    )
    with pytest.raises(ValueError, match="حذف الملفات"):
        self_development._patch_paths(patch)


def test_patch_parser_rejects_secret_file():
    patch = "--- a/.env\n+++ b/.env\n@@ -1 +1 @@\n-SECRET=old\n+SECRET=new\n"
    with pytest.raises(ValueError):
        self_development._patch_paths(patch)


def test_arabic_programming_requests_route_to_coding():
    from app.agents import classify_domain

    assert classify_domain("عايز أعمل برنامج لإدارة المخزون") == "coding"
    assert classify_domain("طور التطبيق وأصلح الخطأ") == "coding"


def test_english_build_requests_route_to_coding():
    from app.agents import classify_domain

    assert classify_domain("Build a web app for inventory") == "coding"


def test_workspace_path_rejects_self_development_control_plane():
    for path in (
        "core/agent-orchestrator/app/self_development.py",
        "core/agent-orchestrator/app/coding_agent.py",
        "apps/programming/mcp_server.py",
        "AGENTS.md",
        ".opencode/agents/bixo.md",
    ):
        with pytest.raises(ValueError):
            self_development._validate_relative_path(path)


def test_patch_backup_and_rollback_restore_original_content(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    monkeypatch.setattr(self_development, "WORKSPACE", tmp_path.resolve())
    monkeypatch.setattr(
        self_development, "BACKUP_ROOT", tmp_path / "backups" / "code"
    )
    monkeypatch.setattr(
        self_development, "LAST_MANIFEST", tmp_path / "backups" / "code" / "last_patch_manifest.json"
    )
    target = tmp_path / "src" / "editable.py"
    target.parent.mkdir(parents=True)
    target.write_text("value = 1\n")

    patch = (
        "--- a/src/editable.py\n+++ b/src/editable.py\n"
        "@@ -1 +1 @@\n-value = 1\n+value = 2\n"
    )
    applied = self_development.apply_bixo_patch(patch)
    assert "نسخة احتياطية" in applied
    assert target.read_text() == "value = 2\n"

    rollback = self_development.rollback_bixo_last_patch()
    assert "restored=['src/editable.py']" in rollback
    assert target.read_text() == "value = 1\n"
    # Manifest is consumed: a second rollback is a no-op.
    assert "لا يوجد تعديل سابق" in self_development.rollback_bixo_last_patch()


def test_rollback_removes_newly_created_files(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    monkeypatch.setattr(self_development, "WORKSPACE", tmp_path.resolve())
    monkeypatch.setattr(
        self_development, "BACKUP_ROOT", tmp_path / "backups" / "code"
    )
    monkeypatch.setattr(
        self_development, "LAST_MANIFEST", tmp_path / "backups" / "code" / "last_patch_manifest.json"
    )
    patch = (
        "--- /dev/null\n+++ b/src/new_file.py\n"
        "@@ -0,0 +1 @@\n+value = 3\n"
    )
    result = self_development.apply_bixo_patch(patch)
    assert (tmp_path / "src/new_file.py").exists()
    rollback = self_development.rollback_bixo_last_patch()
    assert "removed=['src/new_file.py']" in rollback
    assert not (tmp_path / "src/new_file.py").exists()
