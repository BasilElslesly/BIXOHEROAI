import pytest

from app import device_filesystem as fs


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "workspace" / "src").mkdir(parents=True)
    monkeypatch.setattr(fs, "HOME", home.resolve())
    monkeypatch.setattr(fs, "ALLOWED_ROOTS", {"workspace"})
    (home / "workspace" / "src" / "main.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
    return home


def test_list_and_read_with_pagination(sandbox):
    listing = fs.list_device_directory(str(sandbox / "workspace" / "src"), limit=1)
    assert "main.py" in listing
    content = fs.read_device_file(str(sandbox / "workspace" / "src" / "main.py"), offset=1, length=1)
    assert "return 'world'" in content


def test_search_names_and_content(sandbox):
    assert "main.py" in fs.search_device_files("main", str(sandbox / "workspace"), mode="name")
    assert "return 'world'" in fs.search_device_files("world", str(sandbox / "workspace"), mode="content")


def test_rejects_paths_outside_scope_and_secret_files(sandbox):
    with pytest.raises(ValueError):
        fs.read_device_file("/etc/passwd")
    secret = sandbox / "workspace" / ".env"
    secret.write_text("SECRET=1", encoding="utf-8")
    with pytest.raises(ValueError):
        fs.read_device_file(str(secret))


def test_copy_and_move_never_overwrite(sandbox):
    src = sandbox / "workspace" / "src" / "main.py"
    copied = sandbox / "workspace" / "src" / "copy.py"
    assert "نسخ" in fs.copy_device_item(str(src), str(copied))
    with pytest.raises(FileExistsError):
        fs.copy_device_item(str(src), str(copied))
    moved = sandbox / "workspace" / "src" / "renamed.py"
    assert "نقل" in fs.move_device_item(str(copied), str(moved))
    assert not copied.exists() and moved.exists()


def test_rejects_copying_tree_with_excluded_directories(sandbox):
    src = sandbox / "workspace" / "src"
    (src / ".git").mkdir()
    with pytest.raises(ValueError):
        fs.copy_device_item(str(src), str(sandbox / "workspace" / "copied"))
