import asyncio

import pytest

from app.media import base
from app import media_tools
from app.media import image as image_layer
from app.media import video as video_layer


@pytest.fixture(autouse=True)
def isolated_usage(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "USAGE_FILE", tmp_path / "usage.json")
    monkeypatch.setattr(base, "MEDIA_BASE", tmp_path)
    yield


def test_detect_formats():
    assert base.detect_image(b"\xff\xd8\xff\xe0rest") == (".jpg", "image/jpeg")
    assert base.detect_image(b"\x89PNG\r\n\x1a\nrest") == (".png", "image/png")
    assert base.detect_image(b"RIFFxxxxWEBPrest") == (".webp", "image/webp")
    assert base.detect_video(b"\x00\x00\x00\x18ftypisom") == (".mp4", "video/mp4")
    assert base.detect_audio(b"RIFFxxxxWAVErest") == (".wav", "audio/wav")
    with pytest.raises(base.MediaProviderError):
        base.detect_image(b"not-an-image")


def test_chain_falls_back_to_next_provider(monkeypatch):
    monkeypatch.setattr(base, "provider_chain", lambda capability: ["broken", "working"])
    calls: list[str] = []

    async def call(provider: str) -> str:
        calls.append(provider)
        if provider == "broken":
            raise base.MediaProviderError(provider, "down", retryable=True)
        return "asset"

    assert asyncio.run(base.run_chain("image", call)) == "asset"
    assert calls == ["broken", "working"]


def test_chain_reports_all_failures(monkeypatch):
    monkeypatch.setattr(base, "provider_chain", lambda capability: ["a", "b"])

    async def call(provider: str) -> str:
        raise base.MediaProviderError(provider, "quota", quota_exhausted=True)

    with pytest.raises(base.MediaCapabilityError) as excinfo:
        asyncio.run(base.run_chain("video", call))
    assert "a:" in str(excinfo.value) and "b:" in str(excinfo.value)


def test_daily_limit_zero_disables_provider(monkeypatch):
    monkeypatch.setattr(base, "provider_chain", lambda capability: ["blocked", "ok"])
    monkeypatch.setattr(base, "_limits", lambda: {"blocked": 0, "ok": 5})
    used: list[str] = []

    async def call(provider: str) -> str:
        used.append(provider)
        return provider

    assert asyncio.run(base.run_chain("image", call)) == "ok"
    assert used == ["ok"]


def test_image_dimensions_are_provider_safe():
    width, height = image_layer.dimensions("9:16", "1K")
    assert width % 16 == 0 and height % 16 == 0
    width, height = video_layer.dimensions("9:16", "720p")
    assert width % 32 == 0 and height % 32 == 0
    assert 256 <= min(width, height) and max(width, height) <= 1280


def test_incoming_media_is_stored_inside_scope(tmp_path, monkeypatch):
    root = tmp_path / "generated"
    monkeypatch.setattr(media_tools, "MEDIA_BASE", root)
    monkeypatch.setattr(media_tools, "MEDIA_ROOT", root)
    path = media_tools.save_incoming_media("diva:" + "a" * 32, b"\xff\xd8\xff", "note.jpg")
    assert path.parent == root / media_tools._scope_name("diva:" + "a" * 32)
    assert path.read_bytes() == b"\xff\xd8\xff"
    assert path.stat().st_mode & 0o077 == 0


def test_scope_input_rejects_outside_files(tmp_path, monkeypatch):
    root = tmp_path / "generated"
    monkeypatch.setattr(media_tools, "MEDIA_BASE", root)
    monkeypatch.setattr(media_tools, "MEDIA_ROOT", root)
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"\xff\xd8\xff")

    class Ctx:
        deps = media_tools.MediaToolContext(user_id="diva:" + "b" * 32)

    with pytest.raises(ValueError):
        media_tools._scope_input(Ctx(), str(outside), media_tools.ALLOWED_IMAGE_SUFFIXES, 1024)


def test_write_new_never_overwrites(tmp_path):
    target = tmp_path / "out.png"
    target.write_bytes(b"old")
    with pytest.raises(FileExistsError):
        media_tools._write_new(target, b"new")
    assert target.read_bytes() == b"old"
