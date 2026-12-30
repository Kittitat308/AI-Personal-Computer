import asyncio
import contextlib
import json
import re
from urllib.parse import urlparse

import httpx
from playwright.async_api import async_playwright

from config import CHROMIUM_URL, USER_WEBSITES_FILE, WEBSITES_FILE


class BrowserController:
    """Opens tabs in the browser that the chromium service shares between
    skills, so every skill's tabs are in one window."""

    def __init__(self):
        self.playwright = None
        self.browser = None
        self.lock = asyncio.Lock()

    async def _service(self, path: str) -> dict:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(f"{CHROMIUM_URL}{path}")
            response.raise_for_status()
            return response.json()

    async def _context(self):
        """The shared browser's window, started by the service if needed."""
        cdp_url = (await self._service("/open"))["cdp_url"]
        async with self.lock:
            if self.browser is None or not self.browser.is_connected():
                if self.playwright is None:
                    self.playwright = await async_playwright().start()
                self.browser = await self.playwright.chromium.connect_over_cdp(cdp_url)
            return self.browser.contexts[0]

    @staticmethod
    def _normalized(url: str) -> str:
        parsed = urlparse(url.strip())
        return f"{parsed.scheme.casefold()}://{parsed.netloc.casefold()}{parsed.path.rstrip('/')}"

    def _listed_websites(self) -> dict[str, str]:
        """Each URL in the Websites list of skill.md, with the website's name."""
        websites = {}
        for line in WEBSITES_FILE.read_text(encoding="utf-8").splitlines():
            match = re.match(r"^- ([^(:]+?)\s*(?:\([^)]*\))?:\s*(https?://\S+)\s*$", line.strip())
            if match:
                websites[self._normalized(match.group(2))] = match.group(1).strip()
        return websites

    def _user_websites(self) -> dict[str, tuple[str, str]]:
        """The same for the user's own websites, with the URL exactly as they wrote it.
        Read each time, as they can be changed while this skill runs."""
        try:
            websites = json.loads(USER_WEBSITES_FILE.read_text(encoding="utf-8"))
            return {self._normalized(url): (url, name) for url, name in websites.items()}
        except (OSError, ValueError, AttributeError):
            return {}

    def _validate_url(self, url: str) -> tuple[str, str]:
        """The URL to open and the website's name from the Websites list."""
        if not isinstance(url, str):
            raise ValueError("URL must be a string")

        url = url.strip()
        parsed = urlparse(url)

        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Only valid HTTP and HTTPS URLs are allowed")

        # Only the websites listed in skill.md or by the user may be opened, so a
        # URL the model made up or copied wrongly is refused instead of opened.
        name = self._listed_websites().get(self._normalized(url))
        if name is None and self._normalized(url) in (own := self._user_websites()):
            return own[self._normalized(url)]
        if name is None:
            raise ValueError(f"Unknown website: {url}")

        return url, name

    async def open_website(self, url: str) -> dict:
        url, name = self._validate_url(url)
        context = await self._context()
        page = await context.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        except Exception:
            with contextlib.suppress(Exception):
                await page.close()
            raise
        await page.bring_to_front()
        # The tab a new window starts with is never used.
        for other in list(context.pages):
            if other is not page and other.url == "about:blank":
                with contextlib.suppress(Exception):
                    await other.close()
        try:
            title = await page.title()
        except Exception:
            title = ""
        # Spoken as the final answer, so the worker needs no further step.
        return {"url": page.url, "title": title, "response": f"เปิดเว็บไซต์ {name} ให้แล้วครับ"}

    async def close_browser(self) -> dict:
        # Closes every skill's tabs, videos included: they share the browser.
        closed = (await self._service("/close"))["closed"]
        self.browser = None
        return {"closed": closed, "response": "ปิดบราวเซอร์ให้แล้วครับ"}

    async def close(self) -> None:
        """Disconnect when the skill stops; the browser itself stays open."""
        playwright, self.playwright, self.browser = self.playwright, None, None
        if playwright is not None:
            with contextlib.suppress(Exception):
                await playwright.stop()
