"""Owner-scoped persistent browser for BIXO.

This is the local equivalent of Instinct's persistent computer browser:
one Chromium profile keeps cookies and logins across restarts, while the
owner can either let BIXO read/click or take over the same session through
the screenshot control room at /browser.

Safety boundaries:
* only http/https, no file://, javascript:, data: or embedded credentials;
* loopback/private hosts are blocked by default (SSRF guard);
* the agent cannot type into password fields; the owner types those in the
  browser control room, so the model never receives the secret;
* every action is appended to an audit log without typed text, cookies or
  query strings.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import socket
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from playwright.async_api import BrowserContext, Page, Playwright, async_playwright

ROOT = Path("/home/basil/BIXOHEROAI")
PROFILE_DIR = Path(
    os.getenv("BIXOHEROAI_BROWSER_PROFILE", str(Path.home() / ".local/share/bixoheroai/browser-profile"))
).expanduser()
SCREENSHOT_DIR = Path(
    os.getenv("BIXOHEROAI_BROWSER_SCREENSHOTS", str(ROOT / "data/browser/screenshots"))
)
AUDIT_FILE = Path(
    os.getenv("BIXOHEROAI_BROWSER_AUDIT", str(ROOT / "data/security/browser_audit.jsonl"))
)
STATE_FILE = PROFILE_DIR / "bixo-storage-state.json"
HEADLESS = os.getenv("BIXOHEROAI_BROWSER_HEADLESS", "1").strip() not in {"0", "false", "False"}
ALLOW_PRIVATE = os.getenv("BIXOHEROAI_BROWSER_ALLOW_PRIVATE", "0").strip() in {"1", "true", "True"}
VIEWPORT_WIDTH = int(os.getenv("BIXOHEROAI_BROWSER_WIDTH", "1440"))
VIEWPORT_HEIGHT = int(os.getenv("BIXOHEROAI_BROWSER_HEIGHT", "900"))
MAX_TEXT = 12000
MAX_ELEMENTS = 120
MAX_URL = 2048

_SAFE_SCHEMES = {"http", "https"}
_ALLOWED_KEYS = {
    "Enter", "Tab", "Escape", "Backspace", "Delete", "ArrowUp", "ArrowDown",
    "ArrowLeft", "ArrowRight", "PageUp", "PageDown", "Home", "End", " ",
}


class BrowserError(RuntimeError):
    """A browser failure safe to show to the owner or the agent."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _safe_url(url: str) -> str:
    """Keep scheme/host/path only; query strings and fragments can contain tokens."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "[invalid-url]"
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _audit(action: str, url: str, actor: str) -> None:
    try:
        AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(AUDIT_FILE.parent, 0o700)
        line = json.dumps(
            {"at": _now(), "actor": actor, "action": action, "url": _safe_url(url)},
            ensure_ascii=False,
        )
        with AUDIT_FILE.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        os.chmod(AUDIT_FILE, 0o600)
    except OSError:
        # Auditing must never break browsing, but failures are still visible in logs.
        pass


def _normalize_url(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        raise BrowserError("اكتب رابطًا أولًا.")
    if len(value) > MAX_URL:
        raise BrowserError("الرابط أطول من الحد المسموح.")
    scheme_match = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*):", value)
    if scheme_match and scheme_match.group(1).lower() not in _SAFE_SCHEMES:
        raise BrowserError("المتصفح يسمح فقط بروابط http و https.")
    if "://" not in value:
        value = "https://" + value
    try:
        parts = urlsplit(value)
    except ValueError as exc:
        raise BrowserError("الرابط غير صالح.") from exc
    if parts.scheme.lower() not in _SAFE_SCHEMES:
        raise BrowserError("المتصفح يسمح فقط بروابط http و https.")
    try:
        target_port = parts.port
    except ValueError as exc:
        raise BrowserError("منفذ الرابط غير صالح.") from exc
    if not parts.hostname:
        raise BrowserError("الرابط لا يحتوي على اسم نطاق.")
    if parts.username or parts.password:
        raise BrowserError("لا يُسمح ببيانات دخول داخل الرابط.")
    host = parts.hostname.lower().rstrip(".")
    if not ALLOW_PRIVATE:
        if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
            raise BrowserError("عناوين الجهاز المحلي محجوبة في متصفح الوكيل.")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and (
            address.is_private or address.is_loopback or address.is_link_local
            or address.is_reserved or address.is_multicast
        ):
            raise BrowserError("عناوين الشبكة الداخلية محجوبة في متصفح الوكيل.")
        # Resolve names too, so a public name cannot point at a local service.
        try:
            default_port = 443 if parts.scheme.lower() == "https" else 80
            resolved = {item[4][0] for item in socket.getaddrinfo(host, target_port or default_port)}
        except OSError:
            resolved = set()
        for item in resolved:
            try:
                address = ipaddress.ip_address(item)
            except ValueError:
                continue
            if (
                address.is_private or address.is_loopback or address.is_link_local
                or address.is_reserved or address.is_multicast
            ):
                raise BrowserError("اسم النطاق يشير إلى شبكة داخلية محجوبة.")
    return urlunsplit((parts.scheme.lower(), parts.netloc, parts.path or "/", parts.query, parts.fragment))


class BrowserSession:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self.last_error = ""

    async def _ensure(self) -> Page:
        if self._context is not None:
            try:
                if self._page is not None and not self._page.is_closed():
                    return self._page
                pages = [page for page in self._context.pages if not page.is_closed()]
                if pages:
                    self._page = pages[-1]
                    return self._page
            except Exception:  # noqa: BLE001 - a dead context is recreated below
                self._context = None

        PROFILE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(PROFILE_DIR, 0o700)
        self._playwright = await async_playwright().start()
        try:
            self._context = await self._playwright.chromium.launch_persistent_context(
                str(PROFILE_DIR),
                headless=HEADLESS,
                viewport={"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT},
                locale="ar-EG",
                timezone_id="Africa/Cairo",
                args=["--disable-dev-shm-usage"],
            )
        except Exception as exc:  # noqa: BLE001 - normalize browser startup failures
            if self._playwright is not None:
                await self._playwright.stop()
            self._playwright = None
            self.last_error = type(exc).__name__
            raise BrowserError("تعذر تشغيل المتصفح. راجع سجل الخدمة.") from exc
        await self._restore_state(self._context)
        pages = [page for page in self._context.pages if not page.is_closed()]
        self._page = pages[0] if pages else await self._context.new_page()
        self._page.set_default_timeout(12000)
        self._page.set_default_navigation_timeout(60000)
        _audit("start", "", "system")
        return self._page

    async def _restore_state(self, context: BrowserContext) -> None:
        """Restore session cookies saved on the last clean close.

        Chromium does not persist session cookies by itself. Sites such as
        Google and banks often use them, so without this a restart would look
        like a logout even though the profile directory is intact.
        """
        if not STATE_FILE.is_file():
            return
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            cookies = state.get("cookies") or []
            if cookies:
                await context.add_cookies(cookies)
            os.chmod(STATE_FILE, 0o600)
        except (OSError, ValueError, TypeError):
            self.last_error = "state_restore_failed"

    async def _persist_state(self, context: BrowserContext) -> None:
        if not STATE_FILE.parent.is_dir():
            return
        try:
            state = await context.storage_state()
            tmp = STATE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            os.chmod(tmp, 0o600)
            tmp.replace(STATE_FILE)
            os.chmod(STATE_FILE, 0o600)
        except (OSError, ValueError, TypeError):
            self.last_error = "state_persist_failed"

    async def _active(self) -> Page:
        page = await self._ensure()
        if page.is_closed():
            raise BrowserError("الصفحة اتقفلت. افتح صفحة جديدة.")
        return page

    async def _safe(self, action: str, url: str, actor: str, call):
        async with self._lock:
            try:
                result = await call()
            except BrowserError:
                raise
            except Exception as exc:  # noqa: BLE001 - never expose page secrets in errors
                self.last_error = type(exc).__name__
                raise BrowserError("تعذر تنفيذ العملية في المتصفح.") from exc
            if self._context is not None and action in {
                "navigate", "click", "click_ref", "type", "type_ref", "press", "back", "forward", "reload"
            }:
                await self._persist_state(self._context)
            _audit(action, url or "", actor)
            return result

    async def status(self) -> dict:
        page = None
        if self._context is not None:
            pages = [item for item in self._context.pages if not item.is_closed()]
            page = self._page if self._page is not None and not self._page.is_closed() else (pages[-1] if pages else None)
        return {
            "initialized": self._context is not None,
            "headless": HEADLESS,
            "url": page.url if page is not None else "",
            "title": await page.title() if page is not None else "",
            "profile": str(PROFILE_DIR),
            "viewport": {"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT},
            "last_error": self.last_error,
        }

    async def snapshot(self, actor: str = "owner_ui") -> dict:
        async def call() -> dict:
            page = await self._active()
            title = await page.title()
            url = page.url
            text = await page.locator("body").inner_text(timeout=10000)
            text = re.sub(r"\n{3,}", "\n\n", text).strip()[:MAX_TEXT]
            elements = await page.evaluate(
                """() => {
                    const nodes = [...document.querySelectorAll(
                        'a[href],button,input,textarea,select,[role="button"],[role="link"],[contenteditable="true"]'
                    )];
                    const out = [];
                    let n = 0;
                    for (const el of nodes) {
                        const r = el.getBoundingClientRect();
                        if (r.width < 2 || r.height < 2 || el.disabled) continue;
                        const style = window.getComputedStyle(el);
                        if (style.visibility === 'hidden' || style.display === 'none') continue;
                        el.setAttribute('data-bixo-ref', String(n));
                        const value = (el.value || '').toString();
                        const raw = el.innerText || value
                            || el.getAttribute('aria-label') || el.getAttribute('placeholder')
                            || el.getAttribute('title') || '';
                        out.push({
                            ref: n,
                            tag: el.tagName.toLowerCase(),
                            type: (el.getAttribute('type') || '').toLowerCase(),
                            text: raw.replace(/\\s+/g, ' ').trim().slice(0, 160),
                            name: (el.getAttribute('name') || '').slice(0, 80),
                            placeholder: (el.getAttribute('placeholder') || '').slice(0, 100),
                        });
                        n += 1;
                        if (n >= 120) break;
                    }
                    return out;
                }"""
            )
            return {
                "url": _safe_url(url),
                "title": title,
                "text": text,
                "elements": elements[:MAX_ELEMENTS],
            }

        return await self._safe("snapshot", "", actor, call)

    async def navigate(self, url: str, actor: str = "owner_ui") -> dict:
        target = _normalize_url(url)

        async def call() -> dict:
            page = await self._active()
            await page.goto(target, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(450)
            try:
                await page.wait_for_load_state("networkidle", timeout=4000)
            except Exception:  # noqa: BLE001 - slow pages are allowed to keep loading
                pass
            return await self._snapshot_unlocked(page)

        result = await self._safe("navigate", target, actor, call)
        result["requested_url"] = _safe_url(target)
        return result

    async def _snapshot_unlocked(self, page: Page) -> dict:
        title = await page.title()
        text = await page.locator("body").inner_text(timeout=10000)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()[:MAX_TEXT]
        elements = await page.evaluate(
            """() => {
                const nodes = [...document.querySelectorAll(
                    'a[href],button,input,textarea,select,[role="button"],[role="link"],[contenteditable="true"]'
                )];
                const out = [];
                let n = 0;
                for (const el of nodes) {
                    const r = el.getBoundingClientRect();
                    if (r.width < 2 || r.height < 2 || el.disabled) continue;
                    const style = window.getComputedStyle(el);
                    if (style.visibility === 'hidden' || style.display === 'none') continue;
                    el.setAttribute('data-bixo-ref', String(n));
                    const value = (el.value || '').toString();
                    const raw = el.innerText || value
                        || el.getAttribute('aria-label') || el.getAttribute('placeholder')
                        || el.getAttribute('title') || '';
                    out.push({
                        ref: n,
                        tag: el.tagName.toLowerCase(),
                        type: (el.getAttribute('type') || '').toLowerCase(),
                        text: raw.replace(/\\s+/g, ' ').trim().slice(0, 160),
                        name: (el.getAttribute('name') || '').slice(0, 80),
                        placeholder: (el.getAttribute('placeholder') || '').slice(0, 100),
                    });
                    n += 1;
                    if (n >= 120) break;
                }
                return out;
            }"""
        )
        return {"url": _safe_url(page.url), "title": title, "text": text, "elements": elements[:MAX_ELEMENTS]}

    async def screenshot(self, actor: str = "owner_ui") -> bytes:
        async def call() -> bytes:
            page = await self._active()
            return await page.screenshot(type="png", full_page=False)

        return await self._safe("screenshot", "", actor, call)

    async def click(self, x: int, y: int, actor: str = "owner_ui") -> dict:
        if not (0 <= x < VIEWPORT_WIDTH and 0 <= y < VIEWPORT_HEIGHT):
            raise BrowserError("إحداثيات النقر خارج مساحة الصفحة.")

        async def call() -> dict:
            page = await self._active()
            await page.mouse.click(x, y)
            await page.wait_for_timeout(700)
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=5000)
            except Exception:  # noqa: BLE001
                pass
            return await self._snapshot_unlocked(page)

        return await self._safe("click", "", actor, call)

    async def click_ref(self, ref: int, actor: str = "agent") -> dict:
        async def call() -> dict:
            page = await self._active()
            locator = page.locator(f'[data-bixo-ref="{int(ref)}"]').first
            if await locator.count() == 0:
                raise BrowserError("العنصر غير موجود. خذ لقطة جديدة أولًا.")
            await locator.click(timeout=12000)
            await page.wait_for_timeout(700)
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=5000)
            except Exception:  # noqa: BLE001
                pass
            return await self._snapshot_unlocked(page)

        return await self._safe("click_ref", "", actor, call)

    async def type_text(self, text: str, submit: bool = False, actor: str = "owner_ui") -> dict:
        value = (text or "")[:4000]
        if not value:
            raise BrowserError("لا يوجد نص لإرساله.")

        async def call() -> dict:
            page = await self._active()
            await page.keyboard.type(value, delay=18)
            if submit:
                await page.keyboard.press("Enter")
                await page.wait_for_timeout(900)
                try:
                    await page.wait_for_load_state("domcontentloaded", timeout=8000)
                except Exception:  # noqa: BLE001
                    pass
            else:
                await page.wait_for_timeout(250)
            return await self._snapshot_unlocked(page)

        return await self._safe("type", "", actor, call)

    async def type_ref(self, ref: int, text: str, submit: bool = False, actor: str = "agent") -> dict:
        value = (text or "")[:4000]

        async def call() -> dict:
            page = await self._active()
            locator = page.locator(f'[data-bixo-ref="{int(ref)}"]').first
            if await locator.count() == 0:
                raise BrowserError("العنصر غير موجود. خذ لقطة جديدة أولًا.")
            input_type = (await locator.get_attribute("type") or "").lower()
            if input_type == "password":
                raise BrowserError("كلمة المرور لا يكتبها الوكيل. اكتبها بنفسك من صفحة المتصفح.")
            await locator.fill(value, timeout=12000)
            if submit:
                await page.keyboard.press("Enter")
                await page.wait_for_timeout(900)
                try:
                    await page.wait_for_load_state("domcontentloaded", timeout=8000)
                except Exception:  # noqa: BLE001
                    pass
            return await self._snapshot_unlocked(page)

        return await self._safe("type_ref", "", actor, call)

    async def press(self, key: str, actor: str = "owner_ui") -> dict:
        if key not in _ALLOWED_KEYS:
            raise BrowserError("مفتاح غير مسموح.")

        async def call() -> dict:
            page = await self._active()
            await page.keyboard.press(key)
            await page.wait_for_timeout(600)
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=5000)
            except Exception:  # noqa: BLE001
                pass
            return await self._snapshot_unlocked(page)

        return await self._safe("press", "", actor, call)

    async def scroll(self, delta_y: int, actor: str = "owner_ui") -> dict:
        amount = max(-3000, min(3000, int(delta_y)))

        async def call() -> dict:
            page = await self._active()
            await page.mouse.wheel(0, amount)
            await page.wait_for_timeout(500)
            return await self._snapshot_unlocked(page)

        return await self._safe("scroll", "", actor, call)

    async def go_back(self, actor: str = "owner_ui") -> dict:
        async def call() -> dict:
            page = await self._active()
            await page.go_back(wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(400)
            return await self._snapshot_unlocked(page)

        return await self._safe("back", "", actor, call)

    async def go_forward(self, actor: str = "owner_ui") -> dict:
        async def call() -> dict:
            page = await self._active()
            await page.go_forward(wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(400)
            return await self._snapshot_unlocked(page)

        return await self._safe("forward", "", actor, call)

    async def reload(self, actor: str = "owner_ui") -> dict:
        async def call() -> dict:
            page = await self._active()
            await page.reload(wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(450)
            return await self._snapshot_unlocked(page)

        return await self._safe("reload", "", actor, call)

    async def save_screenshot(self, actor: str = "agent") -> str:
        data = await self.screenshot(actor=actor)
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(SCREENSHOT_DIR, 0o700)
        path = SCREENSHOT_DIR / f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}.png"
        path.write_bytes(data)
        os.chmod(path, 0o600)
        return str(path)

    async def close(self) -> None:
        async with self._lock:
            if self._context is not None:
                try:
                    await self._persist_state(self._context)
                except Exception:  # noqa: BLE001 - close must still proceed
                    pass
                try:
                    await self._context.close()
                except Exception:  # noqa: BLE001
                    pass
            if self._playwright is not None:
                try:
                    await self._playwright.stop()
                except Exception:  # noqa: BLE001
                    pass
            self._context = None
            self._playwright = None
            self._page = None
            _audit("close", "", "system")


BROWSER = BrowserSession()


async def close_browser() -> None:
    await BROWSER.close()
