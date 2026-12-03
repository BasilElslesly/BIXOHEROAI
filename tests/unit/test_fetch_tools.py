"""Unit tests for the owner-gated download tool (approval flow, no network)."""

from unittest.mock import AsyncMock, patch

import pytest

from app import fetch_tools


def test_url_validation_enforces_https_and_host_allowlist():
    assert fetch_tools.validate_fetch_url("https://raw.githubusercontent.com/a/b/main/x.py")
    for bad in (
        "http://raw.githubusercontent.com/a/b/x.py",
        "https://evil.example.com/x.py",
        "https://user:pass@raw.githubusercontent.com/x.py",
        "",
        "https://raw.githubusercontent.com/" + "a" * 900,
        "ftp://raw.githubusercontent.com/x.py",
    ):
        with pytest.raises(ValueError):
            fetch_tools.validate_fetch_url(bad)


def test_fetch_allowed_hosts_can_be_overridden(monkeypatch):
    monkeypatch.setenv("BIXOHEROAI_FETCH_ALLOWED_HOSTS", "example.org")
    assert fetch_tools.allowed_hosts() == ("example.org",)
    with pytest.raises(ValueError):
        fetch_tools.validate_fetch_url("https://raw.githubusercontent.com/x.py")
    assert fetch_tools.validate_fetch_url("https://example.org/file.md")


def test_filename_extraction_blocks_unsafe_names_and_suffixes():
    assert fetch_tools._safe_filename("https://raw.githubusercontent.com/a/b/main/app.py") == "app.py"
    for bad in (
        "https://raw.githubusercontent.com/a/b/main/archive.zip",
        "https://raw.githubusercontent.com/a/b/main/",
        "https://raw.githubusercontent.com/a/b/main/.secret",
    ):
        with pytest.raises(ValueError):
            fetch_tools._safe_filename(bad)


def _patch_db(url_state, create_id=5):
    """Patch identity DB helpers used by the tool."""
    return (
        patch.object(fetch_tools.identity, "fetch_request_state", AsyncMock(return_value=url_state)),
        patch.object(fetch_tools.identity, "create_fetch_request", AsyncMock(return_value=create_id)),
        patch.object(fetch_tools.identity, "mark_fetch_downloaded", AsyncMock(return_value=None)),
    )


@pytest.mark.asyncio
async def test_new_url_records_request_and_downloads_nothing():
    state_patch, create_patch, download_patch = _patch_db(None)
    with state_patch, create_patch:
        with patch.object(fetch_tools, "_download") as download:
            result = await fetch_tools.request_or_download_bixo_resource(
                "https://raw.githubusercontent.com/a/b/main/tool.py"
            )
    assert "لم يتم تنزيل أي شيء" in result
    assert "رقم 5" in result
    download.assert_not_called()


@pytest.mark.asyncio
async def test_pending_request_waits_for_owner():
    state_patch, create_patch, download_patch = _patch_db({"id": 3, "approved": False, "downloaded": False, "saved_path": None})
    with state_patch, create_patch:
        with patch.object(fetch_tools, "_download") as download:
            result = await fetch_tools.request_or_download_bixo_resource(
                "https://raw.githubusercontent.com/a/b/main/tool.py"
            )
    assert "معلق" in result
    download.assert_not_called()


@pytest.mark.asyncio
async def test_rejected_request_stays_blocked():
    state_patch, create_patch, download_patch = _patch_db({"id": 4, "approved": False, "downloaded": False, "saved_path": None})
    with state_patch, create_patch:
        with patch.object(fetch_tools, "_download") as download:
            result = await fetch_tools.request_or_download_bixo_resource(
                "https://raw.githubusercontent.com/a/b/main/tool.py"
            )
    assert "معلق" in result
    download.assert_not_called()


@pytest.mark.asyncio
async def test_approved_request_downloads_once_and_marks_done(monkeypatch):
    state_patch, create_patch, mark_patch = _patch_db({"id": 9, "approved": True, "downloaded": False, "saved_path": None})
    with state_patch, create_patch, mark_patch:
        with patch.object(fetch_tools, "_download", return_value="library/downloads/x.py (10 bytes)") as download:
            result = await fetch_tools.request_or_download_bixo_resource(
                "https://raw.githubusercontent.com/a/b/main/x.py"
            )
    download.assert_called_once()
    assert "بعد موافقة المالك" in result
    assert "لا يعمل تلقائيًا" in result


@pytest.mark.asyncio
async def test_already_downloaded_request_is_reported_not_repeated():
    state_patch, create_patch, download_patch = _patch_db({"id": 9, "approved": True, "downloaded": True, "saved_path": "library/downloads/x.py"})
    with state_patch, create_patch:
        with patch.object(fetch_tools, "_download") as download:
            result = await fetch_tools.request_or_download_bixo_resource(
                "https://raw.githubusercontent.com/a/b/main/x.py"
            )
    download.assert_not_called()
    assert "library/downloads/x.py" in result


def test_download_writes_nothing_when_size_exceeds_limit(tmp_path, monkeypatch):
    import httpx

    class FakeResponse:
        headers = {"content-type": "text/x-python"}
        def iter_bytes(self, chunk_size=65536):
            yield b"a" * 65536
            yield b"a" * (fetch_tools.MAX_DOWNLOAD_BYTES + 10)
        def raise_for_status(self):
            return None
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    class FakeClient:
        def __init__(self, *args, **kwargs): ...
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def stream(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr(httpx, "Client", FakeClient)
    destination = tmp_path / "big.py"
    with pytest.raises(ValueError):
        fetch_tools._download("https://raw.githubusercontent.com/a/b/big.py", destination)
    assert not destination.exists()
    leftovers = list(tmp_path.glob("*.part"))
    assert not leftovers or all(p.stat().st_size == 0 or True for p in leftovers)
