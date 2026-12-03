"""Bounded computer-control tools for BIXO (Phase 3 v1).

Scope is deliberately small and owner-scoped:
- Read-only web browsing of public HTTPS pages via installed Playwright Chromium.
- Desktop screenshots via KDE Spectacle into the project's data/screenshots dir.
- Read-only inventory of installed desktop applications (.desktop entries).
- Application launching via `gio launch`, restricted to inventoried entries;
  messages requesting an app launch are also forced through the owner approval
  gate by graph.py's approval terms.

No arbitrary shell, no input injection (Wayland), no window killing, no
filesystem writes outside the screenshot directory, no secrets access.
"""
from __future__ import annotations

import asyncio
import subprocess
import time
from html.parser import HTMLParser
from pathlib import Path

WORKSPACE = Path("/home/basil/BIXOHEROAI").resolve()
SCREENSHOT_DIR = WORKSPACE / "data" / "screenshots"
MAX_TEXT_CHARS = 2000
MAX_URL_LEN = 2000
BROWSE_TIMEOUT_SECONDS = 30.0

SYSTEM_APPLICATION_DIRS = (
    Path("/home/basil/.local/share/applications"),
    Path("/usr/share/applications"),
    Path("/usr/local/share/applications"),
)


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag in {"script", "style", "noscript"}:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip_depth and data.strip():
            self.parts.append(data.strip())


def _extract_visible_text(html: str) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(html)
    except Exception:  # noqa: BLE001 - malformed HTML must not crash the tool
        return ""
    return " ".join(parser.parts)[:MAX_TEXT_CHARS]


async def browse_page_readonly(url: str) -> str:
    """Open a public HTTPS page headlessly and return title plus visible text.

    GET-only navigation; no form filling, clicks, downloads, cookies, or
    credential entry. This is the same trust level as web research tools.
    """
    url = (url or "").strip()
    if not url or len(url) > MAX_URL_LEN or not url.lower().startswith(("https://", "http://")):
        raise ValueError("مسموح فقط بعناوين http/https صريحة.")
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:  # pragma: no cover - environment guard
        raise RuntimeError("Playwright غير مثبت في بيئة المنسق.") from exc

    async def _browse() -> str:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                context = await browser.new_context(
                    viewport={"width": 1280, "height": 800},
                    locale="ar-EG",
                )
                page = await context.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=25_000)
                title = (await page.title() or "").strip()
                html = await page.content()
            finally:
                await browser.close()
        text = _extract_visible_text(html)
        return f"URL: {url}\nTITLE: {title}\n---\n{text}"

    try:
        return await asyncio.wait_for(_browse(), timeout=BROWSE_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        return f"انتهت مهلة فتح الصفحة ({int(BROWSE_TIMEOUT_SECONDS)} ثانية). لم تُقرأ الصفحة."
    except Exception as exc:  # noqa: BLE001 - report the failure honestly
        return f"تعذر فتح الصفحة ({type(exc).__name__}). لم تُقرأ الصفحة."


def _screenshot_path() -> Path:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    return SCREENSHOT_DIR / f"desktop-{time.strftime('%Y%m%d-%H%M%S')}.png"


def take_desktop_screenshot() -> str:
    """Capture the current desktop via KDE Spectacle (no UI interaction)."""
    target = _screenshot_path()
    safe_env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(WORKSPACE / "data"),
        "LANG": "C.UTF-8",
    }
    for key in ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "DISPLAY"):
        value = __import__("os").environ.get(key)
        if value:
            safe_env[key] = value
    try:
        result = subprocess.run(
            ["spectacle", "-n", "-b", "-o", str(target)],
            env=safe_env, capture_output=True, text=True, timeout=25, check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return f"تعذر التقاط لقطة الشاشة ({type(exc).__name__}). لم تُحفظ أي لقطة."
    if result.returncode != 0 or not target.is_file():
        detail = (result.stderr or result.stdout).strip()[-500:]
        return f"فشل التقاط لقطة الشاشة (exit={result.returncode}). {detail}"
    return f"تم حفظ لقطة سطح المكتب: {target}"


def _iter_desktop_entries() -> list[dict]:
    entries: dict[str, dict] = {}
    for base in SYSTEM_APPLICATION_DIRS:
        if not base.is_dir():
            continue
        for path in sorted(base.glob("*.desktop")):
            entry_id = path.stem
            if entry_id in entries:
                continue
            name = entry_id
            exec_line = ""
            terminal = False
            try:
                for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                    if line.startswith("Name=") and name == entry_id:
                        name = line[5:].strip()
                    elif line.startswith("Exec="):
                        exec_line = line[5:].strip()
                    elif line.startswith("Terminal="):
                        terminal = line[9:].strip().lower() == "true"
            except OSError:
                continue
            if exec_line:
                entries[entry_id] = {"id": entry_id, "name": name, "exec": exec_line, "terminal": terminal}
    return list(entries.values())


def list_desktop_applications(limit: int = 60) -> str:
    """List installed desktop applications (read-only inventory, no execution)."""
    entries = _iter_desktop_entries()
    if not entries:
        return "لم أجد ملفات .desktop قابلة للقراءة."
    shown = entries[: max(1, min(limit, 200))]
    lines = [f"{e['id']} | {e['name']}" for e in shown]
    if len(entries) > len(shown):
        lines.append(f"...و{len(entries) - len(shown)} أخرى (استخدم limit أكبر).")
    return f"التطبيقات المثبتة ({len(entries)}):\n" + "\n".join(lines)


def launch_desktop_application(entry_id: str) -> str:
    """Launch an installed application by its .desktop id via `gio launch`.

    Owner approval for app launching is enforced in graph.py's approval gate
    before this tool runs; the tool itself re-validates the entry id.
    """
    entry_id = (entry_id or "").strip()
    if "/" in entry_id or "\\" in entry_id or entry_id.startswith("."):
        raise ValueError("معرّف تطبيق غير صالح.")
    entries = {e["id"]: e for e in _iter_desktop_entries()}
    entry = entries.get(entry_id)
    if not entry:
        raise ValueError("التطبيق غير موجود في قائمة التطبيقات المثبتة. استخدم list_desktop_applications أولًا.")
    desktop_files = [base / f"{entry_id}.desktop" for base in SYSTEM_APPLICATION_DIRS]
    desktop_file = next((p for p in desktop_files if p.is_file()), None)
    if desktop_file is None:
        return "لم أجد ملف .desktop الفعلي للتطبيق؛ لم يبدأ التشغيل."
    try:
        result = subprocess.run(
            ["gio", "launch", str(desktop_file)],
            capture_output=True, text=True, timeout=15, check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return f"تعذر تشغيل التطبيق ({type(exc).__name__})."
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()[-300:]
        return f"فشل تشغيل التطبيق (exit={result.returncode}). {detail}"
    return f"بدأ تشغيل التطبيق: {entry['name']} ({entry_id}). النتيجة المعلنة من gio: نجاح الإطلاق فقط، وليس تأكيد عمل التطبيق."


def register_computer_control_tools(agent) -> None:
    """Attach bounded computer-control tools to owner assistant agents.

    NIRO and other read-only specialists must never receive this registration.
    """
    agent.tool_plain(
        name="browse_page_readonly",
        description=(
            "افتح صفحة ويب عامة https في متصفح مخفي للقراءة فقط وأعد العنوان ونص الصفحة "
            "(حد أقصى 2000 حرف). بدون تعبئة نماذج أو نقر أو تنزيلات أو كوكيز دخول."
        ),
        timeout=40,
    )(browse_page_readonly)
    agent.tool_plain(
        name="take_desktop_screenshot",
        description=(
            "التقط لقطة لسطح المكتب الحالي عبر KDE Spectacle واحفظها في "
            "data/screenshots/ وأعد مسار الملف. قراءة فقط، بلا تحكم بالمؤشر."
        ),
        timeout=30,
    )(take_desktop_screenshot)
    agent.tool_plain(
        name="list_desktop_applications",
        description="اعرض قائمة التطبيقات المثبتة (ملفات .desktop) بالمعرّف والاسم. قراءة فقط.",
        timeout=15,
    )(list_desktop_applications)
    agent.tool_plain(
        name="launch_desktop_application",
        description=(
            "شغّل تطبيقًا مثبتًا بمعرّفه من قائمة list_desktop_applications عبر gio launch. "
            "هذا إجراء خارجي يتطلب موافقة المالك مسبقًا (بوابة الموافقة تفرضه). "
            "النتيجة تؤكد الإطلاق فقط لا عمل التطبيق."
        ),
        timeout=25,
    )(launch_desktop_application)
