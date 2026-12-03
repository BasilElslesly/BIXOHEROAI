"""Tests for bounded computer-control tools (Phase 3 v1)."""
from __future__ import annotations

import asyncio

import pytest

from app.computer_control import (
    _extract_visible_text,
    _iter_desktop_entries,
    browse_page_readonly,
    launch_desktop_application,
    list_desktop_applications,
)
from app.graph import must_require_approval


def test_visible_text_extraction_skips_scripts_and_limits_length():
    html = "<html><body><p>مرحبا بالعالم</p><script>evil()</script><style>.x{}</style></body></html>"
    text = _extract_visible_text(html)
    assert "مرحبا بالعالم" in text
    assert "evil" not in text
    assert _extract_visible_text("") == ""


def test_browse_rejects_non_http_schemes():
    for bad in ("ftp://example.com", "file:///etc/passwd", "javascript:alert(1)", "", "  "):
        with pytest.raises(ValueError):
            asyncio.run(browse_page_readonly(bad))


def test_desktop_entry_inventory_reads_entries_and_skips_missing_exec(tmp_path, monkeypatch):
    apps = tmp_path / "apps"
    apps.mkdir()
    (apps / "editor.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Editor\nExec=editor %U\n"
    )
    (apps / "broken.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Broken\nNoExec=true\n"
    )
    monkeypatch.setattr("app.computer_control.SYSTEM_APPLICATION_DIRS", (apps,))
    entries = _iter_desktop_entries()
    ids = {e["id"] for e in entries}
    assert "editor" in ids
    # Entries without an Exec line are not launchable and stay out of the inventory.
    assert "broken" not in ids
    listing = list_desktop_applications()
    assert "Editor" in listing


def test_launch_rejects_invalid_or_unknown_entries(tmp_path, monkeypatch):
    apps = tmp_path / "apps"
    apps.mkdir()
    (apps / "editor.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Editor\nExec=editor\n"
    )
    monkeypatch.setattr("app.computer_control.SYSTEM_APPLICATION_DIRS", (apps,))
    for bad in ("../editor", ".hidden", "nonexistent-app"):
        with pytest.raises(ValueError):
            launch_desktop_application(bad)


def test_app_launch_wording_requires_owner_approval():
    assert must_require_approval("افتح تطبيق الحاسبة", "general")
    assert must_require_approval("شغّل البرنامج الخاص بالمبيعات", "general")
    assert must_require_approval("launch app calculator", "general")
    # Screenshot and inventory are read-only and stay ungated.
    assert not must_require_approval("خذ لقطة شاشة لسطح المكتب", "general")
    assert not must_require_approval("اعرض قائمة التطبيقات المثبتة", "general")
