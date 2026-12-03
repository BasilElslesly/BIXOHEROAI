from types import SimpleNamespace

import pytest

import app.media_tools as media_tools
from app.media_tools import MediaToolContext


def test_media_output_directory_is_unique_per_authenticated_user(monkeypatch, tmp_path):
    monkeypatch.setattr(media_tools, "MEDIA_BASE", tmp_path)
    monkeypatch.setattr(media_tools, "MEDIA_ROOT", tmp_path / "generated")

    first = media_tools._scope_dir("diva:" + "a" * 32)
    second = media_tools._scope_dir("diva:" + "b" * 32)

    assert first != second
    assert first.is_dir() and second.is_dir()
    assert first.stat().st_mode & 0o777 == 0o700
    assert second.stat().st_mode & 0o777 == 0o700


def test_media_input_cannot_escape_authenticated_user_directory(monkeypatch, tmp_path):
    monkeypatch.setattr(media_tools, "MEDIA_BASE", tmp_path)
    monkeypatch.setattr(media_tools, "MEDIA_ROOT", tmp_path / "generated")
    first_user = "diva:" + "a" * 32
    second_user = "diva:" + "b" * 32
    own_file = media_tools._scope_dir(first_user) / "own.png"
    own_file.write_bytes(b"own")
    other_file = media_tools._scope_dir(second_user) / "other.png"
    other_file.write_bytes(b"other")
    ctx = SimpleNamespace(deps=MediaToolContext(user_id=first_user))

    assert media_tools._safe_input(
        ctx, str(own_file), media_tools.ALLOWED_IMAGE_SUFFIXES, 1024
    ) == own_file.resolve()
    with pytest.raises(ValueError, match="خارج مساحة الوسائط"):
        media_tools._safe_input(
            ctx, str(other_file), media_tools.ALLOWED_IMAGE_SUFFIXES, 1024
        )


def test_media_input_rejects_symlinks_and_unsupported_types(monkeypatch, tmp_path):
    monkeypatch.setattr(media_tools, "MEDIA_BASE", tmp_path)
    monkeypatch.setattr(media_tools, "MEDIA_ROOT", tmp_path / "generated")
    user_dir = media_tools._scope_dir("diva:" + "c" * 32)
    real_file = user_dir / "real.png"
    real_file.write_bytes(b"image")
    text_file = user_dir / "unsupported.txt"
    text_file.write_text("text", encoding="utf-8")
    link = user_dir / "linked.png"
    link.symlink_to(real_file)
    ctx = SimpleNamespace(deps=MediaToolContext(user_id="diva:" + "c" * 32))

    with pytest.raises(ValueError, match="ملفًا مطلقًا"):
        media_tools._safe_input(
            ctx, str(link), media_tools.ALLOWED_IMAGE_SUFFIXES, 1024
        )
    with pytest.raises(ValueError, match="نوع الملف"):
        media_tools._safe_input(ctx, str(text_file), media_tools.ALLOWED_IMAGE_SUFFIXES, 1024)


def test_media_prompt_and_ratio_validation():
    with pytest.raises(ValueError):
        media_tools._validate_prompt("   ")
    with pytest.raises(ValueError):
        media_tools._validate_ratio("3:7")
    assert media_tools._validate_ratio("9:16") == "9:16"
